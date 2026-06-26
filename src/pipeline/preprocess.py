"""
预处理: ffmpeg 元数据探测 + 抽帧 + 抽音轨
"""
from __future__ import annotations
import subprocess
import json
from pathlib import Path
from typing import List, Dict, Any, Tuple

from ..utils.logger import get_logger
from .progress import ProgressReporter

log = get_logger("preprocess")


def _ffprobe(video_path: Path) -> dict:
    cmd = [
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(video_path),
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if out.returncode != 0:
        raise RuntimeError(f"ffprobe 失败: {out.stderr}")
    return json.loads(out.stdout)


def probe_metadata(video_path: Path) -> Dict[str, Any]:
    """探测视频元数据: 时长/分辨率/帧率/音轨"""
    info = _ffprobe(video_path)
    duration = float(info.get("format", {}).get("duration", 0))
    width = height = 0
    fps = 0.0
    has_audio = False
    audio_codec = ""
    vcodec = ""
    for s in info.get("streams", []):
        ct = s.get("codec_type", "")
        if ct == "video" and not width:
            width = int(s.get("width", 0))
            height = int(s.get("height", 0))
            vcodec = s.get("codec_name", "")
            r = s.get("r_frame_rate", "0/1")
            try:
                num, den = r.split("/")
                fps = float(num) / float(den) if float(den) else 0.0
            except Exception:
                fps = 0.0
        elif ct == "audio":
            has_audio = True
            audio_codec = s.get("codec_name", "")
    if width and height:
        if width > height:
            ratio = f"{width}x{height} (横屏 16:9)"
        else:
            ratio = f"{width}x{height} (竖屏 9:16)"
    else:
        ratio = "未知"
    return {
        "duration": duration,
        "width": width,
        "height": height,
        "fps": round(fps, 2),
        "resolution": ratio,
        "has_audio": has_audio,
        "video_codec": vcodec,
        "audio_codec": audio_codec,
        "size_mb": round(video_path.stat().st_size / 1024 / 1024, 2),
        "filename": video_path.name,
    }


def extract_audio(video_path: Path, out_path: Path, sr: int = 16000) -> Path:
    """抽音轨 (16kHz 单声道 wav, 给 ASR)"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-i", str(video_path),
        "-vn", "-ac", "1", "-ar", str(sr), "-f", "wav", str(out_path),
    ]
    subprocess.run(cmd, capture_output=True, check=True)
    return out_path


def extract_keyframes_fps(
    video_path: Path,
    out_dir: Path,
    fps: float = 1.0,
    max_frames: int = 80,
) -> List[Path]:
    """按固定帧率抽帧 (备选方案, 通常用镜头切分抽帧)"""
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-i", str(video_path),
        "-vf", f"fps={fps},scale=720:-2",
        "-vframes", str(max_frames),
        "-q:v", "3",
        str(out_dir / "frame_%04d.jpg"),
    ]
    subprocess.run(cmd, capture_output=True, check=True)
    return sorted(out_dir.glob("frame_*.jpg"))


def extract_frame_at(video_path: Path, timestamp: float, out_path: Path) -> Path:
    """在指定时间点抽单帧"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-ss", f"{timestamp:.3f}", "-i", str(video_path),
        "-frames:v", "1", "-q:v", "3", str(out_path),
    ]
    subprocess.run(cmd, capture_output=True, check=True)
    return out_path


# 阿里云百炼官方价 (CN华北2, 2026) - 元/千token
VL_PRICING = {
    # 视觉理解: 每帧 ~1.5K 输入 + 0.3K 输出 (低分辨率 720P)
    "economy":   {"name": "qwen-vl-flash",     "in": 0.0015, "out": 0.006,  "img_base": 0.003},
    "standard":  {"name": "qwen3-vl-plus",     "in": 0.003,  "out": 0.012,  "img_base": 0.005},
    "quality":   {"name": "qwen3-vl-max",      "in": 0.012,  "out": 0.024,  "img_base": 0.012},
}
LLM_PRICING = {
    # 文本LLM: 结构化分析 + 每个shot标签生成
    "economy":   {"name": "qwen-flash",        "in": 0.00015, "out": 0.0015},
    "standard":  {"name": "qwen-plus",         "in": 0.0008,  "out": 0.002},
    "quality":   {"name": "qwen3.7-max",       "in": 0.012,    "out": 0.036},
}
# Paraformer-v2 语音识别: 免费 (官方)
ASR_COST_PER_MIN = 0.0


def _estimate_frames_for_shots(n_shots: int, duration: float) -> int:
    """根据镜头数和视频时长估算总抽帧数

    算法: 每个镜头抽 2~4 帧, 根据平均镜头时长决定:
      - 平均 ≤ 3s/镜:  2 帧 (起 + 终)        — 短镜头一帧一画面
      - 平均 3~10s/镜: 3 帧 (起 + 中 + 终)    — 中等镜头需要中段信息
      - 平均 > 10s/镜: 4 帧 (起 + 1/3 + 2/3 + 终) — 长镜头需要多采样
    """
    if n_shots <= 0 or duration <= 0:
        return 0
    avg_dur = duration / n_shots
    if avg_dur <= 3:
        per = 2
    elif avg_dur <= 10:
        per = 3
    else:
        per = 4
    return n_shots * per


