"""
JIUMIN 视频拆解工具 — CLI 配置向导 (可选)

注意: 推荐在 Web UI 的「设置」面板里配置 API Key, 这是默认流程.
本脚本仅供以下场景使用:
  1) 仅使用 CLI (cli.py) 而不想启动 Web UI
  2) CI / 自动化脚本 / Docker 镜像构建
  3) SSH 远程无浏览器场景

用法:
    python setup_wizard.py                                  # 交互式
    python setup_wizard.py --non-interactive --api-key sk-xxx --quick   # 脚本化
"""
from __future__ import annotations
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
SETTINGS_PATH = DATA_DIR / "settings.json"


# ─────────────────────────── 颜色 (跨平台) ───────────────────────────

class C:
    """ANSI 颜色 (Windows 10+ 默认开启 VT mode, 老系统会自动忽略)"""
    BOLD = "\033[1m"
    DIM = "\033[2m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    CYAN = "\033[96m"
    RESET = "\033[0m"

    @classmethod
    def enable_windows_vt(cls):
        if sys.platform == "win32":
            try:
                import ctypes
                kernel32 = ctypes.windll.kernel32
                kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)
            except Exception:
                pass


def info(msg: str): print(f"{C.CYAN}ℹ{C.RESET}  {msg}")
def ok(msg: str): print(f"{C.GREEN}✓{C.RESET}  {msg}")
def warn(msg: str): print(f"{C.YELLOW}⚠{C.RESET}  {msg}")
def err(msg: str): print(f"{C.RED}✗{C.RESET}  {msg}", file=sys.stderr)
def head(msg: str): print(f"\n{C.BOLD}{C.CYAN}{msg}{C.RESET}")


# ─────────────────────────── 校验 ───────────────────────────

def validate_dashscope_key(key: str) -> str | None:
    key = key.strip()
    if not key:
        return "API Key 不能为空"
    if not key.startswith("sk-"):
        return "阿里云百炼 API Key 应以 'sk-' 开头"
    if len(key) < 20:
        return "API Key 长度过短, 请检查是否复制完整"
    return None


def validate_openai_key(key: str) -> str | None:
    key = key.strip()
    if not key:
        return None  # 可选
    if not (key.startswith("sk-") or key.startswith("sk-proj-")):
        return "OpenAI API Key 应以 'sk-' 或 'sk-proj-' 开头"
    return None


def prompt(question: str, default: str = "", secret: bool = False) -> str:
    suffix = f" [{default}]" if default else ""
    prompt_str = f"{C.BOLD}?{C.RESET}  {question}{suffix}: "
    if secret and sys.stdin.isatty():
        try:
            import getpass
            val = getpass.getpass(prompt_str)
        except Exception:
            val = input(prompt_str)
    else:
        val = input(prompt_str)
    val = val.strip()
    return val if val else default


def choose(question: str, options: list[tuple[str, str]], default: str = "") -> str:
    """options: [(value, label), ...]"""
    print(f"{C.BOLD}?{C.RESET}  {question}")
    for i, (val, label) in enumerate(options, 1):
        marker = "  " if val != default else " ›"
        print(f"   {C.DIM}{marker} {i}) {label}{C.RESET}")
    while True:
        raw = input(f"   {C.DIM}选择 [1-{len(options)}]{C.RESET}: ").strip()
        if not raw and default:
            return default
        try:
            idx = int(raw) - 1
            if 0 <= idx < len(options):
                return options[idx][0]
        except ValueError:
            pass
        err(f"请输入 1-{len(options)} 之间的数字")


# ─────────────────────────── 配置写入 ───────────────────────────

