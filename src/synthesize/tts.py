"""
TTS 配音模块（国内优先）
- 阿里云 CosyVoice (dashscope)
- Edge TTS (免费兜底)
输出: mp3 文件 + srt 字幕文件
"""
from __future__ import annotations
import os
import re
import time
import tempfile
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple

from ..utils.logger import get_logger
from ..utils.settings import get_setting

log = get_logger("tts")

# 音色映射表 (display -> id)
VOICE_OPTIONS = {
    "aliyun": {
        "zhiyuan": "longxiaobai",  # 示例：阿里 CosyVoice 音色
        "xiaoyun": "zhiyuan",
        "xiaogang": "aifei",
    },
    "edge": {
        "晓晓": "zh-CN-XiaoxiaoNeural",
        "云希": "zh-CN-YunxiNeural",
        "云扬": "zh-CN-YunyangNeural",
        "晓伊": "zh-CN-XiaoyiNeural",
        "云健": "zh-CN-YunjianNeural",
    },
}


def _split_text_to_sentences(text: str) -> List[str]:
    """按标点断句"""
    text = text.strip()
    if not text:
        return []
    # 按中英文标点分割
    parts = re.split(r'([。！？!?.\n])', text)
    sentences = []
    current = ""
    for part in parts:
        if part in "。！？!?.\n":
            current += part
            if current.strip():
                sentences.append(current.strip())
            current = ""
        else:
            current += part
    if current.strip():
        sentences.append(current.strip())
    return sentences


def _estimate_duration(text: str, rate: float = 1.0) -> float:
    """估算音频时长（中文约 4 字/秒）"""
    n_chars = len(re.sub(r'[^\u4e00-\u9fa5a-zA-Z0-9]', '', text))
    base_dur = n_chars / 4.0  # 每秒4字
    return max(base_dur / rate, 0.5)


def _generate_srt(
    sentences: List[str],
    durations: List[float],
    srt_path: str,
):
    """生成 SRT 字幕文件（基于估算时长）"""
    current_time = 0.0
    with open(srt_path, "w", encoding="utf-8") as f:
        for i, (sent, dur) in enumerate(zip(sentences, durations), 1):
            start = current_time
            end = current_time + dur
            f.write(f"{i}\n")
            f.write(f"{_fmt_time(start)} --> {_fmt_time(end)}\n")
            f.write(f"{sent}\n\n")
            current_time = end


def _fmt_time(seconds: float) -> str:
    """秒数转 SRT 时间格式"""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int((seconds % 1) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _tts_edge(
    text: str,
    voice: str = "zh-CN-XiaoxiaoNeural",
    rate: float = 1.0,
    output_path: str = "output.mp3",
) -> Tuple[bool, str]:
    """Edge TTS（免费兜底）"""
    try:
        import edge_tts
    except ImportError:
        return False, "未安装 edge-tts，请先安装: pip install edge-tts"

    try:
        rate_str = f"+{int((rate - 1) * 100)}%" if rate >= 1 else f"{int((rate - 1) * 100)}%"
        communicate = edge_tts.Communicate(text, voice, rate=rate_str)
        communicate.save_sync(output_path)

        if Path(output_path).exists():
            return True, ""
        return False, "Edge TTS 生成失败"
    except Exception as e:
        log.error("Edge TTS 失败: %s", e)
        return False, str(e)


def _tts_aliyun(
    text: str,
    voice: str = "longxiaobai",
    rate: float = 1.0,
    output_path: str = "output.mp3",
) -> Tuple[bool, str]:
    """阿里云 CosyVoice 语音合成"""
    api_key = get_setting("dashscope_api_key", "")
    if not api_key:
        return False, "未配置通义千问 API Key"

    try:
        import dashscope
        dashscope.api_key = api_key
        from dashscope.audio.tts_v2 import SpeechSynthesizer

        synthesizer = SpeechSynthesizer(
            model="cosyvoice-v2",
            voice=voice,
            format="mp3",
            sample_rate=22050,
        )

        audio = synthesizer.call(text)
        if audio and audio.get("output") and audio["output"].get("audio_url"):
            # 下载音频文件
            import requests
            url = audio["output"]["audio_url"]
            resp = requests.get(url, timeout=60)
            if resp.status_code == 200:
                with open(output_path, "wb") as f:
                    f.write(resp.content)
                return True, ""
            return False, f"下载音频失败: {resp.status_code}"
        return False, f"阿里云 TTS 返回异常: {audio}"
    except ImportError:
        return False, "未安装 dashscope，请先安装: pip install dashscope"
    except Exception as e:
        log.error("阿里云 TTS 失败: %s", e)
        return False, str(e)


def text_to_speech(
    text: str,
    output_mp3: str = "output.mp3",
    output_srt: Optional[str] = None,
    provider: str = "auto",  # auto / aliyun / edge
    voice: Optional[str] = None,
    rate: float = 1.0,
) -> Dict[str, Any]:
    """
    文本转语音

    Args:
        text: 要合成的文本
        output_mp3: 输出 MP3 路径
        output_srt: 输出 SRT 路径 (可选)
        provider: TTS 提供商 auto/aliyun/edge
        voice: 音色 ID
        rate: 语速 (1.0=正常)

    Returns:
        {
            "success": bool,
            "error": str,
            "mp3_path": str,
            "srt_path": str,
            "duration": float,
            "provider": str,
            "voice": str,
        }
    """
    result = {
        "success": False,
        "error": "",
        "mp3_path": output_mp3,
        "srt_path": output_srt,
        "duration": 0.0,
        "provider": "",
        "voice": "",
    }

    if not text.strip():
        result["error"] = "文本为空"
        return result

    # 断句
    sentences = _split_text_to_sentences(text)
    durations = [_estimate_duration(s, rate) for s in sentences]
    total_dur = sum(durations)

    # 生成 SRT（如果需要）
    if output_srt:
        _generate_srt(sentences, durations, output_srt)
        result["srt_path"] = output_srt

    # 选择提供商
    providers_to_try = []
    if provider == "aliyun":
        providers_to_try = ["aliyun"]
    elif provider == "edge":
        providers_to_try = ["edge"]
    else:  # auto
        providers_to_try = ["aliyun", "edge"]

    for prov in providers_to_try:
        if prov == "aliyun":
            v = voice or "longxiaobai"
            ok, err = _tts_aliyun(text, v, rate, output_mp3)
        else:
            v = voice or "zh-CN-XiaoxiaoNeural"
            ok, err = _tts_edge(text, v, rate, output_mp3)

        if ok:
            result["success"] = True
            result["provider"] = prov
            result["voice"] = v
            result["duration"] = total_dur
            log.info("TTS 成功: provider=%s, voice=%s, duration=%.1fs", prov, v, total_dur)
            return result
        else:
            log.warning("TTS %s 失败: %s，尝试下一个", prov, err)
            result["error"] = err

    result["success"] = False
    return result
