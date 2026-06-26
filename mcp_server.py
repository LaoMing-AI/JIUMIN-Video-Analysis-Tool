"""
JIUMIN 视频拆解工具 — MCP Server
供 Claude Desktop / Cline / Cursor 等 MCP 兼容 Agent 调用.

启动:
    pip install "mcp[cli]>=1.0.0"   # 一次性
    python mcp_server.py            # stdio 模式 (Claude Desktop 用)

Claude Desktop 配置 (claude_desktop_config.json):
    {
      "mcpServers": {
        "jiumin": {
          "command": "python",
          "args": ["<项目绝对路径>/mcp_server.py"]
        }
      }
    }

本文件依赖 cli.py 已实现的能力, 通过子进程调用以避免重复实现 pipeline.
"""
from __future__ import annotations
import json
import os
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

# ── 依赖检查 ─────────────────────────────────────────────────────────
try:
    from mcp.server.fastmcp import FastMCP
except ImportError:
    sys.stderr.write(
        "[ERROR] 缺少 mcp SDK. 请先运行:\n"
        "        pip install \"mcp[cli]>=1.0.0\"\n"
        f"        (项目目录: {BASE_DIR})\n"
    )
    sys.exit(1)

mcp = FastMCP(
    "jiumin-video-breakdown",
    instructions=(
        "JIUMIN 视频拆解工具 — 给定一个本地视频文件, 生成包含 4 个模块的分析报告:\n"
        "  1. 结构分析 (钩子评分 + 分镜概览 + BGM + 场景)\n"
        "  2. 文案提取 (音频转录 + 逐镜头旁白 + OCR)\n"
        "  3. 可复刻提示词 (Master Prompt + 分镜提示词)\n"
        "  4. 质量评估 (综合得分 + 维度评价 + 全局风格)\n"
        "\n"
        "调用 analyze_video 之前, 应该向用户确认 4 个参数:\n"
        "  1. video_path    视频绝对路径\n"
        "  2. quality       economy / standard / quality (默认 standard)\n"
        "  3. first_n_seconds  多少秒, 0 = 全片\n"
        "  4. output_format  md / json / txt / docx (默认 md)\n"
    ),
)


# ── 工具 1: analyze_video ────────────────────────────────────────────

