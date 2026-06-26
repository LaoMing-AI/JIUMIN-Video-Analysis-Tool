"""
论文级视频提示词生成器

输入: breakdown_data (分镜数据) + hook_analysis (钩子分析) + asr_data (语音文字)
输出: 
  - per_shot_prompts: 每个镜头独立的 8 段式提示词
  - master_prompt:   全片合并版 (粘贴即用)
  - one_liners:      每镜头一句话总结 (Kling 多镜头模式)
  - quality_review:  质量评估

8 段式结构:
  ① 主体层 Subject    - 人物/物品外观+动作+神态
  ② 镜头层 Camera     - 景别+运镜+速度+角度
  ③ 光影层 Lighting   - 光向+色温+光质+氛围
  ④ 质感层 Texture    - 材质+颗粒+色彩体系
  ⑤ 声音层 Audio      - 环境声+动效+空间感
  ⑥ 正面约束 Quality+ - 超写实/电影感/8K 等
  ⑦ 负面约束 Quality- - 防崩词
  ⑧ 一句话总结 Summary - 核心美学+情绪关键词

设计哲学 (参考用户的银河倒影示例):
  - 真实 + 克制 + 高级感
  - 每个词都有重量，不堆砌
  - 三层: 世界观 / 镜头语言 / 质感
"""
from __future__ import annotations
from typing import Any, Dict, List, Tuple


# ===== 通用约束词库 (Seedance 2.0 / 即梦 / Kling 通用) =====

QUALITY_PLUS = (
    "超写实摄影，电影感构图，真实材质，真实光影，"
    "HDR，高动态范围，全局光照，体积光，柔和辉光，"
    "细腻颗粒感，超高细节，空间纵深感，8K超高清，"
    "壁纸级画质，大师级摄影作品"
)

QUALITY_MINUS = (
    "高饱和度，荧光色，赛博朋克，夸张特效，"
    "过曝，过锐化，低清晰度，AI感过强，动漫风，插画风，油画风，"
    "五官变形，手指畸形，面部崩坏，服装漂移，穿模，"
    "文字，logo，水印，字幕，多余人物，多余物体，杂乱背景"
)


def _shot_duration_label(shot: Dict[str, Any]) -> str:
    start = shot.get("start_time", 0)
    end = shot.get("end_time", 0)
    return f"{start:.1f}s - {end:.1f}s"


def _shot_duration_seconds(shot: Dict[str, Any]) -> float:
    return shot.get("end_time", 0) - shot.get("start_time", 0)


def _ratio_label(meta: Dict[str, Any]) -> str:
    w = meta.get("width", 0)
    h = meta.get("height", 0)
    if w == 0 or h == 0:
        return "自动"
    ratio = w / h
    if ratio > 1.5:
        return "横屏 16:9"
    if ratio < 0.7:
        return "竖屏 9:16"
    return f"{w}x{h}"


# ==================================================================
# 单镜头 8 段式提示词
# ==================================================================

def craft_shot_prompt(
    shot: Dict[str, Any],
    global_style: Dict[str, Any],
    index: int,
) -> Dict[str, str]:
    """
    为单个镜头生成 8 段式提示词。

    shot 关键字段:
      start_time, end_time, shot_type, camera_movement,
      visual_content, function_tag, world_view, texture_notes,
      dialogue, audio_description

    global_style 关键字段:
      subject_summary, lighting_summary, texture_summary,
      mood_keywords, audio_summary, ratio
    """
    shot_dur = _shot_duration_seconds(shot)
    subject_text = _build_subject(shot, global_style)
    camera_text = _build_camera(shot, shot_dur)
    lighting_text = _build_lighting(shot, global_style)
    texture_text = _build_texture(shot, global_style)
    audio_text = _build_audio(shot, global_style)
    one_liner = _build_one_liner(shot, global_style)

    return {
        "index": index,
        "shot_type": shot.get("shot_type", ""),
        "duration": f"{shot_dur:.1f}s",
        "time_range": _shot_duration_label(shot),
        "subject": subject_text,
        "camera": camera_text,
        "lighting": lighting_text,
        "texture": texture_text,
        "audio": audio_text,
        "quality_plus": QUALITY_PLUS,
        "quality_minus": QUALITY_MINUS,
        "one_liner": one_liner,
        "full": _merge_full(
            subject_text, camera_text, lighting_text,
            texture_text, audio_text,
        ),
    }


def _build_subject(shot: Dict[str, Any], g: Dict[str, Any]) -> str:
    parts = []
    parts.append(g.get("subject_summary", "主体人物"))
    if shot.get("visual_content"):
        parts.append(shot["visual_content"])
    if shot.get("function_tag"):
        tag = shot["function_tag"]
        if "钩子" in tag:
            parts.append("视线凝聚点置于画面视觉中心")
        elif "高潮" in tag:
            parts.append("情绪张力饱满")
        elif "收尾" in tag:
            parts.append("情绪缓慢回落")
    if shot.get("dialogue"):
        parts.append(f'人物开口说话，台词为"{shot["dialogue"]}"')
    return "，".join(parts) + "。"


