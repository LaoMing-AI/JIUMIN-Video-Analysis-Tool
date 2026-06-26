#!/usr/bin/env bash
# JIUMIN 视频拆解工具 — Mac / Linux 安装脚本
# 等价于 install.bat, 在 macOS / Linux 上跑.
#
# 用法:    bash install.sh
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
echo "  1. 填 API Key:"
echo "       bash setup_wizard.sh   (交互向导)"
echo "       # 或手动:"
echo "       cp .env.example .env"
echo "       nano .env               # 编辑 DASHSCOPE_API_KEY"
echo
echo "  2a. 启动 Web UI:"
echo "       bash start_web.sh"
echo "       # 浏览器打开 http://127.0.0.1:8765"
echo
echo "  2b. 直接命令行调用:"
echo "       source .venv/bin/activate"
echo "       python cli.py /path/to/video.mp4"
echo
echo "  2c. Claude Desktop 用户:"
echo "       python mcp_server.py    # MCP 协议"
echo
echo "详细文档: README.md"