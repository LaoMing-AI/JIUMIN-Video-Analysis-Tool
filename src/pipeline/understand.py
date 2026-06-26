"""
LLM 综合编排:
  输入: 每帧描述 + ASR + BGM
  输出:
    1. breakdown_data (report-generator 兼容格式)
    2. hook_analysis (前三秒钩子 5 维评分)
    3. global_style  (prompt_craft 需要的全局风格字典)
"""
from __future__ import annotations
import json
import re
from pathlib import Path
from typing import List, Dict, Any, Tuple

from ..utils.logger import get_logger
from ..utils.settings import get_setting
from .progress import ProgressReporter

log = get_logger("understand")


SYSTEM_PROMPT = """你是一位世界级短视频策略分析师和 AI 视频导演，拥有以下双重能力：

A. 因果拆解能力 — 你从不停留在"这个镜头好看"，你追问**为什么**：
   - 这个画面为什么能抓住人？是构图产生了视觉重心，还是色彩对比制造了信息层级？
   - 这句台词为什么有效？是悬念/身份认同/利益承诺/情绪共振中的哪一个机制在起作用？
   - 这个节奏为什么舒服？是画面切换与 BGM 节拍耦合，还是信息密度呈"松→紧→爆"的叙事弧线？
   - 这个钩子为什么能留人？是触发好奇心缺口，还是唤醒了观众的身份焦虑或渴望？

B. 双模式切换 — 自动判断视频类型，采用对应的分析方法：

   【创意型视频】（短剧/搞笑/Vlog/影视混剪/视觉艺术/脑洞内容）
   → 方法：大胆想象，你关注的是情感曲线、意外性、情绪张力、视觉新鲜感
   → 优化可天马行空，鼓励反套路、打破预期、制造惊喜

   【严谨型视频】（知识科普/商业分析/政府宣传/企业介绍/产品测评/新闻报道/招商/政务）
   → 方法：理性克制，你关注的是信任链条、信息可信度、平台算法偏好、真实留存率
   → 深思以下问题（但结论融进评分和优化建议中，不单独列出）：
     · 这前三秒真的能留住人吗？抖音用户0.5秒决定滑走——给了什么理由不滑？
     · 平台推荐算法想要什么？高完播率、高互动率——这个内容能做到吗？瓶颈在哪？
     · 目标受众在这个场景下的真实心理是什么？是"我需要这个信息"还是"我被娱乐到"？
     · 每一个画面/每一句台词都不可替代吗？有没有可以砍掉的废话？

判断标准：如果视频BGM严肃、画面多为实拍场景、涉及官方品牌/机构/产品、缺乏戏剧性冲突，
则为【严谨型】；如果BGM活泼、画面有剪辑创意、有人物表演/剧情/特效，则为【创意型】。

输出必须是严格的 JSON，不能有任何多余文字。"""


