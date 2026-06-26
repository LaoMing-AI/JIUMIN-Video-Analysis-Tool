"""
主流水线: 串联所有分析步骤
  1. 预处理 (ffmpeg 元数据 + 抽音轨)
  2. 镜头切分 + 抽帧
  3~6. ASR / BGM / 视觉描述 / OCR — 四路并行
  7. LLM 综合编排
  8. 生成报告 + 提示词
"""
from __future__ import annotations
import concurrent.futures
import hashlib
import json
import traceback
from pathlib import Path
from typing import Dict, Any, Optional

from ..utils.logger import get_logger
from ..config import DATA_DIR, OUTPUT_DIR
from .progress import ProgressReporter
from .preprocess import run_preprocess, estimate_cost
from .scene_detect import run_scene_detect
from .asr import transcribe, align_asr_to_shots
from .music_analysis import analyze_music
from .visual import describe_frames, ocr_key_frames
from .understand import run_understand
from ..utils.report_generator import generate_video_report
from ..utils.prompt_craft import generate_all_prompts

log = get_logger("pipeline")


def video_hash(video_path: Path) -> str:
    """用文件大小+首1MB+末1MB算 sha256, 快速判重"""
    size = video_path.stat().st_size
    h = hashlib.sha256()
    h.update(str(size).encode())
    with open(video_path, "rb") as f:
        h.update(f.read(1024 * 1024))
        if size > 2 * 1024 * 1024:
            f.seek(-1024 * 1024, 2)
            h.update(f.read(1024 * 1024))
    return h.hexdigest()[:16]


def _trim_audio(audio_path: Path, seconds: float, work_dir: Path, reporter) -> Path:
    """把音轨裁到前 N 秒 (配合 first_n_seconds 使用, 让 ASR/BGM 只处理前 N 秒)

    返回裁剪后的新路径。原文件不动。
    """
    if not audio_path or not audio_path.exists():
        return audio_path
    import subprocess
    out = work_dir / "audio" / f"audio_first_{seconds:.0f}s.wav"
    if out.exists() and out.stat().st_size > 0:
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-i", str(audio_path),
        "-t", str(seconds),
        "-ac", "1", "-ar", "16000", "-f", "wav", str(out),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        reporter.log(f"音轨裁剪失败, 沿用原音轨: {r.stderr[:100]}")
        return audio_path
    reporter.log(f"音轨已裁到前 {seconds:.0f}s (供 ASR/BGM 用)")
    return out


def get_work_dir(video_hash: str) -> Path:
    d = DATA_DIR / "cache" / video_hash
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_cache(work_dir: Path) -> Optional[Dict[str, Any]]:
    """尝试读取缓存结果"""
    p = work_dir / "result.json"
    if p.exists():
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return None
    return None


def save_cache(work_dir: Path, result: Dict[str, Any]):
    p = work_dir / "result.json"
    with open(p, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)


