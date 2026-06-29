"""
CLI: JIUMIN video breakdown analysis — callable by AI agents / automation.

Schema reference: tool_schema.json (OpenAI function-calling / MCP format)

Usage:
    python cli.py "D:\\videos\\my_video.mp4"
    python cli.py "D:\\videos\\my_video.mp4" --quality quality --first-n 30
    python cli.py "D:\\videos\\my_video.mp4" --format json --output "D:\\out.json"
    python cli.py "D:\\videos\\my_video.mp4" --quality economy --first-n 15 --format docx

Output (default --format md):
    输出与 web 端 「下载报告」 按钮完全一致 — 四合一 Markdown:
      1. 结构分析 (钩子评分 / 分镜概览 / BGM / 场景)
      2. 文案提取 (音频转录 / 逐镜头旁白 / OCR)
      3. 可复刻提示词 (Master Prompt / 分镜提示词 / 一句话标签)
      4. 质量评估 (综合得分 / 维度评价 / 全局风格)
    默认文件名: {video_name}_report.md  (与 web 下载一致)

Stdout log format:
    --log-format text   (默认)  每行: [YYYY-MM-DD HH:MM:SS] [LEVEL] key=value
    --log-format json           每行 NDJSON: {"ts":..., "level":..., "key":..., ...}
    --log-format none           仅 error 输出
    --quiet                     抑制 info 级输出

所有报告文件 (md/json/txt/docx) 都附带 analyzed_at 时间戳.

Exit codes:
    0: success, report saved
    1: error, details to stderr
"""
from __future__ import annotations
import argparse
import json, os, sys, traceback
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR / "src"))
os.chdir(BASE_DIR)


# ════════════════════════════════════════════════════════════════════════
# LogPrinter: 规范化 stdout, 每行带时间戳, 支持 text/json/none 三种格式
# ════════════════════════════════════════════════════════════════════════

class LogPrinter:
    """
    统一 CLI 输出规范.
    - text:  [YYYY-MM-DD HH:MM:SS] [LEVEL ] key=value  或  message
    - json:  NDJSON — 一行一个 JSON 对象
    - none:  静默 (只输出 ERROR 到 stderr)
    """

    LEVELS = ("DEBUG", "INFO", "WARN", "ERROR")

    def __init__(self, fmt: str = "text", quiet: bool = False):
        self.fmt = fmt
        self.quiet = quiet
        # 起始时间, 用于报告中的 analyzed_at
        self.started_at = datetime.now()
        self.started_iso = self.started_at.isoformat(timespec="seconds")

    # ── 时间戳 ──

    @staticmethod
    def _ts() -> str:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _ts_ms() -> str:
        return datetime.now().isoformat(timespec="milliseconds")

    # ── 内部输出 ──

    def _emit_text(self, level: str, msg: str = "", **kv):
        if self.quiet and level not in ("ERROR", "WARN"):
            return
        ts = self._ts()
        # 缩进: msg 自带前缀空格保留
        line = f"[{ts}] [{level:<5}] {msg}"
        if kv:
            extras = " ".join(f"{k}={json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v}"
                              for k, v in kv.items())
            line = f"{line}  {extras}" if msg else f"[{ts}] [{level:<5}] {extras}"
        print(line, flush=True)

    def _emit_json(self, level: str, msg: str = "", **kv):
        if self.quiet and level not in ("ERROR", "WARN"):
            return
        rec = {
            "ts": self._ts_ms(),
            "level": level,
            "msg": msg,
        }
        rec.update(kv)
        print(json.dumps(rec, ensure_ascii=False), flush=True)

    def _emit(self, level: str, msg: str = "", **kv):
        if self.fmt == "json":
            self._emit_json(level, msg, **kv)
        elif self.fmt == "none":
            return
        else:
            self._emit_text(level, msg, **kv)

    # ── 公共 API ──

    def info(self, msg: str = "", **kv):
        self._emit("INFO", msg, **kv)

    def warn(self, msg: str = "", **kv):
        self._emit("WARN", msg, **kv)

    def error(self, msg: str = "", **kv):
        # error 永远走 stderr, 不受 quiet 影响
        if self.fmt == "json":
            rec = {"ts": self._ts_ms(), "level": "ERROR", "msg": msg}
            rec.update(kv)
            print(json.dumps(rec, ensure_ascii=False), file=sys.stderr, flush=True)
        elif self.fmt == "none":
            return
        else:
            ts = self._ts()
            if kv:
                extras = " ".join(f"{k}={json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v}"
                                  for k, v in kv.items())
                line = f"[{ts}] [ERROR] {msg}  {extras}" if msg else f"[{ts}] [ERROR] {extras}"
            else:
                line = f"[{ts}] [ERROR] {msg}"
            print(line, file=sys.stderr, flush=True)

    def debug(self, msg: str = "", **kv):
        self._emit("DEBUG", msg, **kv)

    def kv(self, **kwargs):
        """输出一行 key=value 列表 (用于配置回显)"""
        self.info(**kwargs)

    def header(self, title: str):
        """分隔块标题"""
        if self.fmt == "json":
            self.info(event="header", title=title)
        elif self.fmt != "none":
            bar = "=" * 56
            print(f"[{self._ts()}] [INFO ] {bar}", flush=True)
            print(f"[{self._ts()}] [INFO ] {title}", flush=True)
            print(f"[{self._ts()}] [INFO ] {bar}", flush=True)

    def divider(self):
        if self.fmt == "json":
            return
        if self.fmt != "none":
            print(f"[{self._ts()}] [INFO ] {'─' * 56}", flush=True)