USER_PROMPT_TEMPLATE = """
## 视频基本信息
- 时长: {duration:.1f} 秒
- 分辨率: {resolution}
- BGM: {bgm_mood}, BPM {bgm_bpm}
- 语言: 中文

## 镜头列表
{shots_text}

## ASR 全文
{asr_text}

## 输出要求

请输出 JSON，结构如下：
```json
{{
  "segments": [
    {{
      "segment_index": 1,
      "start_time": 0.0,
      "end_time": 3.0,
      "shot_type": "特写",
      "camera_movement": "缓慢推镜",
      "function_tag": "钩子",
      "visual_content": "人物面部特写，眼神坚定...",
      "world_view": "北京胡同四合院，老木门斑驳...",
      "texture_notes": "自然光，暖色调，胶片颗粒感",
      "dialogue": "你知道为什么...",
      "on_screen_text": "画面中出现的文字: 标题'XX策划', 水印@XXX"
    }}
  ],
  "hook_analysis": {{
    "overall_score": 8.0,
    "visual_impact": 8.0,
    "visual_comment": "...",
    "language_hook": 7.5,
    "language_comment": "...",
    "emotion_trigger": 7.0,
    "emotion_comment": "...",
    "information_density": 7.5,
    "info_comment": "...",
    "rhythm_control": 8.0,
    "rhythm_comment": "...",
    "hook_type": "反差型",
    "strengths": ["...", "..."],
    "weaknesses": ["..."],
    "suggestions": ["...", "..."],
    "retention_prediction": "高：70%以上，因为..."
  }},
  "global_style": {{
    "subject_summary": "一位 28 岁中国男性职场人，穿藏青色西装...",
    "camera_strategy": "手持跟拍为主，景别循序渐进，节奏前紧后松",
    "lighting_summary": "自然光为主，侧逆光勾勒轮廓，暖黄色调",
    "texture_summary": "低饱和度，电影感色调，轻微颗粒感，真实克制",
    "mood_keywords": ["治愈", "安静", "怀旧", "克制"],
    "audio_summary": "环境自然声 + 轻量 BGM，人声清晰",
    "style_anchor": "真实克制",
    "one_sentence_summary": "真实克制 + 治愈怀旧 + 暖色调 + 电影感"
  }},
  "scene_analysis": {{
    "primary_scene": "室内办公室",
    "video_type": "creative",
    "video_style": {{"overall": "职场剧情", "target_audience": ["25-35岁职场人"]}},
    "platform_recommendations": [
      {{"platform": "抖音", "suitability": "9/10", "reason": "..."}},
      {{"platform": "小红书", "suitability": "7/10", "reason": "..."}}
    ]
  }}
}}
```

重要要求:
1. segment_index 与输入镜头一一对应，数量必须一致 —— **必须为输入的每一个镜头都输出一个 segment，不允许省略、合并、截断任何一个镜头（包括中间的过渡镜头和尾段的镜头）**
2. shot_type 只能用: 远景 / 全景 / 中景 / 近景 / 特写
3. function_tag 从: 钩子 / 铺垫 / 转折 / 高潮 / 收尾 / CTA 中选
4. world_view 描述世界观层（场景/氛围/空间）
5. texture_notes 描述质感层（材质/光影/色调/颗粒）
6. on_screen_text 务必提取输入中 OCR 识别到的所有画面文字（字幕/标题/贴纸/LOGO/品牌名）, 没有则填空字符串
7. 前三秒分析只看前 3 秒的镜头（可能 1-2 个镜头）
8. 评分 1-10 分，8 分以上说明强，6-8 中等，6 以下弱

【因果推理要求】（内部思考，体现在评分和优化建议中，不单独成为输出字段）：
9. video_type 字段：自动判断为 "creative"（创意型）或 "factual"（严谨型）
10. 每一项 comment、strengths/weaknesses/suggestions 必须包含**因为…所以…**的因果逻辑，不能只是描述
11. 优化建议必须具体可行：告诉对方"在哪个时间点、加什么、替换什么"，不是泛泛而谈
12. 严谨型视频的优化建议要直面核心问题：这个内容凭什么能留住人？对于平台算法有什么吸引力？
13. 创意型视频的优化要大胆：可以建议加入意外转折、打破第四面墙、反差萌等手法

14. hook_type 从: 反差型 / 数字钩子 / 痛点钩子 / 好奇型 / 身份标签型 / 案例代入型 / 对比冲击型 / 反常识型 / 问题直接型 中选

【镜头完整性要求 — 不可妥协】
15. segments 数组的长度必须等于"镜头列表"的镜头总数。无论视频多长、有多少个镜头，都要全部逐个输出（哪怕有 50 个、100 个分镜也必须全部输出）
16. 严禁出现以下情况:
    - 截断到前 N 个镜头
    - 把多个镜头合并成一个
    - 把长视频浓缩成几个"代表镜头"
    - 漏写中间或末尾的镜头
17. visual_content 字段要写出**这个镜头独有的画面内容**，不能写成泛泛的"画面流畅"、"人物走动"，要具体到人物动作、表情、道具、空间关系、色调等细节
18. 哪怕是过渡镜头（功能为铺垫），也要写出它实际呈现了什么画面，不能用"无特殊画面"搪塞
"""