def estimate_cost(
    meta: Dict[str, Any],
    n_shots: int = 0,
    model: str = "standard",
    first_n_seconds: float = 0,
) -> Dict[str, Any]:
    """预估费用 (元) - 按官方百炼价格实时计算"""
    duration = meta.get("duration", 0)
    full_duration = duration
    if first_n_seconds and first_n_seconds > 0:
        duration = min(duration, first_n_seconds)

    if n_shots:
        # 已经从 scene_detect 算出真实镜头数, 直接使用
        shots = n_shots
        frames = _estimate_frames_for_shots(n_shots, duration)
    else:
        # ── 自适应算法: 根据视频时长决定镜头密度和每镜帧数 ──
        #   - 短视频/广告 (≤15s):  ~2s 一镜 (密集快剪)
        #   - 1 分钟内    (15-60s): ~3s 一镜 (抖音/TikTok 节奏)
        #   - 1-3 分钟    (60-180s):~4s 一镜
        #   - 长视频       (>180s): ~6s 一镜 (vlog 节奏)
        is_first_n = bool(first_n_seconds and first_n_seconds > 0 and first_n_seconds < full_duration)
        if duration <= 15:
            sec_per_shot = 2
        elif duration <= 60:
            sec_per_shot = 3
        elif duration <= 180:
            sec_per_shot = 4
        else:
            sec_per_shot = 6
        # first_n 模式下短视频往往更密集, 至少 3s/shot
        if is_first_n:
            sec_per_shot = min(sec_per_shot, 3)

        shots = max(1, round(duration / sec_per_shot))
        frames = _estimate_frames_for_shots(shots, duration)

    # 1. 视觉理解 (每帧图片理解)
    vl = VL_PRICING.get(model, VL_PRICING["standard"])
    vl_cost = frames * (vl["in"] * 1.5 + vl["out"] * 0.3 + vl["img_base"])

    # 2. 文本LLM结构化分析 (单次大调用)
    #    全量视频: ~8K 输入 + 4K 输出
    #    设置了 first_n_seconds 且小于视频总时长时, 按 shots 比例缩放 (镜头少 -> prompt 小)
    llm = LLM_PRICING.get(model, LLM_PRICING["standard"])
    if first_n_seconds and first_n_seconds > 0 and first_n_seconds < meta.get("duration", 0):
        # 假设全量视频 ~50 镜头, 按 shots/50 比例
        scale = max(0.05, shots / 50)
        structure_cost = (llm["in"] * 8 + llm["out"] * 4) * scale
    else:
        structure_cost = llm["in"] * 8 + llm["out"] * 4

    # 3. 每个 shot 标签生成 (小调用: ~0.5K 输入 + 0.2K 输出) - 天然按 shots 算
    tag_per_shot = llm["in"] * 0.5 + llm["out"] * 0.2
    tag_cost = shots * tag_per_shot

    # 4. ASR (Paraformer 免费)
    asr_cost = (duration / 60) * ASR_COST_PER_MIN

    total = vl_cost + structure_cost + tag_cost + asr_cost

    return {
        "estimated_shots": shots,
        "estimated_frames": frames,
        "estimated_cost_yuan": round(total, 2),
        "model": model,
        "first_n_seconds": first_n_seconds,
        "duration_used": round(duration, 1),
        "breakdown": {
            "vision": round(vl_cost, 3),
            "structure": round(structure_cost, 3),
            "tag": round(tag_cost, 3),
            "asr": round(asr_cost, 3),
        },
        "pricing": {
            "vl_model": vl["name"],
            "llm_model": llm["name"],
        },
    }


def run_preprocess(
    video_path: Path,
    work_dir: Path,
    reporter: ProgressReporter,
    duration_limit_s: float = 600,
) -> Tuple[Dict[str, Any], Path]:
    """
    完整预处理流程:
      1. 元数据探测
      2. 时长检查 (≤10分钟)
      3. 抽音轨
      4. 预估费用
    返回: (meta_dict, audio_path)
    """
    reporter.progress("preprocess", 0.05, "探测视频元数据...")
    meta = probe_metadata(video_path)

    if meta["duration"] > duration_limit_s:
        raise ValueError(
            f"视频时长 {meta['duration']:.0f}s 超过上限 {duration_limit_s}s "
            f"({duration_limit_s/60:.0f}分钟)。本工具只处理 10 分钟以内的视频。"
        )
    if meta["duration"] < 1:
        raise ValueError("视频时长太短 (<1 秒)")

    reporter.log(
        f"时长 {meta['duration']:.1f}s · {meta['resolution']} · "
        f"{meta['size_mb']}MB · 音轨 {'有' if meta['has_audio'] else '无'}"
    )

    reporter.progress("preprocess", 0.3, "抽取音轨...")
    audio_dir = work_dir / "audio"
    audio_path = audio_dir / "audio.wav"
    if meta["has_audio"]:
        extract_audio(video_path, audio_path)
    else:
        audio_path = Path()  # 空路径, 下游判断

    reporter.progress("preprocess", 0.5, "预处理完成")
    return meta, audio_path