@mcp.tool()
def analyze_video(
    video_path: str,
    quality: str = "standard",
    first_n_seconds: float = 0,
    output_format: str = "md",
) -> str:
    """
    分析一个本地视频文件, 返回 4 模块报告 (与 web 端「下载报告」完全一致).

    Args:
        video_path:        视频绝对路径, 支持 mp4/mov/avi/mkv/webm/flv/wmv
        quality:           档位: economy (~0.5元/10分钟) / standard (~2元) / quality (~8元)
        first_n_seconds:   仅分析前 N 秒, 0 表示全片, 最大 3600
        output_format:     md / json / txt / docx

    Returns:
        完整报告文本 (markdown / json / txt / 或 docx 的 base64 + 元信息)
    """
    if not os.path.exists(video_path):
        return f"[ERROR] 视频不存在: {video_path}"

    quality = quality.lower().strip()
    if quality not in ("economy", "standard", "quality"):
        return f"[ERROR] quality 必须是 economy/standard/quality, 当前: {quality}"

    output_format = output_format.lower().strip()
    if output_format not in ("md", "json", "txt", "docx"):
        return f"[ERROR] output_format 必须是 md/json/txt/docx, 当前: {output_format}"

    # 调 cli.py 跑实际分析 (避免重复实现 pipeline)
    cmd = [
        sys.executable,
        str(BASE_DIR / "cli.py"),
        video_path,
        "--quality", quality,
        "--first-n", str(first_n_seconds),
        "--format", output_format,
        "--log-format", "json",
        "--quiet",
    ]

    try:
        proc = subprocess.run(
            cmd, cwd=BASE_DIR, capture_output=True,
            text=True, timeout=600, encoding="utf-8",
        )
    except subprocess.TimeoutExpired:
        return "[ERROR] 分析超时 (>600秒). 试试更短的视频或加 --first-n"
    except Exception as e:
        return f"[ERROR] 启动 cli.py 失败: {type(e).__name__}: {e}"

    if proc.returncode != 0:
        # 提取最后几行错误日志
        err_lines = [
            json.loads(l) for l in proc.stdout.strip().splitlines()
            if l.strip().startswith("{")
        ]
        last_err = next((e for e in reversed(err_lines) if e.get("level") == "ERROR"), None)
        if last_err:
            return f"[ERROR] 分析失败: {last_err.get('msg', '')}"
        return f"[ERROR] cli 退出码 {proc.returncode}. stderr:\n{proc.stderr[-500:]}"

    # 解析最后一条 INFO 日志拿到输出路径
    out_path = None
    cost_yuan = None
    frames = shots = None
    analyzed_at = None
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("event") == "complete":
            out_path = rec.get("report")
            cost_yuan = rec.get("cost_yuan")
            frames = rec.get("frames")
            shots = rec.get("shots")
            analyzed_at = rec.get("analyzed_at")

    if not out_path or not os.path.exists(out_path):
        return "[ERROR] 未找到输出文件"

    # 读取结果
    if output_format == "docx":
        import base64
        size = os.path.getsize(out_path)
        b64 = base64.b64encode(open(out_path, "rb").read()).decode("ascii")
        return json.dumps({
            "format": "docx",
            "path": out_path,
            "size_bytes": size,
            "base64_preview": b64[:120] + "...",
            "note": "docx 是二进制, 请用本地工具打开",
            "cost_yuan": cost_yuan,
            "frames": frames,
            "shots": shots,
            "analyzed_at": analyzed_at,
        }, ensure_ascii=False, indent=2)

    content = open(out_path, encoding="utf-8").read()
    meta_header = (
        f"<!-- JIUMIN 分析结果 · 分析时间: {analyzed_at} · "
        f"档位: {quality} · 成本: ~{cost_yuan}元 · 镜头: {shots} · 帧: {frames} -->\n"
    )
    return meta_header + content


# ── 工具 2: list_supported_formats ──────────────────────────────────

@mcp.tool()
def list_supported_formats() -> str:
    """列出所有支持的输出格式和档位的详细说明."""
    return json.dumps({
        "output_formats": {
            "md":   "四合一 Markdown (默认, 与 web 端下载一致)",
            "json": "原始结构化 JSON (含完整 result 字典)",
            "txt":  "四合一纯文本",
            "docx": "四合一 Word 文档 (二进制, 通过 base64 返回摘要)",
        },
        "quality_tiers": {
            "economy":  {"vl_model": "qwen-vl-flash",  "llm_model": "qwen-flash",   "cost_per_10min": "~0.5 元"},
            "standard": {"vl_model": "qwen3-vl-plus",  "llm_model": "qwen-plus",    "cost_per_10min": "~2 元"},
            "quality":  {"vl_model": "qwen3-vl-max",   "llm_model": "qwen3-7-max",  "cost_per_10min": "~8 元"},
        },
        "supported_video_extensions": [".mp4", ".mov", ".avi", ".mkv", ".webm", ".flv", ".wmv"],
    }, ensure_ascii=False, indent=2)


# ── 工具 3: get_tool_schema ─────────────────────────────────────────

@mcp.tool()
def get_tool_schema() -> str:
    """返回完整的 tool_schema.json 内容 (供 Agent 内部解析)."""
    schema_path = BASE_DIR / "tool_schema.json"
    if not schema_path.exists():
        return "[ERROR] tool_schema.json 不存在"
    return schema_path.read_text(encoding="utf-8")


# ── 入口 ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    mcp.run(transport="stdio")