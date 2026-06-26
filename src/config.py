"""
全局配置加载 (从 .env 读取,环境变量优先级最高)
"""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=False)


def _bool(name: str, default: bool = False) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "y", "on")


def _str(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


# ===== 路径 =====
DATA_DIR = Path(_str("DATA_DIR", "./data"))
OUTPUT_DIR = Path(_str("OUTPUT_DIR", "./outputs"))
if not DATA_DIR.is_absolute():
    DATA_DIR = (BASE_DIR / DATA_DIR).resolve()
if not OUTPUT_DIR.is_absolute():
    OUTPUT_DIR = (BASE_DIR / OUTPUT_DIR).resolve()

UPLOAD_DIR = DATA_DIR / "uploads"
FRAMES_DIR = DATA_DIR / "frames"
AUDIO_DIR = DATA_DIR / "audio"

for d in (UPLOAD_DIR, FRAMES_DIR, AUDIO_DIR, OUTPUT_DIR):
    d.mkdir(parents=True, exist_ok=True)

# ===== 云端 API =====
DASHSCOPE_API_KEY = _str("DASHSCOPE_API_KEY")
QWEN_VL_MODEL = _str("QWEN_VL_MODEL", "qwen-vl-plus")
QWEN_LLM_MODEL = _str("QWEN_LLM_MODEL", "qwen-plus")

OPENAI_API_KEY = _str("OPENAI_API_KEY")
OPENAI_BASE_URL = _str("OPENAI_BASE_URL", "https://api.openai.com/v1")
OPENAI_VL_MODEL = _str("OPENAI_VL_MODEL", "gpt-4o")
OPENAI_LLM_MODEL = _str("OPENAI_LLM_MODEL", "gpt-4o-mini")

# ===== ASR =====
ASR_MODE = _str("ASR_MODE", "cloud")  # cloud | local
WHISPER_MODEL = _str("WHISPER_MODEL", "tiny")
WHISPER_COMPUTE_TYPE = _str("WHISPER_COMPUTE_TYPE", "int8")

# ===== 视觉/OCR =====
VISUAL_MODE = _str("VISUAL_MODE", "cloud")
OCR_MODE = _str("OCR_MODE", "cloud")

# ===== Web =====
WEB_HOST = _str("WEB_HOST", "127.0.0.1")
WEB_PORT = int(_str("WEB_PORT", "8765"))


def has_cloud_llm() -> bool:
    return bool(DASHSCOPE_API_KEY or OPENAI_API_KEY)


def has_cloud_vl() -> bool:
    return bool(DASHSCOPE_API_KEY or OPENAI_API_KEY)
