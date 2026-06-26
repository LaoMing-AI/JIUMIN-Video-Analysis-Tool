"""
视觉理解: Qwen-VL API 画面描述 + OCR
"""
from __future__ import annotations
import base64
import time
from pathlib import Path
from typing import List, Dict, Any

from ..utils.logger import get_logger
from ..utils.settings import get_setting
from .progress import ProgressReporter

log = get_logger("visual")


def _b64(path: Path) -> str:
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")


def _call_qwen_vl(image_path: Path, prompt: str) -> str:
    """调用 Qwen3-VL 视觉理解模型 (阿里云百炼 OpenAI 兼容模式)"""
    from openai import OpenAI
    api_key = get_setting("dashscope_api_key", "")
    model = get_setting("qwen_vl_model", "qwen3-vl-plus")
    base_url = get_setting("dashscope_base_url", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    if not api_key:
        raise RuntimeError("视觉分析需要配置通义千问 API Key")
    client = OpenAI(
        api_key=api_key,
        base_url=base_url,
    )
    data_uri = f"data:image/jpeg;base64,{_b64(image_path)}"

    # 构建额外参数 (enable_thinking / vl_high_resolution_images 非标准参数, 通过 extra_body 传入)
    extra_body = {}
    enable_thinking = get_setting("enable_thinking", False)
    if enable_thinking:
        extra_body["enable_thinking"] = True
        thinking_budget = get_setting("thinking_budget", 8192)
        if thinking_budget:
            extra_body["thinking_budget"] = thinking_budget
    vl_high_res = get_setting("vl_high_resolution", False)
    if vl_high_res:
        extra_body["vl_high_resolution_images"] = True

    for attempt in range(3):
        try:
            kwargs = dict(
                model=model,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": data_uri}},
                        {"type": "text", "text": prompt},
                    ],
                }],
                timeout=90,
            )
            if extra_body:
                kwargs["extra_body"] = extra_body
            resp = client.chat.completions.create(**kwargs)
            return resp.choices[0].message.content.strip()
        except Exception as e:
            log.warning("Qwen-VL 第 %d 次失败: %s", attempt + 1, e)
            time.sleep(2 ** attempt)
    raise RuntimeError("Qwen-VL 调用失败")


VISUAL_DESCRIBE_PROMPT = """请用 1-2 句中文简洁但精准地描述这张画面。
回答格式为一行：
景别(远景/全景/中景/近景/特写) | 运镜(固定/推/拉/横移/环绕/跟拍/升降) | 画面主体(人和物 + 动作) | 场景环境 | 光影(自然光/室内光/侧逆光/暖光/冷光等) | 色调与情绪
只回答这一行，不要任何多余解释。"""

OCR_PROMPT = "请提取画面中所有可读的文字（字幕/标题/贴纸/品牌名/路人字幕），按出现顺序用换行列出。如果完全没有文字，只回答'无'。不要描述画面，只列文字。"


def describe_frames(
    shots: List[Dict[str, Any]],
    reporter: ProgressReporter,
) -> List[Dict[str, Any]]:
    """对每个镜头的 mid_frame 做画面描述"""
    api_key = get_setting("dashscope_api_key", "")
    if not api_key:
        raise RuntimeError("视觉分析需要配置通义千问 API Key")

    total = len(shots)
    reporter.progress("visual", 0.73, f"画面描述中 (0/{total})...")

    for i, shot in enumerate(shots, 1):
        frame_path = Path(shot["mid_frame"])
        try:
            desc = _call_qwen_vl(frame_path, VISUAL_DESCRIBE_PROMPT)
            parts = [p.strip() for p in desc.split("|")]
            while len(parts) < 6:
                parts.append("")
            shot["shot_type"] = parts[0] or "中景"
            shot["camera_movement"] = parts[1] or "固定"
            shot["visual_content"] = parts[2] or ""
            shot["scene_env"] = parts[3] or ""
            shot["lighting"] = parts[4] or ""
            shot["tone_mood"] = parts[5] or ""
            shot["_describe_raw"] = desc
        except Exception as e:
            log.error("镜头 %d 画面描述失败: %s", i, e)
            shot["shot_type"] = shot.get("shot_type", "中景")
            shot["camera_movement"] = shot.get("camera_movement", "固定")
            shot["visual_content"] = ""
            shot["scene_env"] = ""
            shot["lighting"] = ""
            shot["tone_mood"] = ""

        pct = 0.73 + 0.12 * (i / total)
        if i % 5 == 0 or i == total:
            reporter.progress(
                "visual", pct,
                f"画面描述中 ({i}/{total})...",
            )

    reporter.progress("visual", 0.85, "画面描述完成")
    return shots


def ocr_key_frames(
    shots: List[Dict[str, Any]],
    reporter: ProgressReporter,
) -> List[Dict[str, Any]]:
    """对所有镜头做 OCR, 提取字幕/文字"""
    ocr_mode = get_setting("ocr_mode", "aliyun")
    api_key = get_setting("dashscope_api_key", "")
    if ocr_mode != "aliyun" or not api_key:
        for s in shots:
            s["ocr_text"] = ""
        return shots

    # 短视频 (≤10镜) 全部做OCR, 长视频选前8个
    n_ocr = min(len(shots), 10) if len(shots) <= 15 else min(len(shots), 8)
    sorted_shots = sorted(shots, key=lambda x: x.get("duration", 0), reverse=True)
    target = sorted_shots[:n_ocr]
    target_indices = {s["shot_index"] for s in target}

    ocr_count = 0
    for shot in shots:
        if shot["shot_index"] in target_indices:
            try:
                result = _call_qwen_vl(Path(shot["mid_frame"]), OCR_PROMPT)
                shot["ocr_text"] = result if result != "无" else ""
                if shot["ocr_text"]:
                    ocr_count += 1
            except Exception:
                shot["ocr_text"] = ""
        else:
            shot["ocr_text"] = ""

    reporter.log(f"OCR 完成 ({ocr_count} 帧识别到文字 / {n_ocr} 帧检测)")
    return shots