def _build_camera(shot: Dict[str, Any], dur: float) -> str:
    shot_type = shot.get("shot_type", "中景")
    movement = shot.get("camera_movement", "固定镜头")
    if "固定" in movement or "静止" in movement:
        speed = "静止不动"
    elif dur < 2:
        speed = "快速"
    elif dur < 4:
        speed = "中速"
    else:
        speed = "缓慢"
    return f"{shot_type}，{movement}，{speed}节奏，画面稳定流畅，无抖动。"


def _build_lighting(shot: Dict[str, Any], g: Dict[str, Any]) -> str:
    parts = []
    parts.append(g.get("lighting_summary", "自然光，柔和均匀"))
    tag = shot.get("function_tag", "")
    if "钩子" in tag or "高潮" in tag:
        parts.append("主光源强度略高，明暗对比增强")
    elif "收尾" in tag:
        parts.append("光线逐渐柔化，整体偏暗")
    return "，".join(parts) + "。"


def _build_texture(shot: Dict[str, Any], g: Dict[str, Any]) -> str:
    parts = []
    if shot.get("texture_notes"):
        parts.append(shot["texture_notes"])
    parts.append(g.get("texture_summary", "低饱和度，电影感色调"))
    return "，".join(parts) + "。"


def _build_audio(shot: Dict[str, Any], g: Dict[str, Any]) -> str:
    parts = []
    if shot.get("audio_description"):
        parts.append(shot["audio_description"])
    if shot.get("dialogue"):
        parts.append(f'人物说话声，台词: "{shot["dialogue"]}"')
    if not parts:
        parts.append(g.get("audio_summary", "环境自然声"))
    return "，".join(parts) + "。"


def _build_one_liner(shot: Dict[str, Any], g: Dict[str, Any]) -> str:
    shot_type = shot.get("shot_type", "中景")
    tag = shot.get("function_tag", "")
    mood = "、".join(g.get("mood_keywords", [])[:3])
    visual = shot.get("visual_content", "")[:20]
    anchor = g.get("style_anchor", "真实克制")
    if tag:
        return f"{anchor} + {mood} + {shot_type}({tag}) + {visual}"
    return f"{anchor} + {mood} + {shot_type} + {visual}"


def _merge_full(subject, camera, lighting, texture, audio) -> str:
    return (
        f"{subject}\n"
        f"{camera}\n"
        f"{lighting}\n"
        f"{texture}\n"
        f"声音: {audio}\n"
        f"画质: {QUALITY_PLUS}\n"
        f"负面: {QUALITY_MINUS}"
    )


# ==================================================================
# Master Prompt (全片合并版)
# ==================================================================

def craft_master_prompt(
    breakdown: Dict[str, Any],
    global_style: Dict[str, Any],
    shot_prompts: List[Dict[str, str]],
) -> str:
    """生成可直接粘贴到 Seedance / 可灵 / Runway 的全片 Master Prompt"""
    meta = breakdown.get("meta", {})
    ratio = _ratio_label(meta)
    duration = breakdown.get("duration", 0)
    n_shots = len(shot_prompts)

    shot_summaries = "\n".join(
        f"  镜头{p['index']} ({p['duration']}): {p['shot_type']} · {p['one_liner']}"
        for p in shot_prompts
    )

    return f"""# Master Prompt · 全片版
# 时长: {duration:.1f}s · {n_shots} 个镜头 · {ratio}
# 一句话总览: {global_style.get('one_sentence_summary', '')}

━━━ 主体 ━━━
{global_style.get('subject_summary', '')}

━━━ 运镜策略 ━━━
{global_style.get('camera_strategy', '')}
镜头节奏: 共 {n_shots} 个镜头，平均单镜头 {duration / max(n_shots, 1):.1f} 秒

━━━ 光影系统 ━━━
{global_style.get('lighting_summary', '')}

━━━ 色彩与质感 ━━━
{global_style.get('texture_summary', '')}
情绪关键词: {', '.join(global_style.get('mood_keywords', []))}

━━━ 声音设计 ━━━
{global_style.get('audio_summary', '')}

━━━ 分镜总览 ━━━
{shot_summaries}

━━━ 正面约束 ━━━
{QUALITY_PLUS}

━━━ 负面约束 ━━━
{QUALITY_MINUS}

━━━ 一句话总结 ━━━
{global_style.get('one_sentence_summary', '')}
"""


# ==================================================================
# 质量评估
# ==================================================================

