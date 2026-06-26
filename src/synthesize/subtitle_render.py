"""
字幕渲染模块
支持 SRT 字幕烧录到视频
- 字体、颜色、描边、位置可配置
- 基于 FFmpeg subtitles 滤镜 (轻量高效)
"""
from __future__ import annotations
import os
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional

from ..utils.logger import get_logger

log = get_logger("subtitle_render")

# 默认字幕样式（参考 MPT 的默认风格）
DEFAULT_STYLE = {
    "font_name": "Microsoft YaHei",
    "font_size": 60,
    "primary_color": "&H00FFFFFF",  # 白色 (BBGGRR AA)
    "outline_color": "&H00000000",  # 黑色描边
    "back_color": "&H80000000",     # 半透明黑背景
    "outline": 2,
    "shadow": 0,
    "bold": 1,
    "alignment": 2,  # 2=底部居中
    "margin_v": 90,   # 底部边距 (平台安全区)
}

# 位置映射
POSITION_MAP = {
    "top": 8,      # 顶部居中
    "center": 5,   # 正中间
    "bottom": 2,   # 底部居中
}


def _get_system_font(font_name: str) -> Optional[str]:
    """查找系统字体文件路径"""
    # Windows 常见字体路径
    font_candidates = [
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / f"{font_name}.ttf",
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / f"{font_name}.ttc",
    ]
    # 常见中文字体备选
    fallback_fonts = [
        "msyh", "msyhbd", "msyhl",
        "simhei", "simsun",
        "Microsoft YaHei",
    ]
    for name in [font_name] + fallback_fonts:
        for ext in [".ttf", ".ttc"]:
            p = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / f"{name}{ext}"
            if p.exists():
                return str(p)
    return None


def _build_force_style(style: Dict[str, Any]) -> str:
    """构建 FFmpeg subtitles filter 的 force_style 参数"""
    parts = []
    for key, value in style.items():
        if key == "font_name":
            parts.append(f"FontName={value}")
        elif key == "font_size":
            parts.append(f"FontSize={value}")
        elif key == "primary_color":
            parts.append(f"PrimaryColour={value}")
        elif key == "outline_color":
            parts.append(f"OutlineColour={value}")
        elif key == "back_color":
            parts.append(f"BackColour={value}")
        elif key == "outline":
            parts.append(f"Outline={value}")
        elif key == "shadow":
            parts.append(f"Shadow={value}")
        elif key == "bold":
            parts.append(f"Bold={value}")
        elif key == "alignment":
            parts.append(f"Alignment={value}")
        elif key == "margin_v":
            parts.append(f"MarginV={value}")
    return ",".join(parts)


def render_subtitles(
    video_path: str,
    srt_path: str,
    output_path: str,
    style: Optional[Dict[str, Any]] = None,
    position: str = "bottom",
    custom_position_pct: float = 70.0,
) -> tuple[bool, str]:
    """
    将 SRT 字幕烧录到视频

    Args:
        video_path: 输入视频路径
        srt_path: SRT 字幕文件路径
        output_path: 输出视频路径
        style: 字幕样式字典
        position: 位置 top/center/bottom/custom
        custom_position_pct: 自定义位置 (距顶部百分比)

    Returns:
        (成功与否, 错误信息)
    """
    from .video_composer import _get_ffmpeg_path

    if not Path(srt_path).exists():
        return False, f"字幕文件不存在: {srt_path}"

    # 合并样式
    full_style = dict(DEFAULT_STYLE)
    if style:
        full_style.update(style)

    # 位置
    if position in POSITION_MAP:
        full_style["alignment"] = POSITION_MAP[position]
    elif position == "custom":
        # 自定义位置通过 MarginV 调整
        full_style["alignment"] = 2
        # 简化处理：用 MarginV 模拟位置
        full_style["margin_v"] = int(custom_position_pct * 2)

    force_style = _build_force_style(full_style)

    # 转义路径中的特殊字符 (FFmpeg filter 路径需要转义)
    srt_escaped = srt_path.replace("\\", "/").replace(":", r"\:").replace("'", r"\'")

    vf = f"subtitles='{srt_escaped}':force_style='{force_style}'"

    ffmpeg = _get_ffmpeg_path()
    cmd = [
        ffmpeg, "-y",
        "-i", video_path,
        "-vf", vf,
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "20",
        "-c:a", "copy",
        output_path,
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=600,
            encoding="utf-8",
            errors="replace",
        )
        if result.returncode != 0:
            # 尝试简化版 (不带样式)
            log.warning("字幕渲染失败，尝试无样式版本: %s", result.stderr[-200:])
            vf_simple = f"subtitles='{srt_escaped}'"
            cmd2 = [
                ffmpeg, "-y",
                "-i", video_path,
                "-vf", vf_simple,
                "-c:v", "libx264",
                "-preset", "fast",
                "-crf", "20",
                "-c:a", "copy",
                output_path,
            ]
            result2 = subprocess.run(cmd2, capture_output=True, text=True, timeout=600)
            if result2.returncode == 0 and Path(output_path).exists():
                return True, ""
            return False, result.stderr[-500:]
        return True, ""
    except Exception as e:
        log.error("字幕渲染异常: %s", e)
        return False, str(e)