def _format_shots_text(shots: List[Dict[str, Any]]) -> str:
    lines = []
    for s in shots:
        idx = s.get("shot_index", 0)
        start = s.get("start_time", 0)
        end = s.get("end_time", 0)
        visual = s.get("visual_content", s.get("_describe_raw", ""))[:80]
        dialogue = s.get("dialogue", "")[:40]
        ocr = s.get("ocr_text", "")[:40]
        lines.append(
            f"镜头{idx} ({start:.1f}s-{end:.1f}s):\n"
            f"  画面: {visual}\n"
            f"  台词: {dialogue}\n"
            f"  OCR: {ocr}\n"
        )
    return "\n".join(lines)


def _call_llm(system: str, user: str) -> str:
    """调用通义千问 LLM (阿里云百炼 OpenAI 兼容模式)"""
    from openai import OpenAI
    api_key = get_setting("dashscope_api_key", "")
    model = get_setting("qwen_llm_model", "qwen-plus")
    base_url = get_setting("dashscope_base_url", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    if not api_key:
        raise RuntimeError("LLM 综合需要配置通义千问 API Key")
    client = OpenAI(
        api_key=api_key,
        base_url=base_url,
    )

    # 构建额外参数 (思考模式)
    extra_body = {}
    enable_thinking = get_setting("enable_thinking", False)
    if enable_thinking:
        extra_body["enable_thinking"] = True
        thinking_budget = get_setting("thinking_budget", 8192)
        if thinking_budget:
            extra_body["thinking_budget"] = thinking_budget

    kwargs = dict(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        response_format={"type": "json_object"},
        timeout=180,
    )
    if extra_body:
        kwargs["extra_body"] = extra_body
    resp = client.chat.completions.create(**kwargs)
    return resp.choices[0].message.content.strip()


def _extract_json(text: str) -> Dict[str, Any]:
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"(\{.*\})", text, re.S)
        if m:
            return json.loads(m.group(1))
        raise


def run_understand(
    shots: List[Dict[str, Any]],
    meta: Dict[str, Any],
    asr_data: Dict[str, Any],
    bgm_data: Dict[str, Any],
    reporter: ProgressReporter,
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    """
    LLM 综合编排主入口。
    返回: (breakdown_data, hook_analysis, global_style)
    """
    reporter.progress("understand", 0.86, "LLM 综合分析中...")

    shots_text = _format_shots_text(shots)
    asr_text = asr_data.get("text", "")[:2000]
    bgm_mood = bgm_data.get("mood", "未知")
    bgm_bpm = bgm_data.get("bpm", 0)

    user_prompt = USER_PROMPT_TEMPLATE.format(
        duration=meta["duration"],
        resolution=meta["resolution"],
        bgm_mood=bgm_mood,
        bgm_bpm=bgm_bpm,
        shots_text=shots_text,
        asr_text=asr_text or "（无语音内容）",
    )

    try:
        raw = _call_llm(SYSTEM_PROMPT, user_prompt)
        result = _extract_json(raw)
    except Exception as e:
        log.error("LLM 综合失败: %s", e)
        raise

    segments = result.get("segments", [])
    hook_analysis = result.get("hook_analysis", {})
    global_style = result.get("global_style", {})
    scene_analysis = result.get("scene_analysis", {})

    # 对齐 segment_index 与原始 shot
    # （LLM 可能改了数量，我们信任 LLM 的输出）
    n = len(segments)
    reporter.log(f"LLM 综合完成: {n} 个分镜")

    # 组装 breakdown 数据 (兼容 report-generator)
    breakdown = {
        "duration": meta["duration"],
        "segment_count": n,
        "resolution": meta["resolution"],
        "meta": meta,
        "segments": segments,
        "bgm_analysis": bgm_data,
        "scene_analysis": scene_analysis,
    }

    reporter.progress("understand", 0.95, "生成报告...")
    return breakdown, hook_analysis, global_style
