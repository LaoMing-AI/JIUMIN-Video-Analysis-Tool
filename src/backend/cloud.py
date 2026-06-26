"""
云端 API 后端 (主力):
- 视觉: 通义千问 Qwen-VL (中文强)  备选: OpenAI GPT-4o
- LLM:  Qwen-Plus / GPT-4o-mini
- ASR:  OpenAI Whisper API (音频<=25MB)
- OCR:  随视觉模型一起 (Qwen-VL 兼顾)
- 音乐: librosa 本地算 (这步很轻)
"""
from __future__ import annotations
import base64
import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List

from .base import BaseBackend
from ..config import (
    DASHSCOPE_API_KEY, QWEN_VL_MODEL, QWEN_LLM_MODEL,
    OPENAI_API_KEY, OPENAI_BASE_URL, OPENAI_VL_MODEL, OPENAI_LLM_MODEL,
)
from ..utils.logger import get_logger

log = get_logger("backend.cloud")


def _b64(path: Path) -> str:
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def _extract_json(text: str) -> Any:
    """从模型回复里抠 JSON (兼容 ```json ...``` 包裹)"""
    t = text.strip()
    if t.startswith("```"):
        m = re.search(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", t, re.S)
        if m:
            t = m.group(1)
    try:
        return json.loads(t)
    except Exception:
        m = re.search(r"(\{.*\}|\[.*\])", t, re.S)
        if m:
            try:
                return json.loads(m.group(1))
            except Exception:
                pass
        raise ValueError(f"无法解析 JSON: {text[:200]}")


class CloudBackend(BaseBackend):
    name = "cloud"

    # ---------- 视觉描述 ----------
    def describe_image(self, image_path: Path, prompt: str = "") -> str:
        prompt = prompt or "请用 1-2 句中文简洁描述这个画面正在发生什么,包括人物动作/场景/镜头景别(特写/中景/全景)。不要展开。\n"
        if DASHSCOPE_API_KEY:
            return self._qwen_vl(image_path, prompt)
        if OPENAI_API_KEY:
            return self._openai_vision(image_path, prompt)
        raise RuntimeError("未配置任何云端 API Key (DASHSCOPE_API_KEY / OPENAI_API_KEY)")

    def _qwen_vl(self, image_path: Path, prompt: str) -> str:
        from openai import OpenAI
        client = OpenAI(
            api_key=DASHSCOPE_API_KEY,
            base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        )
        data_uri = f"data:image/jpeg;base64,{_b64(image_path)}"
        for attempt in range(3):
            try:
                resp = client.chat.completions.create(
                    model=QWEN_VL_MODEL,
                    messages=[{
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": data_uri}},
                            {"type": "text", "text": prompt},
                        ],
                    }],
                    timeout=60,
                )
                return resp.choices[0].message.content.strip()
            except Exception as e:
                log.warning("Qwen-VL 第 %d 次失败: %s", attempt + 1, e)
                time.sleep(2 ** attempt)
        raise RuntimeError("Qwen-VL 调用失败")

    def _openai_vision(self, image_path: Path, prompt: str) -> str:
        from openai import OpenAI
        client = OpenAI(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL)
        data_uri = f"data:image/jpeg;base64,{_b64(image_path)}"
        resp = client.chat.completions.create(
            model=OPENAI_VL_MODEL,
            messages=[{
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": data_uri}},
                    {"type": "text", "text": prompt},
                ],
            }],
            timeout=60,
        )
        return resp.choices[0].message.content.strip()

    # ---------- ASR ----------
    def transcribe_audio(self, audio_path: Path, language: str = "zh") -> Dict[str, Any]:
        if not OPENAI_API_KEY:
            raise RuntimeError("Whisper API 需要 OPENAI_API_KEY")
        from openai import OpenAI
        client = OpenAI(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL)
        with open(audio_path, "rb") as f:
            resp = client.audio.transcriptions.create(
                model="whisper-1",
                file=f,
                language=language if language else None,
                response_format="verbose_json",
                timestamp_granularities=["segment"],
            )
        segs = []
        for s in (resp.segments or []):
            segs.append({
                "start": float(s.start),
                "end": float(s.end),
                "text": s.text.strip(),
            })
        return {"text": resp.text.strip(), "segments": segs, "language": resp.language}

    # ---------- OCR (用 VL 模型顺手做) ----------
    def ocr_image(self, image_path: Path) -> str:
        prompt = "请提取画面中所有可读的文字(字幕/标题/贴纸/品牌名),按出现顺序用换行列出。如果没有文字,回答 '无'。\n"
        return self.describe_image(image_path, prompt)

    # ---------- LLM 编排 ----------
    def chat(self, system: str, user: str, json_mode: bool = False) -> str:
        if DASHSCOPE_API_KEY:
            return self._qwen_chat(system, user, json_mode)
        if OPENAI_API_KEY:
            return self._openai_chat(system, user, json_mode)
        raise RuntimeError("未配置任何 LLM API Key")

    def _qwen_chat(self, system: str, user: str, json_mode: bool) -> str:
        from openai import OpenAI
        client = OpenAI(api_key=DASHSCOPE_API_KEY,
                        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1")
        kwargs = dict(model=QWEN_LLM_MODEL, timeout=120)
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        resp = client.chat.completions.create(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            **kwargs,
        )
        return resp.choices[0].message.content.strip()

    def _openai_chat(self, system: str, user: str, json_mode: bool) -> str:
        from openai import OpenAI
        client = OpenAI(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL)
        kwargs = dict(model=OPENAI_LLM_MODEL, timeout=120)
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        resp = client.chat.completions.create(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            **kwargs,
        )
        return resp.choices[0].message.content.strip()

    # ---------- 音乐分析 (本地 librosa, 这步本身很轻) ----------
    def analyze_music(self, audio_path: Path) -> Dict[str, Any]:
        import librosa
        import numpy as np
        y, sr = librosa.load(str(audio_path), sr=None, mono=True)
        if len(y) < sr * 2:
            return {"bpm": 0, "energy": 0.0, "key": "N/A", "mood": "未知"}
        tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
        bpm = float(np.atleast_1d(tempo)[0])
        rms = float(np.mean(librosa.feature.rms(y=y)))
        # 粗略调性估计 (Krumhansl-Schmuckler)
        chroma = librosa.feature.chroma_cqt(y=y, sr=sr).mean(axis=1)
        key_names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
        major_profile = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
        minor_profile = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
        major_corr = np.correlate(chroma, major_profile)
        minor_corr = np.correlate(chroma, minor_profile)
        if major_corr.max() > minor_corr.max():
            key = key_names[int(major_corr.argmax())] + " 大调"
        else:
            key = key_names[int(minor_corr.argmax())] + " 小调"
        if bpm < 80:
            mood = "舒缓/慢热"
        elif bpm < 120:
            mood = "平稳/叙事"
        elif bpm < 150:
            mood = "欢快/紧张"
        else:
            mood = "高能/炸裂"
        return {
            "bpm": round(bpm, 1),
            "energy": round(rms, 4),
            "key": key,
            "mood": mood,
        }
