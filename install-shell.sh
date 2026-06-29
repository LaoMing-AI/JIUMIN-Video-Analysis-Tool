#!/usr/bin/env bash
# JIUMIN 视频拆解工具 — Mac / Linux 安装脚本
# 等价于 install-win.bat, 在 macOS / Linux 上跑.
#
# 用法:    bash install-shell.sh
#          bash install.sh --with-mcp   # 顺带装 MCP server 依赖
#
set -e

cd "$(dirname "$0")"

echo "========================================"
echo " JIUMIN 视频拆解工具 — 安装脚本"
echo "========================================"
echo

# ── 检查 Python ──
PYTHON=""
for cmd in python3 python; do
    if command -v "$cmd" >/dev/null 2>&1; then
        ver=$("$cmd" -c 'import sys; print("%d.%d"%sys.version_info[:2])')
        major=$(echo "$ver" | cut -d. -f1)
        minor=$(echo "$ver" | cut -d. -f2)
        if [ "$major" -ge 3 ] && [ "$minor" -ge 10 ]; then
            PYTHON="$cmd"
            break
        fi
    fi
done

if [ -z "$PYTHON" ]; then
    echo "[ERROR] 未找到 Python 3.10+, 请先安装:"
    echo "   macOS:  brew install python@3.11"
    echo "   Ubuntu: sudo apt install python3.11 python3.11-venv"
    echo "   Arch:   sudo pacman -S python"
    exit 1
fi
echo "[1/4] Python: $($PYTHON --version) ($PYTHON)"

# ── 检查 ffmpeg ──
if [ -x "ffmpeg_bin/ffmpeg" ]; then
    echo "[2/4] ffmpeg (bundled): $(./ffmpeg_bin/ffmpeg -version 2>&1 | head -n1)"
elif command -v ffmpeg >/dev/null 2>&1; then
    echo "[2/4] ffmpeg (system PATH): $(ffmpeg -version 2>&1 | head -n1)"
else
    echo "[2/4] ffmpeg not found. Downloading from BtbN/ffmpeg-builds ..."
    "$PYTHON" scripts/install_ffmpeg.py
    if [ ! -x "ffmpeg_bin/ffmpeg" ]; then
        echo "         [ERROR] ffmpeg 安装失败"
        echo "         请手动安装: macOS brew install ffmpeg / Linux apt install ffmpeg"
        echo "         或把 ffmpeg 二进制放到 ffmpeg_bin/"
        exit 1
    fi
    echo "       ffmpeg 已装到 ffmpeg_bin/ffmpeg"
fi

# ── 创建 venv ──
echo "[3/4] 创建虚拟环境..."
if [ ! -d ".venv" ]; then
    "$PYTHON" -m venv .venv
    echo "       venv 创建成功: .venv/"
else
    echo "       venv 已存在, 跳过"
fi

# shellcheck disable=SC1091
source .venv/bin/activate
python -V
pip install --upgrade pip --quiet

# ── 安装依赖 ──
echo "[4/4] 安装依赖 (首次约 1-3 分钟)..."
pip install -r requirements.txt

# 可选: MCP server
if [[ "$*" == *"--with-mcp"* ]]; then
    echo "[4/4+] 安装 MCP server 依赖..."
    pip install "mcp[cli]>=1.0.0"
fi

echo
echo "========================================"
echo " ✅ 安装完成!"
echo "========================================"
echo
echo "下一步:"
echo "  [1] 启动 Web UI (推荐)"
echo "  [2] 命令行模式"
echo "  [3] 退出"
echo
read -p "请选择 [1/2/3]: " choice
case "$choice" in
  1)
    echo "正在启动 Web UI..."
    bash start_web.sh
    ;;
  2)
    echo
    echo "命令行用法:"
    echo "  source .venv/bin/activate"
    echo "  python cli.py /path/to/video.mp4"
    echo "  (如需配置: python setup_wizard.py)"
    echo
    ;;
  *)
    echo "退出。详细文档: README.md"
    ;;
esac