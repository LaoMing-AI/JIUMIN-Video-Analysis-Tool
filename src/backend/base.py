"""
后端抽象基类: 定义流水线要调用的能力
所有具体后端 (cloud / local) 都实现这些方法
"""
from abc import ABC, abstractmethod
from pathlib import Path
from typing import List, Dict, Any


class BaseBackend(ABC):
    name: str = "base"

    @abstractmethod
    def describe_image(self, image_path: Path, prompt: str = "") -> str:
        """画面描述: 给我一段中文描述这个画面在演什么"""

    @abstractmethod
    def transcribe_audio(self, audio_path: Path, language: str = "zh") -> Dict[str, Any]:
        """ASR: 返回 {text, segments:[{start,end,text}], language}
        segments 的时间戳用于和画面/分镜对齐"""

    @abstractmethod
    def ocr_image(self, image_path: Path) -> str:
        """画面内的文字 (字幕/标题/贴纸)"""

    @abstractmethod
    def chat(self, system: str, user: str, json_mode: bool = False) -> str:
        """LLM 编排: 喂 system+user 提示, 拿回文本 (可能要求 JSON)"""

    @abstractmethod
    def analyze_music(self, audio_path: Path) -> Dict[str, Any]:
        """音乐特征: BPM/调性/能量/情绪(粗)"""