# ════════════════════════════════════════════════════════════════════════

def _inject_api_keys():
    try:
        from src.utils.settings import load_settings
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
    except Exception:
        pass


class CliReporter:
    """Pipeline 进度回调 — 把阶段进度转发到 LogPrinter"""

    def __init__(self, printer: LogPrinter):
        self.printer = printer
        self.current_stage = "idle"
        self.current_progress = 0.0
        self.finished = False
        self.error = None
        self.cancelled = False

    def progress(self, stage, progress, message="", detail=None):
        self.current_stage = stage
        self.current_progress = max(self.current_progress, progress)
        self.printer.info(
            event="progress",
            stage=stage,
            progress=round(progress, 3),
            message=message,
        )

    def log(self, message, stage=None):
        self.printer.info(message=message, stage=stage or self.current_stage)

    def finish(self, success=True, error=""):
        self.finished = True
        if not success:
            self.error = error
            self.printer.error(message=error)

    def add_cancel_handler(self, cb): pass
    def add_callback(self, cb): pass
    def is_cancelled(self): return self.cancelled
    def cancel(self): self.cancelled = True


VALID_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".flv", ".wmv"}
QUALITY_CHOICES = ("economy", "standard", "quality")
FORMAT_CHOICES = ("md", "json", "txt", "docx")
LOG_FORMAT_CHOICES = ("text", "json", "none")
FORMAT_EXTS = {"md": ".md", "json": ".json", "txt": ".txt", "docx": ".docx"}
FORMAT_DESC = {
    "md":   "四合一 Markdown (与 web 下载一致, 含 4 个模块)",
    "json": "原始结构化 JSON (含完整 result 字典)",
    "txt":  "四合一纯文本 (保留结构, 去掉格式)",
    "docx": "四合一 Word 文档 (.docx)",
}


