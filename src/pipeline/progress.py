"""
进度回调工具: pipeline 各阶段通过它回传进度, 由上层 (Web / CLI) 消费。
"""
from __future__ import annotations
import threading
import time
from dataclasses import dataclass, field, asdict
from typing import List, Callable, Dict, Any, Optional


@dataclass
class ProgressEvent:
    stage: str
    progress: float  # 0.0 - 1.0
    message: str = ""
    detail: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ProgressReporter:
    """集中管理进度。pipeline 调 reporter.progress(stage, pct, msg)。"""

    def __init__(self, callbacks=None):
        self.callbacks = callbacks or []
        self.history: List[ProgressEvent] = []
        self.current_stage = "idle"
        self.current_progress = 0.0
        self.finished = False
        self.error: Optional[str] = None
        self.cancelled = False
        self._cancel_handlers: List[Callable[[], None]] = []
        self._lock = threading.Lock()

    def add_cancel_handler(self, cb: Callable[[], None]):
        self._cancel_handlers.append(cb)

    def cancel(self):
        self.cancelled = True
        self.finished = True
        self.progress("cancelled", self.current_progress, "任务已取消")
        for cb in self._cancel_handlers:
            try:
                cb()
            except Exception:
                pass

    def is_cancelled(self) -> bool:
        return self.cancelled

    def add_callback(self, cb: Callable[[ProgressEvent], None]):
        self.callbacks.append(cb)

    def progress(self, stage: str, progress: float, message: str = "", detail: Optional[Dict[str, Any]] = None):
        with self._lock:
            ev = ProgressEvent(stage=stage, progress=progress, message=message, detail=detail or {})
            self.current_stage = stage
            self.current_progress = max(self.current_progress, progress)
            self.history.append(ev)
        for cb in self.callbacks:
            try:
                cb(ev)
            except Exception:
                pass

    def log(self, message: str, stage: Optional[str] = None):
        with self._lock:
            s = stage or self.current_stage
            ev = ProgressEvent(stage=s, progress=self.current_progress, message=message)
            self.history.append(ev)
        for cb in self.callbacks:
            try:
                cb(ev)
            except Exception:
                pass

    def finish(self, success: bool = True, error: str = ""):
        with self._lock:
            self.finished = True
            if not success:
                self.error = error
        if not success:
            self.progress("error", self.current_progress, error)
        else:
            self.progress("done", 1.0, "完成")