def load_existing() -> dict:
    if SETTINGS_PATH.exists():
        try:
            return json.load(open(SETTINGS_PATH, encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_settings(settings: dict):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(settings, f, ensure_ascii=False, indent=2)


# ─────────────────────────── 主流程 ───────────────────────────

def run_interactive():
    C.enable_windows_vt()
    head("═══════════════════════════════════════════════════════════")
    head("  JIUMIN 视频拆解工具 — 首次配置向导")
    head("═══════════════════════════════════════════════════════════")
    print()
    info("这个向导会帮你填好 API Key 和默认参数.")
    info("所有数据保存在 data/settings.json (可随时修改).")
    print()

    existing = load_existing()
    if existing.get("dashscope_api_key"):
        warn(f"检测到已有 API Key (末尾: ...{existing['dashscope_api_key'][-6:]})")
        if choose("继续配置?", [("yes", "继续"), ("no", "退出")], default="no") == "no":
            return

    # ── 1. 通义千问 API Key ──
    head("[1/4] 阿里云百炼 API Key  (必需)")
    print(f"   {C.DIM}注册地址: https://dashscope.aliyun.com/{C.RESET}")
    print(f"   {C.DIM}推荐国内用户使用, 中文场景识别最准.{C.RESET}")
    while True:
        key = prompt("DASHSCOPE_API_KEY", default=existing.get("dashscope_api_key", ""), secret=True)
        err_msg = validate_dashscope_key(key)
        if not err_msg:
            break
        err(err_msg)
        if not sys.stdin.isatty():
            err("非交互模式, 直接退出")
            sys.exit(1)
    existing["dashscope_api_key"] = key
    ok("阿里云百炼 API Key 已保存")

    # ── 1b. Workspace Key 需配置专属 Base URL ──
    if key.startswith("sk-ws-"):
        warn("检测到 Workspace 专属 Key（sk-ws-开头）")
        info("Workspace Key 必须搭配专属端点，否则会 404。")
        print(f"   {C.DIM}请到百炼控制台 → 业务空间 → 复制 openAiCompatible 地址{C.RESET}")
        print(f"   {C.DIM}格式示例: https://ws-xxx.cn-beijing.maas.aliyuncs.com/compatible-mode/v1{C.RESET}")
        workspace_url = prompt(
            "openAiCompatible 地址（兼容模式 Base URL）",
            default=existing.get("dashscope_base_url",
                "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        )
        if workspace_url and "/compatible-mode" not in workspace_url:
            warn("URL 不以 /compatible-mode/v1 结尾，可能导致 404")
            if choose("继续使用此URL?", [("yes", "是"), ("no", "取消")], default="no") == "no":
                workspace_url = ""
        if workspace_url:
            existing["dashscope_base_url"] = workspace_url
            ok(f"Base URL 已设置: {workspace_url}")

    # ── 2. OpenAI Key (可选) ──
    head("[2/4] OpenAI API Key  (可选, 作为备选)")
    print(f"   {C.DIM}留空跳过. 填了之后可在设置里切换.{C.RESET}")
    openai_key = prompt("OPENAI_API_KEY", default=existing.get("openai_api_key", ""), secret=True)
    err_msg = validate_openai_key(openai_key)
    if err_msg:
        err(err_msg)
        openai_key = ""
    if openai_key:
        existing["openai_api_key"] = openai_key
        ok("OpenAI Key 已保存 (作为备选)")
    else:
        info("跳过 OpenAI")

    # ── 3. 默认模型档位 ──
    head("[3/4] 默认分析档位")
    quality = choose("选择默认档位:", [
        ("economy",  "经济 (快+便宜, ~0.5 元/10 分钟)"),
        ("standard", "标准 (推荐, ~2 元/10 分钟)"),
        ("quality",  "高质量 (深分析, ~8 元/10 分钟)"),
    ], default=existing.get("default_quality", "standard"))
    existing["default_quality"] = quality
    ok(f"默认档位: {quality}")

    # ── 4. Web 端口 ──
    head("[4/4] Web UI 端口 (默认 8765)")
    port_str = prompt("WEB_PORT", default=str(existing.get("web_port", 8765)))
    try:
        port = int(port_str)
        if not (1024 <= port <= 65535):
            raise ValueError
    except ValueError:
        warn("端口无效, 使用默认 8765")
        port = 8765
    existing["web_port"] = port
    ok(f"Web 端口: {port}")

    # ── 保存 ──
    head("保存配置")
    save_settings(existing)
    ok(f"已写入 {SETTINGS_PATH.relative_to(BASE_DIR)}")

    # ── 后续引导 ──
    print()
    head("✅ 配置完成! 下一步:")
    print()
    print(f"   {C.BOLD}命令行试用:{C.RESET}")
    print(f"     {C.CYAN}python cli.py /path/to/your/video.mp4{C.RESET}")
    print()
    print(f"   {C.BOLD}启动 Web 界面:{C.RESET}")
    print(f"     {C.CYAN}python serve.py{C.RESET}  (然后浏览器打开 http://127.0.0.1:{port})")
    print()
    print(f"   {C.BOLD}接入 Claude Desktop (MCP):{C.RESET}")
    print(f"     {C.CYAN}python mcp_server.py{C.RESET}  (需要先 pip install mcp)")
    print()


def run_non_interactive(api_key: str, quick: bool, openai_key: str = ""):
    settings = load_existing()
    err_msg = validate_dashscope_key(api_key)
    if err_msg:
        err(err_msg)
        sys.exit(1)
    settings["dashscope_api_key"] = api_key
    if openai_key:
        settings["openai_api_key"] = openai_key
    if quick:
        settings.setdefault("default_quality", "standard")
    save_settings(settings)
    ok(f"已写入 {SETTINGS_PATH}")


# ─────────────────────────── 环境自检 (--check) ───────────────────────────

def check_python() -> tuple[bool, str]:
    v = sys.version_info
    ok_ = v >= (3, 10)
    return ok_, f"Python {v.major}.{v.minor}.{v.micro}" + ("" if ok_ else " (需要 3.10+)")


def check_ffmpeg() -> tuple[bool, str]:
    try:
        from src.utils.ffmpeg import which_ffmpeg
        ff = which_ffmpeg()
    except Exception as e:
        return False, str(e).split("\n")[0]

    try:
        out = subprocess.run(
            [ff, "-version"],
            capture_output=True, text=True, encoding="utf-8", timeout=5,
        )
        first_line = (out.stdout or out.stderr).splitlines()[0] if (out.stdout or out.stderr) else ff
    except Exception as e:
        return False, f"{ff} (failed to run: {e})"
    return True, first_line


def check_settings() -> tuple[bool, str]:
    if not SETTINGS_PATH.exists():
        return False, f"{SETTINGS_PATH.relative_to(BASE_DIR)} 不存在 (请运行 install 脚本或 setup_wizard)"
    try:
        s = json.load(open(SETTINGS_PATH, encoding="utf-8"))
    except Exception as e:
        return False, f"{SETTINGS_PATH.relative_to(BASE_DIR)} 解析失败: {e}"
    key = s.get("dashscope_api_key", "")
    if not key:
        return False, f"{SETTINGS_PATH.relative_to(BASE_DIR)} 中没有 dashscope_api_key"
    return True, f"dashscope_api_key 末尾: ...{key[-6:]}"


def run_check() -> int:
    """Environment health check. Returns 0 if all pass, else 1."""
    C.enable_windows_vt()
    head("═══════════════════════════════════════════════════════════")
    head("  JIUMIN 环境自检")
    head("═══════════════════════════════════════════════════════════")
    print()

    results = [
        ("Python",        check_python()),
        ("ffmpeg",        check_ffmpeg()),
        ("settings.json", check_settings()),
    ]

    all_ok = True
    for name, (is_ok, detail) in results:
        if is_ok:
            ok(f"{name:<14} OK   {detail}")
        else:
            err(f"{name:<14} FAIL {detail}")
            all_ok = False

    print()
    if all_ok:
        head("✅ 全部通过 — 可以启动 start_web.bat")
        return 0
    else:
        head("❌ 有项目未通过 — 请按上面 FAIL 信息修复后再试")
        return 1


def main():
    ap = argparse.ArgumentParser(description="JIUMIN 配置向导")
    ap.add_argument("--non-interactive", action="store_true",
                    help="非交互模式 (脚本/CI 用)")
    ap.add_argument("--api-key", help="阿里云百炼 API Key (非交互模式)")
    ap.add_argument("--openai-key", default="", help="OpenAI API Key (非交互模式, 可选)")
    ap.add_argument("--quick", action="store_true",
                    help="使用推荐默认 (档位=standard)")
    ap.add_argument("--check", action="store_true",
                    help="只跑环境自检 (Python / ffmpeg / settings.json)")
    args = ap.parse_args()

    if args.check:
        sys.exit(run_check())

    if args.non_interactive:
        if not args.api_key:
            err("--non-interactive 必须配合 --api-key 使用")
            sys.exit(1)
        run_non_interactive(args.api_key, args.quick, args.openai_key)
    else:
        if not sys.stdin.isatty():
            err("检测到非交互终端, 请用 --non-interactive --api-key ... 模式")
            sys.exit(1)
        run_interactive()


if __name__ == "__main__":
    main()