"""
Web 服务器启动入口
用法: python serve.py
"""
from __future__ import annotations
import sys
from pathlib import Path
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.config import WEB_HOST, WEB_PORT
from src.backend.api import app


def main():
    print(f"JIUMIN · 提示词复刻拆解")
    print(f"   访问: http://{WEB_HOST}:{WEB_PORT}")
    print()
    uvicorn.run(app, host=WEB_HOST, port=WEB_PORT, log_level="info")


if __name__ == "__main__":
    main()
