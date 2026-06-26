"""
镜头切分 + 关键帧抽取
用 PySceneDetect (ContentDetector) 做镜头边界检测,
然后在每个镜头的起始和中点各抽一帧。
"""
from __future__ import annotations
from pathlib import Path
from typing import List, Dict, Any, Tuple

from ..utils.logger import get_logger
from .progress import ProgressReporter
from .preprocess import extract_frame_at

log = get_logger("scene")


def detect_scenes(video_path: Path, threshold: float = 27.0) -> List[Tuple[float, float]]:
    """
    用 PySceneDetect 检测镜头边界, 返回 [(start, end), ...] 时间列表。
    threshold 越大切得越粗;27 是经验值。
    """
    from scenedetect import open_video, SceneManager, ContentDetector
    video = open_video(str(video_path))
    sm = SceneManager()
    sm.add_detector(ContentDetector(threshold=threshold))
    sm.detect_scenes(video=video)
    scenes = sm.get_scene_list()
    result = []
    for start, end in scenes:
        result.append((start.get_seconds(), end.get_seconds()))
    if not result:
        # 如果没检测到镜头(单镜头视频), 整段算一个
        duration = video.duration.get_seconds()
        result.append((0.0, duration))
    return result


def extract_scene_frames(
    video_path: Path,
    scenes: List[Tuple[float, float]],
    out_dir: Path,
) -> List[Dict[str, Any]]:
    """
    每个镜头抽 2 帧 (起始 + 中点), 返回帧信息列表。
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    frames = []
    for i, (start, end) in enumerate(scenes, 1):
        dur = end - start
        mid = start + dur / 2
        start_frame = out_dir / f"shot_{i:03d}_start.jpg"
        mid_frame = out_dir / f"shot_{i:03d}_mid.jpg"
        # 极短镜头 (<0.5s) 只抽 1 帧
        extract_frame_at(video_path, start, start_frame)
        if dur >= 0.5:
            extract_frame_at(video_path, mid, mid_frame)
            frames.append({
                "shot_index": i,
                "start_time": start,
                "end_time": end,
                "start_frame": str(start_frame),
                "mid_frame": str(mid_frame),
                "duration": round(dur, 2),
            })
        else:
            frames.append({
                "shot_index": i,
                "start_time": start,
                "end_time": end,
                "start_frame": str(start_frame),
                "mid_frame": str(start_frame),
                "duration": round(dur, 2),
            })
    return frames


def run_scene_detect(
    video_path: Path,
    work_dir: Path,
    reporter: ProgressReporter,
    first_n_seconds: float = 0,
) -> List[Dict[str, Any]]:
    """
    完整镜头切分流: 检测镜头边界 + 抽帧
    first_n_seconds > 0: 只分析前 N 秒
    """
    reporter.progress("scene", 0.55, "检测镜头边界...")
    scenes = detect_scenes(video_path)

    if first_n_seconds > 0:
        scenes = [(s, min(e, first_n_seconds)) for s, e in scenes if s < first_n_seconds]
        reporter.log(f"只分析前 {first_n_seconds} 秒, 保留 {len(scenes)} 个镜头")

    reporter.log(f"检测到 {len(scenes)} 个镜头")
    reporter.progress("scene", 0.6, "抽取关键帧...")

    frames_dir = work_dir / "frames"
    shot_frames = extract_scene_frames(video_path, scenes, frames_dir)

    reporter.progress("scene", 0.65, f"抽帧完成, 共 {len(shot_frames)} 镜头")
    return shot_frames
