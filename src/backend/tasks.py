"""
后台任务管理: 线程 + 内存字典
单用户场景, 不需要 Celery/Redis
"""
from __future__ import annotations
import os
import threading
import time
from pathlib import Path
from typing import Dict, Any, Optional
from collections import OrderedDict

from ..utils.logger import get_logger
from ..pipeline.progress import ProgressReporter
from ..pipeline.orchestrator import analyze_video

log = get_logger("tasks")


def _inject_api_keys():
    """从 settings.json 读取 API Key, 注入 os.environ (cloud.py 从环境读)"""
    try:
        from ..utils.settings import load_settings
        s = load_settings()
        for env_key, settings_key in [
            ("DASHSCOPE_API_KEY", "dashscope_api_key"),
            ("DASHSCOPE_BASE_URL", "dashscope_base_url"),
            ("OPENAI_API_KEY", "openai_api_key"),
            ("OPENAI_BASE_URL", "openai_base_url"),
        ]:
            val = s.get(settings_key)
            if val and not os.environ.get(env_key):
                os.environ[env_key] = val
        log.debug("API keys injected from settings.json")
    except Exception as e:
        log.warning("inject api keys failed: %s", e)

_MAX_TASKS = 10
_tasks: OrderedDict[str, Dict[str, Any]] = OrderedDict()
_lock = threading.Lock()


def create_task(video_path: Path, quality: str = "standard", first_n_seconds: float = 0) -> Dict[str, Any]:
    task_id = f"t_{int(time.time())}_{id(video_path) % 1000}"
    reporter = ProgressReporter()
    task = {
        "id": task_id,
        "type": "analyze",
        "video_path": str(video_path),
        "video_name": video_path.name,
        "quality": quality,
        "first_n_seconds": first_n_seconds,
        "status": "running",
        "reporter": reporter,
        "result": None,
        "error": None,
        "thread": None,
    }
    with _lock:
        _tasks[task_id] = task
        if len(_tasks) > _MAX_TASKS:
            _tasks.popitem(last=False)

    # 立即写入历史占位 (服务器被强杀也能保留记录)
    _save_running_snapshot(task_id, task, "已创建任务, 等待开始", 0.0)

    # 注册 progress callback: 每个 stage 都同步落盘
    reporter.add_callback(lambda ev: _on_progress(task_id, task, ev))

    t = threading.Thread(
        target=_run_task, args=(task_id,), daemon=True,
    )
    task["thread"] = t
    t.start()
    return task


def _save_running_snapshot(task_id: str, task: dict, message: str, progress: float):
    """写入运行中快照 (从 api.py 导入的辅助函数)"""
    try:
        from .api import _upsert_history_snapshot
        _upsert_history_snapshot(
            task_id=task_id,
            video_name=task.get("video_name", ""),
            video_path=task.get("video_path", ""),
            duration=0,
            resolution="",
            segment_count=0,
            status="running",
            current_stage=task["reporter"].current_stage,
            progress=progress,
            message=message,
        )
    except Exception as e:
        log.debug("history snapshot skip: %s", e)


def _on_progress(task_id: str, task: dict, ev):
    """progress 事件回调 - 每个 stage 都同步落盘"""
    try:
        from .api import _upsert_history_snapshot
        # 跳过 cancelled/error/done 这类终止事件 (后面单独处理)
        if ev.stage in ("cancelled", "error", "done"):
            return
        _upsert_history_snapshot(
            task_id=task_id,
            video_name=task.get("video_name", ""),
            video_path=task.get("video_path", ""),
            status="running",
            current_stage=ev.stage,
            progress=ev.progress,
            message=ev.message,
        )
    except Exception as e:
        log.debug("history progress save skip: %s", e)


