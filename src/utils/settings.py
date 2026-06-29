"""
设置持久化: 把 API Key/模型选择等用户配置存到 data/settings.json
优先级: settings.json > .env > 默认值
"""
from __future__ import annotations
import json
import threading
from pathlib import Path
from typing import Any, Dict, Optional

from ..utils.logger import get_logger
from ..config import DATA_DIR

log = get_logger("settings")

_SETTINGS_PATH = DATA_DIR / "settings.json"
_lock = threading.Lock()

_defaults: Dict[str, Any] = {
    # UI 偏好
    "theme": "dark",
    # 通义千问 (阿里云百炼 - 国内)
    "dashscope_api_key": "",
    # base_url: 默认兼容模式; 如需指定地域/WorkspaceId, 填写完整地址
    # 例如: https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1
    "dashscope_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    # 视觉模型 (Qwen3-VL 系列)
    "qwen_vl_model": "qwen3-vl-plus",
    # 文本模型
    "qwen_llm_model": "qwen-plus",
    # 思考模式 (qwen3 系列混合思考模型)
    "enable_thinking": False,
    "thinking_budget": 8192,
    # 高分辨率图像识别
    "vl_high_resolution": False,
    "paraformer_model": "paraformer-v2",
    # ASR 模式: aliyun (阿里云Paraformer) | local (本地faster-whisper)
    "asr_mode": "aliyun",
    "whisper_model": "tiny",
    "whisper_compute_type": "int8",
    # 视觉模式: aliyun | local
    "visual_mode": "aliyun",
    "ocr_mode": "aliyun",
    # 服务
    "web_host": "127.0.0.1",
    "web_port": 8765,
    # 分析默认值
    "default_quality": "standard",
    "duration_limit_s": 600,
    # 合成配置
    "tts_provider": "auto",
    "tts_voice": "",
    "tts_rate": 1.0,
    "enable_subtitles": True,
    "subtitle_position": "bottom",
    "bgm_volume": 0.3,
    "video_transition": "none",
    "bgm_dir": "",
    # 兼容模式 (一般不用)
    "openai_api_key": "",
    "openai_base_url": "https://api.openai.com/v1",
    "openai_vl_model": "gpt-4o",
    "openai_llm_model": "gpt-4o-mini",
}


def _ensure_file():
    if not _SETTINGS_PATH.exists():
        _SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        _save_settings_nolock(_defaults)


def _save_settings_nolock(settings: Dict[str, Any]) -> Dict[str, Any]:
    """无锁版本的保存，供内部调用"""
    to_save = {}
    for k, v in settings.items():
        if k in _defaults and _defaults[k] != v:
            to_save[k] = v
        elif k not in _defaults:
            to_save[k] = v
    _SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(_SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(to_save, f, ensure_ascii=False, indent=2)
    log.info("设置已保存: %d 项", len(to_save))
    return _load_settings_nolock()


def _load_settings_nolock() -> Dict[str, Any]:
    """无锁版本的加载，供内部调用"""
    _ensure_file_nolock()
    try:
        with open(_SETTINGS_PATH, "r", encoding="utf-8") as f:
            user = json.load(f)
    except Exception:
        user = {}
    result = dict(_defaults)
    result.update(user)
    return result


def _ensure_file_nolock():
    if not _SETTINGS_PATH.exists():
        _SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        to_save = {}
        with open(_SETTINGS_PATH, "w", encoding="utf-8") as f:
            json.dump(to_save, f, ensure_ascii=False, indent=2)


def load_settings() -> Dict[str, Any]:
    """加载设置, 合并默认值"""
    with _lock:
        return _load_settings_nolock()


def save_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    """保存设置 (只保存非默认字段)"""
    with _lock:
        return _save_settings_nolock(settings)


def get_setting(key: str, default: Any = None) -> Any:
    s = load_settings()
    return s.get(key, default)


def update_setting(key: str, value: Any) -> Dict[str, Any]:
    s = load_settings()
    s[key] = value
    return save_settings(s)


def has_cloud_keys() -> bool:
    s = load_settings()
    return bool(s.get("dashscope_api_key"))


def validate_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    """校验设置, 返回 {ok, errors: []}"""
    errors = []
    if not settings.get("dashscope_api_key"):
        errors.append("请配置通义千问 API Key (阿里云百炼)")
    # workspace key 必须搭配专属 base_url
    key = settings.get("dashscope_api_key", "")
    base_url = settings.get("dashscope_base_url", "")
    if key.startswith("sk-ws-") and base_url == "https://dashscope.aliyuncs.com/compatible-mode/v1":
        errors.append("Workspace Key（sk-ws-开头）请修改 Base URL 为专属端点，否则会 404。"
                      "格式: https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1")
    # base_url 必须以 /compatible-mode/v1 结尾（OpenAI SDK 需要）
    if base_url and "/compatible-mode/v1" not in base_url:
        errors.append("Base URL 应以 /compatible-mode/v1 结尾，你填的可能是 DashScope 原生 API 地址（/api/v1），请改为兼容模式地址")
    asr_mode = settings.get("asr_mode", "aliyun")
    if asr_mode not in ("aliyun", "local"):
        errors.append("asr_mode 必须是 aliyun 或 local")
    quality = settings.get("default_quality", "standard")
    if quality not in ("economy", "standard", "quality"):
        errors.append("default_quality 必须是 economy/standard/quality")
    limit = settings.get("duration_limit_s", 600)
    if not isinstance(limit, (int, float)) or limit < 10 or limit > 3600:
        errors.append("时长限制应在 10-3600 秒之间")
    return {"ok": len(errors) == 0, "errors": errors}
