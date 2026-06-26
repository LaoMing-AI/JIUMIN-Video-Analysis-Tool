"""
BGM 背景音乐管理
- 从本地 BGM 文件夹随机选择
- 音量调节、淡入淡出
- 与旁白音频混合
"""
from __future__ import annotations
import os
import random
import subprocess
from pathlib import Path
from typing import Optional, List

from ..utils.logger import get_logger

log = get_logger("bgm")


def find_bgm_files(bgm_dir: str) -> List[str]:
    """查找 BGM 目录下的所有音频文件"""
    if not bgm_dir or not Path(bgm_dir).exists():
        return []
    exts = (".mp3", ".wav", ".m4a", ".aac", ".ogg")
    files = []
    for f in Path(bgm_dir).rglob("*"):
        if f.is_file() and f.suffix.lower() in exts:
            files.append(str(f))
    return files


def get_random_bgm(bgm_dir: str) -> Optional[str]:
    """随机选一首 BGM"""
    files = find_bgm_files(bgm_dir)
    if not files:
        return None
    return random.choice(files)


def mix_audio(
    narration_path: str,
    bgm_path: str,
    output_path: str,
    narration_volume: float = 1.0,
    bgm_volume: float = 0.3,
    fade_out_seconds: float = 3.0,
) -> tuple[bool, str]:
    """
    混合旁白和 BGM

    Args:
        narration_path: 旁白音频路径
        bgm_path: BGM 路径
        output_path: 输出路径
        narration_volume: 旁白音量 (0-1)
        bgm_volume: BGM 音量 (0-1)
        fade_out_seconds: 结尾淡出秒数

    Returns:
        (成功与否, 错误信息)
    """
    from .video_composer import _get_ffmpeg_path

    if not Path(narration_path).exists():
        return False, f"旁白文件不存在: {narration_path}"
    if not Path(bgm_path).exists():
        # 没有 BGM 就直接复制旁白
        import shutil
        shutil.copy(narration_path, output_path)
        return True, ""

    ffmpeg = _get_ffmpeg_path()

    # FFmpeg amix 混音 + BGM 循环 + 淡出
    # 用 -stream_loop -1 循环 BGM，然后用 shortest=1 按旁白长度截断
    cmd = [
        ffmpeg, "-y",
        "-i", narration_path,
        "-stream_loop", "-1", "-i", bgm_path,
        "-filter_complex",
        f"[0:a]volume={narration_volume}[a1];"
        f"[1:a]volume={bgm_volume},afade=t=out:st=0:d={fade_out_seconds}:enable='gte(t,{fade_out_seconds})'[a2];"
        f"[a1][a2]amix=inputs=2:duration=shortest:dropout_transition=2[out]",
        "-map", "[out]",
        "-c:a", "libmp3lame",
        "-q:a", "2",
        output_path,
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            # 简化版：直接用 volume + amix
            log.warning("BGM 混音失败，尝试简化版: %s", result.stderr[-200:])
            cmd2 = [
                ffmpeg, "-y",
                "-i", narration_path,
                "-i", bgm_path,
                "-filter_complex",
                f"[0:a]volume={narration_volume}[a1];"
                f"[1:a]volume={bgm_volume}[a2];"
                f"[a1][a2]amix=inputs=2:duration=shortest[out]",
                "-map", "[out]",
                "-c:a", "libmp3lame",
                "-q:a", "2",
                output_path,
            ]
            result2 = subprocess.run(cmd2, capture_output=True, text=True, timeout=300)
            if result2.returncode == 0 and Path(output_path).exists():
                return True, ""
            return False, result.stderr[-500:]
        return True, ""
    except Exception as e:
        log.error("BGM 混音异常: %s", e)
        return False, str(e)


def add_audio_to_video(
    video_path: str,
    audio_path: str,
    output_path: str,
) -> tuple[bool, str]:
    """给视频添加音轨"""
    from .video_composer import _get_ffmpeg_path

    if not Path(video_path).exists():
        return False, f"视频文件不存在: {video_path}"
    if not Path(audio_path).exists():
        return False, f"音频文件不存在: {audio_path}"

    ffmpeg = _get_ffmpeg_path()
    cmd = [
        ffmpeg, "-y",
        "-i", video_path,
        "-i", audio_path,
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "192k",
        "-shortest",
        output_path,
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if result.returncode != 0:
            # 如果 copy 视频编码不行，重新编码
            log.warning("添加音轨失败(copy)，尝试重新编码: %s", result.stderr[-200:])
            cmd2 = [
                ffmpeg, "-y",
                "-i", video_path,
                "-i", audio_path,
                "-c:v", "libx264",
                "-preset", "fast",
                "-crf", "23",
                "-c:a", "aac",
                "-b:a", "192k",
                "-shortest",
                output_path,
            ]
            result2 = subprocess.run(cmd2, capture_output=True, text=True, timeout=600)
            if result2.returncode == 0 and Path(output_path).exists():
                return True, ""
            return False, result.stderr[-500:]
        return True, ""
    except Exception as e:
        log.error("添加音轨异常: %s", e)
        return False, str(e)
