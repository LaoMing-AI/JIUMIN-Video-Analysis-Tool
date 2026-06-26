"""
音乐分析 (librosa 本地算): BPM / 调性 / 能量 / 情绪粗分类
"""
from __future__ import annotations
from pathlib import Path
from typing import Dict, Any

from ..utils.logger import get_logger
from .progress import ProgressReporter

log = get_logger("music")


def analyze_music(audio_path: Path, reporter: ProgressReporter) -> Dict[str, Any]:
    """用 librosa 分析 BPM/调性/能量/情绪"""
    if not audio_path or not audio_path.exists():
        return {
            "bpm": 0, "energy": 0.0, "key": "N/A",
            "mood": "未知", "music_style": {"primary": "无"},
            "emotion": {"primary": "未知"},
            "tempo": {"bpm_estimate": 0, "pace": "未知"},
        }

    reporter.progress("music", 0.66, "分析音乐特征...")
    import librosa
    import numpy as np

    y, sr = librosa.load(str(audio_path), sr=None, mono=True)
    if len(y) < sr * 2:
        return {
            "bpm": 0, "energy": 0.0, "key": "N/A",
            "mood": "太短无法分析",
            "music_style": {"primary": "未知"},
            "emotion": {"primary": "未知"},
            "tempo": {"bpm_estimate": 0, "pace": "未知"},
        }

    tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
    bpm = float(np.atleast_1d(tempo)[0])
    rms = float(np.mean(librosa.feature.rms(y=y)))
    zcr = float(np.mean(librosa.feature.zero_crossing_rate(y=y)))

    # 调性 (Krumhansl-Schmuckler)
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr).mean(axis=1)
    key_names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
    major_profile = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
    minor_profile = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
    major_corr = np.correlate(chroma, major_profile)
    minor_corr = np.correlate(chroma, minor_profile)
    if major_corr.max() > minor_corr.max():
        key = key_names[int(major_corr.argmax())] + " 大调"
        key_mode = "major"
    else:
        key = key_names[int(minor_corr.argmax())] + " 小调"
        key_mode = "minor"

    # 情绪粗分类 (基于 BPM + 能量 + 大调小调)
    if bpm < 80:
        pace = "慢节奏"
    elif bpm < 120:
        pace = "中速"
    elif bpm < 150:
        pace = "快节奏"
    else:
        pace = "极快"

    if key_mode == "major":
        if bpm > 120:
            mood = "欢快/激动"
            style = "流行/电子"
        else:
            mood = "温暖/治愈"
            style = "民谣/轻音乐"
    else:
        if bpm > 120:
            mood = "紧张/酷炫"
            style = "电子/摇滚"
        else:
            mood = "深沉/孤独"
            style = "氛围/古典"

    result = {
        "bpm": round(bpm, 1),
        "energy": round(rms, 4),
        "zero_crossing_rate": round(zcr, 4),
        "key": key,
        "mood": mood,
        "music_style": {"primary": style},
        "emotion": {"primary": mood},
        "tempo": {"bpm_estimate": round(bpm, 1), "pace": pace},
    }
    reporter.log(f"音乐分析: {bpm:.0f} BPM · {key} · {mood}")
    return result