def main():
    p = argparse.ArgumentParser(
        description="JIUMIN video breakdown analysis — AI agent callable",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Schema: tool_schema.json   |   python cli.py --help-schema",
    )
    # ── required ──
    p.add_argument("video", metavar="VIDEO_PATH",
                   help="video file path (absolute or relative)")
    # ── quality ──
    p.add_argument("--quality", default="standard", choices=QUALITY_CHOICES,
                   help="analysis depth / model tier (default: standard)")
    # ── scope ──
    p.add_argument("--first-n", type=float, default=0, metavar="SECONDS",
                   help="analyze only first N seconds (0=full, default: 0)")
    # ── output ──
    p.add_argument("--output", default="", metavar="PATH",
                   help="output file path (default: {video_name}_report.{ext} alongside video)")
    p.add_argument("--format", default="md", choices=FORMAT_CHOICES,
                   help="output format (default: md — 四合一报告)")
    # ── stdout / logging ──
    p.add_argument("--log-format", default="text", choices=LOG_FORMAT_CHOICES,
                   help="stdout format: text (default, key=value with timestamp) | json (NDJSON) | none (silent)")
    p.add_argument("--quiet", "-q", action="store_true",
                   help="suppress INFO-level output (errors still printed)")
    # ── misc ──
    p.add_argument("--no-cache", action="store_true",
                   help="skip cache, force full re-analysis")
    p.add_argument("--settings", default="", metavar="PATH",
                   help="settings.json path (default: data/settings.json)")
    p.add_argument("--help-schema", action="store_true",
                   help="print tool_schema.json content and exit")
    p.add_argument("--list-formats", action="store_true",
                   help="list available output formats and exit")

    # ── early-exit flags (no video needed) ──
    if "--help-schema" in sys.argv:
        schema_path = BASE_DIR / "tool_schema.json"
        if schema_path.exists():
            print(schema_path.read_text(encoding="utf-8"))
        else:
            print("tool_schema.json not found")
        sys.exit(0)

    if "--list-formats" in sys.argv:
        print("Available --format values:")
        for k, v in FORMAT_DESC.items():
            print(f"  {k:6s}  {v}")
        sys.exit(0)

    args = p.parse_args()

    log = LogPrinter(fmt=args.log_format, quiet=args.quiet)

    log.info(event="start",
             cli_version="1.0.0",
             started_at=log.started_iso)

    # ── validate video ──
    video_path = Path(args.video).resolve()
    if not video_path.exists():
        log.error(event="validate", stage="video", message=f"not found: {video_path}")
        sys.exit(1)
    if video_path.suffix.lower() not in VALID_EXTENSIONS:
        log.error(event="validate", stage="video", message=f"unsupported format: {video_path.suffix}")
        sys.exit(1)

    if args.settings:
        os.environ["SETTINGS_PATH"] = str(Path(args.settings).resolve())

    _inject_api_keys()

    if not os.environ.get("DASHSCOPE_API_KEY"):
        log.error(
            event="validate",
            stage="api_key",
            message="DASHSCOPE_API_KEY not configured",
            hint="set in data/settings.json (dashscope_api_key) or env var DASHSCOPE_API_KEY",
        )
        sys.exit(1)

    # ── determine output path ──
    fmt = args.format
    ext = FORMAT_EXTS[fmt]
    if args.output:
        output_path = Path(args.output).resolve()
    else:
        # 与 web 端下载一致: {video_name}_report.{ext}
        output_path = video_path.with_name(f"{video_path.stem}_report{ext}")

    # 回显配置 (规范化 key=value)
    log.info(event="config",
             video=video_path.name,
             size_mb=round(video_path.stat().st_size / 1024 / 1024, 1),
             quality=args.quality,
             first_n=args.first_n,
             format=fmt,
             format_desc=FORMAT_DESC[fmt],
             output=str(output_path))
    log.divider()

    try:
        from src.pipeline.orchestrator import analyze_video
        from src.utils.report_combiner import render_report
    except ImportError as e:
        log.error(event="import", message=f"failed: {e}", hint="run install-win.bat (Windows) or install-shell.sh (Mac/Linux) first")
        sys.exit(1)

    reporter = CliReporter(log)

    try:
        result = analyze_video(
            video_path=video_path,
            reporter=reporter,
            use_cache=not args.no_cache,
            first_n_seconds=args.first_n,
            quality=args.quality,
        )
    except Exception as e:
        log.error(event="analyze", message=f"{type(e).__name__}: {e}")
        traceback.print_exc(file=sys.stderr)
        sys.exit(1)

    # ── 注入 analyzed_at 时间戳 (所有格式统一携带) ──
    finished_at = datetime.now()
    result["analyzed_at"] = finished_at.isoformat(timespec="seconds")
    result["analyze_duration_sec"] = round((finished_at - log.started_at).total_seconds(), 2)
    result["cli_version"] = "1.0.0"

    output_path.parent.mkdir(parents=True, exist_ok=True)

    # ── render output via shared combiner (与 web 端完全一致) ──
    content = render_report(result, fmt)
    if isinstance(content, str):
        output_path.write_text(content, encoding="utf-8")
    else:
        # bytes (docx)
        output_path.write_bytes(content)

    # ── always save master prompt alongside (便于 Agent 后续做再生成) ──
    prompts = result.get("prompts", {})
    if prompts.get("master_prompt"):
        mp_path = output_path.with_name(output_path.stem + ".prompt.md")
        mp_path.write_text(prompts["master_prompt"], encoding="utf-8")
        log.info(event="sidecar", path=str(mp_path))

    # ── 规范化完成摘要 (所有报告字段统一列出) ──
    meta = result["meta"]
    est = result.get("estimate", {})
    log.header("analysis complete")
    log.info(event="complete",
             report=str(output_path),
             video=video_path.name,
             duration_sec=round(meta["duration"], 1),
             cost_yuan=est.get("estimated_cost_yuan"),
             frames=est.get("estimated_frames"),
             shots=est.get("estimated_shots"),
             quality=args.quality,
             format=fmt,
             analyzed_at=result["analyzed_at"],
             analyze_duration_sec=result["analyze_duration_sec"])


if __name__ == "__main__":
    main()