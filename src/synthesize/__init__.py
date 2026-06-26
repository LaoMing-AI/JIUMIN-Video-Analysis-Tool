"""
视频合成模块 - 从 MoneyPrinterTurbo 移植并适配国内生态
提供：视频拼接、字幕渲染、TTS配音、BGM合成、最终渲染
"""
from .engine import SynthesisEngine, synthesize_video
from .video_composer import combine_video_clips
from .subtitle_render import render_subtitles
from .tts import text_to_speech
from .bgm import get_random_bgm

__all__ = [
    "SynthesisEngine",
    "synthesize_video",
    "combine_video_clips",
    "render_subtitles",
    "text_to_speech",
    "get_random_bgm",
]
