"""
ffmpeg / ffprobe 封装: 元数据探测、抽帧、抽音轨

ffmpeg 查找顺序:
  1. ./ffmpeg_bin/ffmpeg(.exe)   项目自带的二进制 (install 脚本自动下载)
  2. 系统 PATH                   全局安装的 ffmpeg
  3. 抛错, 提示运行 install 脚本
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from .logger import get_logger

log = get_logger("ffmpeg")


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _bundled_ffmpeg_path() -> Path | None:
    if sys.platform == "win32":
        p = PROJECT_ROOT / "ffmpeg_bin" / "ffmpeg.exe"
    else:
        p = PROJECT_ROOT / "ffmpeg_bin" / "ffmpeg"
    return p if p.is_file() and os.access(p, os.X_OK) else None


def which_ffmpeg() -> str:
    # 1. 项目自带的二进制 (install 脚本下载到 ffmpeg_bin/)
    bundled = _bundled_ffmpeg_path()
    if bundled:
        return str(bundled)

    # 2. 系统 PATH
    p = shutil.which("ffmpeg")
    if p:
        return p

    # 3. 都没找到 - 给出明确指引
    raise EnvironmentError(
        "未找到 ffmpeg。\n"
        "解决方法 (任选其一):\n"
        "  1) 重新运行 install-win.bat (Windows) / install-shell.sh (Mac/Linux) (会自动从 BtbN 下载到 ffmpeg_bin/)\n"
        "  2) 手动安装并加入 PATH: https://ffmpeg.org/download.html\n"
        "     Windows:  winget install Gyan.FFmpeg    OR    choco install ffmpeg\n"
        "     macOS:    brew install ffmpeg\n"
        "     Linux:    apt install ffmpeg    /    dnf install ffmpeg    /    pacman -S ffmpeg"
    )


def probe(video_path: Path) -> dict:
    """用 ffprobe 取元数据"""
    ff = which_ffmpeg().replace("ffmpeg.exe", "ffprobe.exe")
    out = subprocess.run(
        [ff, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video_path)],
        capture_output=True, text=True, encoding="utf-8",
    )
    if out.returncode != 0:
        raise RuntimeError(f"ffprobe 失败: {out.stderr}")
    return json.loads(out.stdout)


def meta_summary(video_path: Path) -> dict:
    """提取核心元数据: 时长/分辨率/帧率/是否有音轨"""
    info = probe(video_path)
    duration = float(info.get("format", {}).get("duration", 0))
    width = height = 0
    fps = 0.0
    has_audio = False
    for s in info.get("streams", []):
        if s.get("codec_type") == "video" and not width:
            width = int(s.get("width", 0))
            height = int(s.get("height", 0))
            r = s.get("r_frame_rate", "0/1")
            try:
                num, den = r.split("/")
                fps = float(num) / float(den) if float(den) else 0.0
            except Exception:
                fps = 0.0
        if s.get("codec_type") == "audio":
            has_audio = True
    return {
        "duration": duration,
        "width": width,
        "height": height,
        "fps": round(fps, 2),
        "has_audio": has_audio,
        "size_mb": round(Path(video_path).stat().st_size / 1024 / 1024, 2),
    }


def extract_audio(video_path: Path, out_path: Path, sr: int = 16000) -> Path:
    """抽音轨到 wav (16kHz 单声道,ASR 友好)"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        which_ffmpeg(), "-y", "-i", str(video_path),
        "-vn", "-ac", "1", "-ar", str(sr), "-f", "wav", str(out_path),
    ]
    log.info("抽音轨: %s", out_path.name)
    subprocess.run(cmd, capture_output=True, check=True)
    return out_path


def extract_keyframes(
    video_path: Path,
    out_dir: Path,
    fps: float = 1.0,
    max_frames: int = 64,
) -> List[Path]:
    """
    按固定帧率抽帧,作为关键帧序列 (备选方案;镜头切分后也可以按镜头再抽)
    fps: 每秒抽几张
    max_frames: 上限,避免太长的视频爆内存
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    # 先用 ffprobe 估算总帧数
    info = probe(video_path)
    duration = float(info.get("format", {}).get("duration", 0))
    target = min(int(duration * fps), max_frames)
    if target < 1:
        target = 1
    cmd = [
        which_ffmpeg(), "-y", "-i", str(video_path),
        "-vf", f"fps={fps},scale=720:-2",
        "-vframes", str(max_frames),
        "-q:v", "3",
        str(out_dir / "frame_%04d.jpg"),
    ]
    log.info("抽关键帧: 目标 %d 张, 源 %s", target, video_path.name)
    subprocess.run(cmd, capture_output=True, check=True)
    frames = sorted(out_dir.glob("frame_*.jpg"))
    log.info("抽到 %d 张关键帧", len(frames))
    return frames


def extract_frames_at_timestamps(
    video_path: Path,
    timestamps: List[float],
    out_dir: Path,
    prefix: str = "shot",
) -> List[Path]:
    """在指定时间戳抽帧 (镜头切分后用这个)"""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: List[Path] = []
    for i, t in enumerate(timestamps, 1):
        out = out_dir / f"{prefix}_{i:04d}_{t:.2f}s.jpg"
        cmd = [
            which_ffmpeg(), "-y", "-ss", f"{t:.3f}", "-i", str(video_path),
            "-frames:v", "1", "-q:v", "3", str(out),
        ]
        subprocess.run(cmd, capture_output=True, check=True)
        if out.exists():
            paths.append(out)
    return paths


def resize_image(src: Path, max_side: int = 1024) -> Path:
    """压缩单张图 (减小上传到云端的体积)"""
    from PIL import Image
    img = Image.open(src)
    w, h = img.size
    s = min(max_side / max(w, h), 1.0)
    if s < 1.0:
        img = img.resize((int(w * s), int(h * s)), Image.LANCZOS)
    dst = src.with_name(src.stem + "_rs.jpg")
    img.save(dst, "JPEG", quality=85)
    return dst
