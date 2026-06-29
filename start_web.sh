#!/usr/bin/env bash
# JIUMIN 视频拆解工具 — Mac / Linux 启动 Web UI
set -e
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
    echo "❌ 未找到 .venv, 请先运行: bash install-shell.sh"
    exit 1
fi

# shellcheck disable=SC1091
source .venv/bin/activate

# ── 自检: ffmpeg ──
if [ -x "ffmpeg_bin/ffmpeg" ]; then
    echo "✓ ffmpeg (bundled):  $(./ffmpeg_bin/ffmpeg -version 2>&1 | head -n1)"
elif command -v ffmpeg >/dev/null 2>&1; then
    echo "✓ ffmpeg (system PATH): $(ffmpeg -version 2>&1 | head -n1)"
else
    echo "⚠ ffmpeg 未找到, 正在从 BtbN 下载 ..."
    python3 scripts/install_ffmpeg.py
    if [ ! -x "ffmpeg_bin/ffmpeg" ]; then
        echo "❌ ffmpeg 下载失败, 请手动安装 (brew install ffmpeg / apt install ffmpeg)"
        exit 1
    fi
fi

echo "========================================"
echo " JIUMIN 视频拆解工具"
echo "========================================"
echo
echo " Web UI: http://127.0.0.1:8765"
echo " 按 Ctrl+C 停止"
echo

exec python serve.py