"""
四合一报告生成器 — 共享模块

供 web 端 (api.py) 与 CLI 端 (cli.py) 共用, 输出与 web 「下载报告」按钮完全一致:
    1. 结构分析 (钩子评分 / 分镜概览 / BGM / 场景)
    2. 文案提取 (音频转录 / 逐镜头旁白 / OCR)
    3. 可复刻提示词 (Master Prompt / 分镜提示词 / 一句话标签)
    4. 质量评估 (综合得分 / 维度评价 / 全局风格)

支持格式: md / txt / docx / json (json 走原样 dump)
"""
from __future__ import annotations
import io
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict


# ─────────────────────────── 四合一 Markdown ───────────────────────────

def build_combined_report(result: Dict[str, Any]) -> str:
    """生成四合一 Markdown 报告 (与 web 端 /api/report?format=md 一致)"""
    asr = result.get("asr", {}) or result.get("transcription", {})
    breakdown = result.get("breakdown", {})
    prompts = result.get("prompts", {})
    hook = result.get("hook_analysis", {})
    meta = result.get("meta", {})
    global_style = result.get("global_style", {})

    vname = result.get("video_name", "视频报告")
    segs = breakdown.get("segments", [])
    duration = meta.get("duration", 0)
    resolution = meta.get("resolution", "")
    n_segs = len(segs)

    lines: list[str] = []
    lines.append(f"# {vname} 视频分析报告")
    lines.append("")
    lines.append("## 基本信息")
    lines.append(f"- 视频时长: {duration:.1f} 秒")
    lines.append(f"- 分镜数量: {n_segs} 个")
    lines.append(f"- 分辨率: {resolution}")
    lines.append(f"- 音频转写模式: {asr.get('mode', '无')}")
    lines.append("")
    lines.append("---")
    lines.append("")

    # ===== 1. 结构分析 =====
    lines.append("## 📊 结构分析")
    lines.append("")

    if hook:
        overall = hook.get("overall_score", 0)
        lines.append(f"### 前三秒钩子 — 综合评分 {overall}/10")
        lines.append("")
        lines.append("| 维度 | 得分 | 评价 |")
        lines.append("|------|------|------|")
        dim_map = [
            ("visual_impact", "视觉冲击力", "visual_comment"),
            ("language_hook", "语言钩子", "language_comment"),
            ("emotion_trigger", "情绪唤起", "emotion_comment"),
            ("information_density", "信息密度", "info_comment"),
            ("rhythm_control", "节奏掌控", "rhythm_comment"),
        ]
        for key, label, ckey in dim_map:
            lines.append(f"| {label} | {hook.get(key, 0)}/10 | {hook.get(ckey, '')} |")
        lines.append("")

    lines.append("### 分镜概览")
    lines.append("")
    lines.append("| 镜号 | 时间 | 景别 | 运镜 | 功能 | 画面内容 |")
    lines.append("|------|------|------|------|------|----------|")
    for s in segs:
        vs = (s.get("visual_content", "") or "")[:50]
        lines.append(
            f"| {s.get('segment_index','')} | {s.get('start_time',0):.1f}s-{s.get('end_time',0):.1f}s "
            f"| {s.get('shot_type','')} | {s.get('camera_movement','')} "
            f"| {s.get('function_tag','')} | {vs} |"
        )

    bgm_data = result.get("bgm", {}) or breakdown.get("bgm_analysis", {})
    if bgm_data:
        lines.append("")
        lines.append("### BGM 分析")
        bpm = bgm_data.get("bpm", 0)
        mood = bgm_data.get("mood", "") or bgm_data.get("emotion", {}).get("primary", "")
        key_str = bgm_data.get("key", "") or bgm_data.get("music_style", {}).get("primary", "")
        lines.append(f"- 节拍: {bpm} BPM")
        if mood:
            lines.append(f"- 情绪: {mood}")
        if key_str:
            lines.append(f"- 风格: {key_str}")

    scene = breakdown.get("scene_analysis", {})
    if scene:
        vt = scene.get("video_type", "")
        vtype_label = "🎨 创意型" if vt == "creative" else ("📊 严谨型" if vt == "factual" else "")
        lines.append("")
        lines.append("### 视频类型")
        if vtype_label:
            lines.append(f"- 类型判定: {vtype_label}")
        ps = scene.get("primary_scene", "")
        if ps:
            lines.append(f"- 主要场景: {ps}")
        vs = scene.get("video_style", {})
        if vs and vs.get("overall"):
            lines.append(f"- 视频风格: {vs['overall']}")
        target = vs.get("target_audience", []) if vs else []
        if target:
            lines.append(f"- 目标受众: {', '.join(target)}")

        recs = scene.get("platform_recommendations", [])
        if recs:
            lines.append("")
            lines.append("### 平台推荐")
            for rec in recs:
                lines.append(f"- **{rec.get('platform','')}** ({rec.get('suitability','')}): {rec.get('reason','')}")

    lines.append("")
    lines.append("---")

    # ===== 2. 文案提取 =====
    lines.append("")
    lines.append("## 📝 文案提取")
    lines.append("")

    lines.append("### 🔊 音频转录")
    lines.append("")
    asr_text = asr.get("text", "")
    if asr_text:
        lines.append(asr_text)
    else:
        lines.append("（无语音内容）")

    lines.append("")
    lines.append("### 逐镜头旁白/台词")
    lines.append("")
    for s in segs:
        dialogue = s.get("dialogue", "")
        if dialogue:
            lines.append(f"**镜头 {s.get('segment_index','')}** ({s.get('start_time',0):.1f}s - {s.get('end_time',0):.1f}s)")
            lines.append(f"  {dialogue}")
            lines.append("")

    lines.append("### 🖼️ 画面文字 (OCR)")
    lines.append("")
    for s in segs:
        ocr = s.get("on_screen_text", "")
        if ocr:
            lines.append(f"**镜头 {s.get('segment_index','')}** ({s.get('start_time',0):.1f}s - {s.get('end_time',0):.1f}s)")
            for line in ocr.split("\n"):
                lines.append(f"  {line}")
            lines.append("")

    lines.append("---")

    # ===== 3. 可复刻提示词 =====
    lines.append("")
    lines.append("## 🎬 可复刻提示词")
    lines.append("")

    mp = prompts.get("master_prompt", "")
    if mp:
        lines.append("### Master Prompt（全片版）")
        lines.append("")
        lines.append("```")
        lines.append(mp)
        lines.append("```")
        lines.append("")

    per_shot = prompts.get("per_shot", [])
    if per_shot:
        lines.append("### 分镜提示词")
        lines.append("")
        for ps in per_shot:
            lines.append(f"**镜头 {ps.get('index','')}** · {ps.get('shot_type','')} · {ps.get('duration','')}")
            full = ps.get("full", "")
            if full:
                lines.append("")
                lines.append(full)
            lines.append("")

    one_liners = prompts.get("one_liners", [])
    if one_liners:
        lines.append("### 一句话标签（Kling 多镜头）")
        lines.append("")
        for ol in one_liners:
            lines.append(f"- {ol}")
        lines.append("")

    lines.append("---")

    # ===== 4. 质量评估 =====
    lines.append("")
    lines.append("## 📈 质量评估")
    lines.append("")

    qr = prompts.get("quality_review", {})
    score = qr.get("score", hook.get("overall_score", 0))
    lines.append(f"### 综合得分: {score}/10")
    lines.append("")

    items = qr.get("items", [])
    for it in items:
        lines.append(f"**{it.get('name','')}** ")
        val = it.get("value", "")
        if val:
            lines.append(f"- {val}")
        ref = it.get("reference", "")
        if ref:
            lines.append(f"- 参考: {ref}")
        lines.append("")

    if global_style:
        lines.append("### 全局风格")
        lines.append(f"- 一句话: {global_style.get('one_sentence_summary','')}")
        lines.append(f"- 风格锚点: {global_style.get('style_anchor','')}")
        keywords = global_style.get("mood_keywords", [])
        if keywords:
            lines.append(f"- 情绪关键字: {', '.join(keywords)}")

    lines.append("")
    lines.append("---")
    lines.append(f"报告生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    return "\n".join(lines)


# ─────────────────────────── Markdown → 纯文本 ───────────────────────────

def md_to_text(md: str) -> str:
    """简单的 Markdown → 纯文本 (保留结构)"""
    txt = md
    txt = re.sub(r'^#{1,4}\s+', '', txt, flags=re.MULTILINE)
    txt = re.sub(r'\*\*(.+?)\*\*', r'\1', txt)
    txt = re.sub(r'\|', ' ', txt)
    txt = re.sub(r'`{1,3}', '', txt)
    txt = re.sub(r'^-+\s*$', '', txt, flags=re.MULTILINE)
    txt = re.sub(r'^---+$', '', txt, flags=re.MULTILINE)
    return txt


# ─────────────────────────── Word (.docx) ───────────────────────────

def build_docx(result: Dict[str, Any]) -> bytes:
    """生成 Word (.docx) 文档"""
    from docx import Document
    from docx.shared import Pt
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    doc = Document()
    style = doc.styles['Normal']
    font = style.font
    font.name = '微软雅黑'
    font.size = Pt(10.5)

    vname = result.get("video_name", "视频报告")

    title = doc.add_heading(f'{vname} 视频分析报告', level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER

    asr = result.get("asr", {}) or result.get("transcription", {})
    breakdown = result.get("breakdown", {})
    prompts = result.get("prompts", {})
    hook = result.get("hook_analysis", {})
    meta = result.get("meta", {})
    segs = breakdown.get("segments", [])

    # 基本信息
    doc.add_heading('基本信息', level=1)
    doc.add_paragraph(f'视频时长: {meta.get("duration",0):.1f} 秒')
    doc.add_paragraph(f'分镜数量: {len(segs)} 个')
    doc.add_paragraph(f'分辨率: {meta.get("resolution","")}')
    scene = breakdown.get("scene_analysis", {})
    if scene:
        vt = scene.get("video_type", "")
        vtype_label = "🎨 创意型" if vt == "creative" else ("📊 严谨型" if vt == "factual" else "未知")
        doc.add_paragraph(f'视频类型: {vtype_label}')
        if scene.get("primary_scene"):
            doc.add_paragraph(f'主要场景: {scene["primary_scene"]}')
        vs = scene.get("video_style", {})
        if vs and vs.get("overall"):
            doc.add_paragraph(f'视频风格: {vs["overall"]}')
        if vs and vs.get("target_audience"):
            doc.add_paragraph(f'目标受众: {", ".join(vs["target_audience"])}')

    # 1. 结构分析
    doc.add_heading('📊 结构分析', level=1)
    if hook:
        doc.add_heading(f'前三秒钩子 — 综合评分 {hook.get("overall_score",0)}/10', level=2)
        for dim, label in [("visual_impact","视觉冲击力"), ("language_hook","语言钩子"),
                           ("emotion_trigger","情绪唤起"), ("information_density","信息密度"),
                           ("rhythm_control","节奏掌控")]:
            doc.add_paragraph(f'{label}: {hook.get(dim,0)}/10 — {hook.get(dim+"_comment","")}')

    doc.add_heading('分镜概览', level=2)
    for s in segs:
        doc.add_paragraph(
            f'镜头{s.get("segment_index","")} | {s.get("start_time",0):.1f}s-{s.get("end_time",0):.1f}s | '
            f'{s.get("shot_type","")} | {s.get("camera_movement","")} | '
            f'{(s.get("visual_content","") or "")[:100]}'
        )

    # 2. 文案提取
    doc.add_heading('📝 文案提取', level=1)
    doc.add_heading('🔊 音频转录', level=2)
    asr_text = asr.get("text", "")
    doc.add_paragraph(asr_text if asr_text else "（无语音内容）")

    doc.add_heading('🖼️ 画面文字 (OCR)', level=2)
    for s in segs:
        ocr = s.get("on_screen_text", "")
        if ocr:
            doc.add_paragraph(f'镜头 {s.get("segment_index","")}:', style='List Bullet')
            doc.add_paragraph(ocr)

    # 3. 提示词
    doc.add_heading('🎬 可复刻提示词', level=1)
    mp = prompts.get("master_prompt", "")
    if mp:
        doc.add_heading('Master Prompt（全片版）', level=2)
        doc.add_paragraph(mp)

    qr = prompts.get("quality_review", {})
    if qr:
        doc.add_heading('📈 质量评估', level=1)
        doc.add_paragraph(f'综合得分: {qr.get("score",0)}/10')

    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.read()


# ─────────────────────────── 统一入口 ───────────────────────────

def render_report(result: Dict[str, Any], fmt: str) -> bytes | str:
    """
    统一入口: 给定 result 与 fmt, 返回对应格式的内容.
    fmt: 'md' | 'txt' | 'json' | 'docx'
    """
    fmt = fmt.lower()
    if fmt == "json":
        return json.dumps(result, ensure_ascii=False, indent=2)
    md = build_combined_report(result)
    if fmt == "md":
        return md
    if fmt == "txt":
        return md_to_text(md)
    if fmt == "docx":
        return build_docx(result)
    raise ValueError(f"unsupported format: {fmt}")


def default_output_path(video_path: Path, fmt: str) -> Path:
    """根据视频路径和格式生成默认输出文件名 (与 web 端一致: {video_name}_report.{ext})"""
    ext_map = {"md": ".md", "txt": ".txt", "json": ".json", "docx": ".docx"}
    return video_path.with_name(f"{video_path.stem}_report{ext_map[fmt]}")