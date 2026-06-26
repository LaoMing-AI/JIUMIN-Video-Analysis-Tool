#!/usr/bin/env bash
# JIUMIN 视频拆解工具 — Mac / Linux 启动 Web UI
set -e
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
    echo "❌ 未找到 .venv, 请先运行: bash install.sh"
    exit 1
fi

# shellcheck disable=SC1091
source .venv/bin/activate

echo "========================================"
echo " JIUMIN 视频拆解工具"
echo "========================================"
echo
echo " Web UI: http://127.0.0.1:8765"
echo " 按 Ctrl+C 停止"
echo

exec python serve.py