def quality_review(
    breakdown: Dict[str, Any],
    shot_prompts: List[Dict[str, str]],
) -> Dict[str, Any]:
    """按编导 Agent-B 知识库做景别比例/节奏评估"""
    shots = breakdown.get("segments", [])
    if not shots:
        return {"score": 0, "items": []}

    # 景别计数
    counts = {"远景": 0, "全景": 0, "中景": 0, "近景": 0, "特写": 0, "其他": 0}
    for s in shots:
        st = s.get("shot_type", "")
        for k in counts:
            if k in st:
                counts[k] += 1
                break
        else:
            counts["其他"] += 1

    total = len(shots)
    r = lambda n: round(n / total * 100, 1) if total else 0

    # 同景别连续检测
    max_streak = 1
    cur = 1
    for i in range(1, len(shots)):
        a = shots[i - 1].get("shot_type", "")
        b = shots[i].get("shot_type", "")
        if a == b:
            cur += 1
            max_streak = max(max_streak, cur)
        else:
            cur = 1

    # 景别跳跃检测
    order = ["大远景", "远景", "全景", "中景", "近景", "特写", "极特写"]

    def order_idx(s):
        for i, o in enumerate(order):
            if o in s:
                return i
        return 3  # 默认中景

    jumps = 0
    for i in range(1, len(shots)):
        a = order_idx(shots[i - 1].get("shot_type", ""))
        b = order_idx(shots[i].get("shot_type", ""))
        if abs(a - b) >= 3:
            jumps += 1

    items = []
    # 景别比例
    pano = counts["全景"] + counts["远景"]
    mid = counts["中景"]
    close = counts["近景"] + counts["特写"]
    ratio_ok = (pano > 0 and mid > 0 and close > 0)
    items.append({
        "name": "景别多样性",
        "value": f"远景{counts['远景']}·全景{counts['全景']}·中景{counts['中景']}·近景{counts['近景']}·特写{counts['特写']}",
        "pass": ratio_ok,
    })

    # 3:5:2 比例检查 (宽松: 全景+远景 20-40%, 中景 40-70%, 近景+特写 10-35%)
    pano_pct = r(pano)
    mid_pct = r(mid)
    close_pct = r(close)
    ratio_352 = (20 <= pano_pct <= 45 and 35 <= mid_pct <= 75 and 5 <= close_pct <= 40)
    items.append({
        "name": "景别比例",
        "value": f"全景类 {pano_pct}% · 中景 {mid_pct}% · 近特类 {close_pct}%",
        "pass": ratio_352,
        "reference": "理想比例 全景:中景:近景 ≈ 3:5:2",
    })

    items.append({
        "name": "同景别连续",
        "value": f"最长连续 {max_streak} 个",
        "pass": max_streak <= 2,
        "reference": "连续不超过 2 个，避免观众视觉疲劳",
    })

    items.append({
        "name": "景别跳跃",
        "value": f"{jumps} 处跳跃",
        "pass": jumps <= 1,
        "reference": "循序渐进: 远景→全景→中景→近景→特写，避免大跳",
    })

    # 黄金开场
    first_shot = shots[0].get("shot_type", "") if shots else ""
    golden_open = any(k in first_shot for k in ["远景", "全景", "特写"])
    items.append({
        "name": "黄金开场",
        "value": f"开场为 {first_shot}",
        "pass": golden_open,
        "reference": "开场用远景建立空间，或用特写制造悬念",
    })

    # 综合评分
    score = sum(1 for it in items if it["pass"]) / len(items) * 10
    return {
        "score": round(score, 1),
        "items": items,
        "shot_type_counts": counts,
    }


# ==================================================================
# 主入口: 生成完整提示词报告
# ==================================================================

def generate_all_prompts(
    breakdown: Dict[str, Any],
    hook_analysis: Dict[str, Any],
    asr_data: Dict[str, Any],
    global_style: Dict[str, Any],
) -> Dict[str, Any]:
    """
    统一入口: 输入分镜/钩子/ASR/全局风格, 输出完整提示词包。
    """
    shots = breakdown.get("segments", [])

    # 1. 逐镜头提示词
    shot_prompts = []
    for i, s in enumerate(shots, 1):
        shot_prompts.append(craft_shot_prompt(s, global_style, i))

    # 2. Master Prompt
    master = craft_master_prompt(breakdown, global_style, shot_prompts)

    # 3. 一句话列表 (Kling 多镜头模式友好)
    one_liners = [f"镜头{p['index']}: {p['one_liner']}" for p in shot_prompts]

    # 4. 质量评估
    review = quality_review(breakdown, shot_prompts)

    return {
        "per_shot": shot_prompts,
        "master_prompt": master,
        "one_liners": one_liners,
        "quality_review": review,
    }