def analyze_video(
    video_path: Path,
    reporter: Optional[ProgressReporter] = None,
    use_cache: bool = True,
    first_n_seconds: float = 0,
    quality: str = "standard",  # economy / standard / quality
) -> Dict[str, Any]:
    """
    完整分析流程入口。
    返回: { meta, breakdown, hook_analysis, global_style, prompts, report_md, master_prompt, ... }
    """
    video_path = Path(video_path).resolve()
    if not video_path.exists():
        raise FileNotFoundError(f"视频不存在: {video_path}")

    if reporter is None:
        reporter = ProgressReporter()

    # ---- 缓存检查 ----
    vhash = video_hash(video_path)
    work_dir = get_work_dir(vhash)
    if first_n_seconds > 0:
        work_dir = work_dir / f"first_{first_n_seconds:.0f}s"
        work_dir.mkdir(parents=True, exist_ok=True)
    if quality != "standard":
        work_dir = work_dir / quality
        work_dir.mkdir(parents=True, exist_ok=True)

    if use_cache:
        cached = load_cache(work_dir)
        if cached:
            reporter.log("命中缓存, 直接返回")
            reporter.finish(True)
            return cached

    try:
        # Step 1: 预处理
        meta, audio_path = run_preprocess(video_path, work_dir, reporter)

        # 预估费用
        est = estimate_cost(meta, model=quality)
        reporter.log(
            f"预估: {est['estimated_frames']} 帧 · ≈ {est['estimated_cost_yuan']} 元"
        )

        if reporter.is_cancelled():
            raise RuntimeError("任务已取消")

        # Step 2: 镜头切分 + 抽帧
        shots = run_scene_detect(video_path, work_dir, reporter, first_n_seconds)
        est_shots = len(shots)

        if reporter.is_cancelled():
            raise RuntimeError("任务已取消")

        # ── Steps 3~6: 四路并行 ──
        reporter.log("启动并行分析: ASR + BGM + 视觉描述 + OCR")
        asr_future = None
        bgm_future = None
        visual_future = None
        ocr_future = None
        # 如果设置了首段秒数, 把音轨也裁到前 N 秒 (这样 ASR/BGM 只处理前 N 秒)
        if first_n_seconds > 0:
            audio_path = _trim_audio(audio_path, first_n_seconds, work_dir, reporter)

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            if audio_path and audio_path.exists():
                asr_future = pool.submit(transcribe, audio_path, reporter, "zh")
                bgm_future = pool.submit(analyze_music, audio_path, reporter)
            visual_future = pool.submit(describe_frames, shots, reporter)
            ocr_future = pool.submit(ocr_key_frames, shots, reporter)

            # 等待全部完成
            for f in [asr_future, bgm_future, visual_future, ocr_future]:
                if f and not reporter.is_cancelled():
                    try:
                        f.result(timeout=300)
                    except Exception as e:
                        reporter.log(f"并行任务异常: {e}")

        if reporter.is_cancelled():
            raise RuntimeError("任务已取消")

        # 获取并行结果
        asr_data = asr_future.result() if asr_future else {"text": "", "segments": [], "language": "zh", "mode": "none"}
        bgm_data = bgm_future.result() if bgm_future else {"bpm": 0, "key": "", "mood": ""}
        shots = visual_future.result() if visual_future else shots
        shots = ocr_future.result() if ocr_future else shots

        # ASR 对齐到镜头
        shots = align_asr_to_shots(asr_data.get("segments", []), shots)

        reporter.log("并行分析全部完成")

        # Step 7: LLM 综合编排
        breakdown, hook_analysis, global_style = run_understand(
            shots, meta, asr_data, bgm_data, reporter
        )

        # Step 8: 生成报告
        report_md = generate_video_report(breakdown, hook_analysis)

        # Step 9: 生成论文级提示词
        prompts = generate_all_prompts(breakdown, hook_analysis, asr_data, global_style)

        # 组装结果
        result = {
            "video_hash": vhash,
            "video_name": video_path.name,
            "meta": meta,
            "breakdown": breakdown,
            "hook_analysis": hook_analysis,
            "global_style": global_style,
            "asr": asr_data,
            "bgm": bgm_data,
            "prompts": prompts,
            "report_md": report_md,
            "estimate": est,
        }

        # 保存缓存
        save_cache(work_dir, result)

        # 保存输出文件
        out_dir = OUTPUT_DIR / vhash
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "report.md").write_text(report_md, encoding="utf-8")
        (out_dir / "master_prompt.txt").write_text(prompts["master_prompt"], encoding="utf-8")
        (out_dir / "result.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        # 分镜提示词
        per_shot_lines = []
        for p in prompts["per_shot"]:
            per_shot_lines.append(f"=== 镜头{p['index']} ({p['duration']}) ===")
            per_shot_lines.append(p["full"])
            per_shot_lines.append("")
        (out_dir / "per_shot_prompts.txt").write_text(
            "\n".join(per_shot_lines), encoding="utf-8"
        )

        reporter.finish(True)
        log.info("分析完成, 输出目录: %s", out_dir)
        return result

    except Exception as e:
        err = f"{type(e).__name__}: {e}"
        log.error("分析失败: %s\n%s", err, traceback.format_exc())
        reporter.finish(False, err)
        raise