def _run_task(task_id: str):
    task = get_task(task_id)
    if not task:
        return
    try:
        # 把用户在设置页填的 API Key 注入环境变量 (cloud.py 从环境读取)
        _inject_api_keys()

        result = analyze_video(
            Path(task["video_path"]),
            reporter=task["reporter"],
            use_cache=True,
            first_n_seconds=task.get("first_n_seconds", 0),
            quality=task.get("quality", "standard"),
        )
        task["result"] = result
        task["status"] = "done"
        # 写入最终完成记录
        try:
            from .api import _upsert_history_snapshot
            breakdown = result.get("breakdown", {})
            meta = result.get("meta", {})
            _upsert_history_snapshot(
                task_id=task_id,
                video_name=task.get("video_name", ""),
                video_path=task.get("video_path", ""),
                duration=meta.get("duration", 0),
                resolution=meta.get("resolution", ""),
                segment_count=breakdown.get("segment_count", 0),
                status="done",
                current_stage="done",
                progress=1.0,
                message="完成",
                result_data=result,
                report_md=result.get("report_md", ""),
            )
        except Exception as e:
            log.warning("final history save failed: %s", e)
    except Exception as e:
        task["status"] = "error"
        task["error"] = str(e)
        log.error("任务 %s 失败: %s", task_id, e)
        # 写入失败记录
        try:
            from .api import _upsert_history_snapshot
            _upsert_history_snapshot(
                task_id=task_id,
                video_name=task.get("video_name", ""),
                video_path=task.get("video_path", ""),
                status="error",
                current_stage="error",
                progress=0.0,
                message=str(e)[:200],
                error=str(e)[:200],
            )
        except Exception:
            pass


def create_synthesize_task(params: Dict[str, Any]) -> Dict[str, Any]:
    """创建视频合成任务"""
    import time as _time
    task_id = f"s_{int(_time.time())}_{id(params) % 1000}"
    reporter = ProgressReporter()
    task = {
        "id": task_id,
        "type": "synthesize",
        "params": params,
        "status": "running",
        "reporter": reporter,
        "result": None,
        "error": None,
        "thread": None,
    }
    with _lock:
        _tasks[task_id] = task
        if len(_tasks) > _MAX_TASKS:
            _tasks.popitem(last=False)

    t = threading.Thread(
        target=_run_synth_task, args=(task_id,), daemon=True,
    )
    task["thread"] = t
    t.start()
    return task


def _run_synth_task(task_id: str):
    """运行合成任务"""
    task = get_task(task_id)
    if not task:
        return
    try:
        from ..synthesize.engine import SynthesisEngine
        params = task["params"]
        reporter = task["reporter"]

        def _progress_cb(pct: float, msg: str):
            reporter.progress("synthesize", pct, msg)

        # 参数适配：支持 video_path 单视频输入
        video_path = params.get("video_path")
        video_clips = params.get("video_clips")
        if not video_clips and video_path:
            from ..pipeline.preprocess import probe_metadata
            try:
                info = probe_metadata(Path(video_path))
                video_clips = [{
                    "file_path": video_path,
                    "start": 0.0,
                    "duration": info.get("duration", 0),
                }]
                params["video_clips"] = video_clips
                params["target_width"] = info.get("width", 1080)
                params["target_height"] = info.get("height", 1920)
            except Exception as e:
                log.warning("获取视频信息失败: %s", e)
                params["video_clips"] = [{"file_path": video_path, "start": 0.0, "duration": 0}]

        engine = SynthesisEngine()
        engine.set_progress_callback(_progress_cb)

        result = engine.synthesize(params)
        if result.get("success"):
            task["result"] = result
            task["status"] = "done"
            reporter.progress("done", 1.0, "合成完成")
        else:
            task["status"] = "error"
            task["error"] = result.get("error", "合成失败")
            reporter.progress("error", 0, result.get("error", "合成失败"))
    except Exception as e:
        task["status"] = "error"
        task["error"] = str(e)
        log.error("合成任务 %s 失败: %s", task_id, e)


def get_task(task_id: str) -> Optional[Dict[str, Any]]:
    with _lock:
        return _tasks.get(task_id)


def cancel_task(task_id: str) -> bool:
    """取消任务, 返回是否成功取消"""
    task = get_task(task_id)
    if not task:
        return False
    if task["status"] in ("done", "error", "cancelled"):
        return False
    task["status"] = "cancelled"
    reporter = task.get("reporter")
    if reporter:
        reporter.cancel()
    log.info("任务 %s 已取消", task_id)
    return True


def get_task_manager():
    """给依赖注入用"""
    return _tasks
