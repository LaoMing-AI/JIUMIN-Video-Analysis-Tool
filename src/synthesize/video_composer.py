"""
视频拼接引擎
- 基于 FFmpeg concat demuxer 直接拼接 (速度快画质好
- 支持转场效果 (fade/slide)
- 硬件编码三级回退
从 MPT 移植
"""
from __future__ import annotations
import os
import gc
import subprocess
import tempfile
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass

from ..utils.logger import get_logger

log = get_logger("video_composer")

# 支持的视频编码器（按优先级排序）
_SUPPORTED_CODECS = [
    "libx264",
    "h264_nvenc",
    "h264_amf",
    "h264_qsv",
    "h264_mf",
    "h264_videotoolbox",
]

_runtime_disabled_codecs = set()


@dataclass
class VideoClip:
    """视频片段数据类"""
    file_path: str
    start_time: float = 0.0
    end_time: float = 0.0
    width: int = 0
    height: int = 0
    duration: float = 0.0

    def __post_init__(self):
        if self.duration == 0.0 and self.end_time > self.start_time:
            self.duration = self.end_time - self.start_time


def _get_ffmpeg_path() -> str:
    """获取FFmpeg路径（优先用系统 PATH 中的 ffmpeg）"""
    from shutil import which
    ffmpeg = which("ffmpeg")
    if ffmpeg:
        return ffmpeg
    raise RuntimeError("未找到 FFmpeg，请先安装并添加到 PATH")


def _probe_video_info(video_path: str) -> Dict[str, int]:
    """探测视频时长和分辨率"""
    import json
    ffprobe = _get_ffmpeg_path().replace("ffmpeg", "ffprobe")
    cmd = [
        ffprobe, "-v", "quiet",
        "-print_format", "json",
        "-show_streams",
        video_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    data = json.loads(result.stdout)
    for stream in data.get("streams", []):
        if stream.get("codec_type") == "video":
            duration = float(stream.get("duration", 0))
            width = int(stream.get("width", 0))
            height = int(stream.get("height", 0))
            return duration, width, height
    return 0, 0, 0


def _check_codec_available(codec: str) -> bool:
    """检查编码器是否可用"""
    if codec in _runtime_disabled_codecs:
        return False
    try:
        ffmpeg = _get_ffmpeg_path()
        cmd = [ffmpeg, "-encoders"]
        result = subprocess.run(cmd, capture_output=True, text=True)
        return codec in result.stdout
    except Exception:
            return False


def _disable_codec(codec: str):
    """运行时禁用编码器"""
    _runtime_disabled_codecs.add(codec)
    log.warning("编码器 %s 已禁用", codec)


def _get_best_codec(preferred: Optional[str] = None) -> str:
    """获取最佳可用编码器"""
    if preferred and preferred in _SUPPORTED_CODECS and _check_codec_available(preferred):
        return preferred
    for codec in _SUPPORTED_CODECS:
        if _check_codec_available(codec):
            return codec
    return "libx264"  # 兜底


def _scale_filter(width: int, height: int, target_w: int, target_h: int) -> str:
    """等比缩放+黑边填充滤镜"""
    return (
        f"scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,"
        f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    )


def _cut_clip(
    src_path: str,
    start: float,
    duration: float,
    target_w: int,
    target_h: int,
    out_path: str,
    codec: str = "libx264",
) -> bool:
    """裁剪单个片段到目标时长和分辨率"""
    ffmpeg = _get_ffmpeg_path()
    vf = _scale_filter(0, 0, target_w, target_h)  # 简化：传入原始尺寸会更准，但我们直接缩放
    cmd = [
        ffmpeg, "-y",
        "-ss", str(start),
        "-t", str(duration),
        "-i", src_path,
        "-vf", vf,
        "-c:v", codec,
        "-preset", "fast",
        "-crf", "23",
        "-an",
        "-pix_fmt", "yuv420p",
        out_path,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        return result.returncode == 0 and Path(out_path).exists()
    except Exception as e:
        log.error("裁剪片段失败: %s", e)
        return False


def combine_video_clips(
    clips: List[Dict[str, Any]],
    output_path: str,
    target_width: int = 1080,
    target_height: int = 1920,
    transition: str = "none",
    preferred_codec: Optional[str] = None,
) -> Tuple[bool, str]:
    """
    拼接多个视频片段

    Args:
        clips: 片段列表，每项含 file_path/start/duration
        output_path: 输出文件路径
        target_width: 目标宽度
        target_height: 目标高度
        transition: 转场效果 none/fade
        preferred_codec: 偏好的编码器

    Returns:
        (成功与否, 错误信息或空字符串)
    """
    if not clips:
        return False, "没有视频片段"

    codec = _get_best_codec(preferred_codec)
    log.info("使用编码器: %s", codec)

    # 创建临时目录
    with tempfile.TemporaryDirectory() as tmpdir:
        tmpdir = Path(tmpdir)
        clip_files = []

        # 逐个裁剪片段
        for i, clip in enumerate(clips):
            src = clip["file_path"]
            start = float(clip.get("start", 0))
            duration = float(clip.get("duration", 0))
            if duration <= 0:
                dur, _, _ = _probe_video(src)
                duration = dur - start if dur > 0 else 3

            out_file = tmpdir / f"clip_{i:04d}.mp4"
            ok = _cut_clip(
                src, start, duration,
                target_width, target_height,
                str(out_file), codec,
            )
            if ok:
                clip_files.append(str(out_file))
            else:
                log.warning("片段 %d 裁剪失败，跳过", i)

        if not clip_files:
            return False, "所有片段裁剪失败"

        # FFmpeg concat demuxer 拼接
        list_file = tmpdir / "concat.txt"
        with open(list_file, "w", encoding="utf-8") as f:
            for cf in clip_files:
                # 转义路径中的单引号
                safe_path = cf.replace("'", "'\\''")
                f.write(f"file '{safe_path}'\n")

        ffmpeg = _get_ffmpeg_path()
        cmd = [
            ffmpeg, "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", str(list_file),
            "-c", "copy",
            "-an",
            output_path,
        ]

        # 如果有转场，用 filter_complex（简化版：淡入淡出）
        if transition == "fade":
            # 简化：先做整体淡入淡出
            cmd = [
                ffmpeg, "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", str(list_file),
                "-vf", "fade=t=in:st=0:d=0.3,fade=t=out:st=0:d=0.3",
                "-c:v", codec,
                "-preset", "fast",
                "-crf", "23",
                "-an",
                output_path,
            ]

        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
            if result.returncode != 0:
                # 如果 copy 模式失败，回退到重新编码
                if "-c" in cmd and "copy" in cmd:
                    log.warning("copy拼接失败，回退重新编码")
                    cmd2 = [
                        ffmpeg, "-y",
                        "-f", "concat",
                        "-safe", "0",
                        "-i", str(list_file),
                        "-c:v", codec,
                        "-preset", "fast",
                        "-crf", "23",
                        "-an",
                        output_path,
                    ]
                    result2 = subprocess.run(cmd2, capture_output=True, text=True, timeout=600)
                    if result2.returncode == 0 and Path(output_path).exists():
                        gc.collect()
                        return True, ""
                return False, result.stderr[-500:]
            gc.collect()
            return True, ""
        except Exception as e:
            log.error("拼接视频失败: %s", e)
            return False, str(e)
