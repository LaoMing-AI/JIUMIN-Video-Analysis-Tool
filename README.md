# JIUMIN-Video Analysis Tool

> AI-powered short video breakdown & replication tool — extract structure, dialogue, prompts, and quality from any video.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)]()

## 它能做什么

给定一个本地短视频（mp4 / mov / avi / mkv / webm / flv / wmv），自动生成包含 **4 个模块** 的完整拆解报告：

| 模块 | 内容 |
|---|---|
| 📊 **结构分析** | 前 3 秒钩子评分 (5 维度) · 分镜表 · BGM 节拍/情绪/风格 · 视频类型判定 · 平台推荐 |
| 📝 **文案提取** | 音频转录 (Paraformer ASR) · 逐镜头旁白/台词 · 画面文字 OCR |
| 🎬 **可复刻提示词** | Master Prompt 全片版 · 分镜提示词 · Kling 多镜头一句话标签 |
| 📈 **质量评估** | 综合得分 · 维度评价 · 全局风格锚点 |

输出格式：`md` (默认，与 web 下载一致) / `json` / `txt` / `docx`，每个报告文件都带 `analyzed_at` 时间戳。

---

## 🚀 安装方式（4 种，按需选择）

### ✅ 方式 A：Agent 开发者（有 Python 环境）— 最快

```bash
git clone <repo-url>
cd "JIUMIN-Video Analysis Tool"
python -m venv .venv
.venv\Scripts\activate           # Windows
source .venv/bin/activate        # macOS / Linux
pip install -r requirements.txt
python setup_wizard.py           # 填 API Key
python cli.py your_video.mp4
```

### ✅ 方式 B：普通 Windows 用户（双击安装）

1. 解压 ZIP
2. 双击 `install-win.bat`（自动创建 venv + 装依赖 + 自动从 BtbN 下载 ffmpeg + 启动配置向导，完成后按 1 即可启动 Web UI）
3. 按提示填 API Key
4. 双击 `start_web.bat`，浏览器自动打开 `http://127.0.0.1:8765`

> `install-win.bat` 内置自检：Python / ffmpeg / venv / 依赖 / API Key 全部检查后才启动。安装完成后可按键选择直接启动 Web UI。
> ffmpeg 不在仓库里（单文件 100 MB 限制），第一次运行 install 脚本时会从 [BtbN/ffmpeg-builds](https://github.com/BtbN/ffmpeg-builds/releases/latest) 自动下载到 `ffmpeg_bin/`（~80 MB）

### ✅ 方式 C：Mac / Linux 用户

```bash
chmod +x install-shell.sh start_web.sh
bash install-shell.sh --with-mcp
bash start_web.sh
```

> 同上，macOS / Linux 也会自动从 BtbN 下载对应平台的 ffmpeg 二进制

### ✅ 方式 D：Claude Desktop 用户（MCP 插件）

```bash
pip install "mcp[cli]>=1.0.0"
```

编辑 `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) 或 `%APPDATA%\Claude\claude_desktop_config.json` (Windows)：

```json
{
  "mcpServers": {
    "jiumin": {
      "command": "python",
      "args": ["<项目绝对路径>/mcp_server.py"]
    }
  }
}
```

重启 Claude Desktop，对话中即可调用：
- `analyze_video(video_path, quality, first_n_seconds, output_format)`
- `list_supported_formats()`
- `get_tool_schema()`

---

## 🔑 API Key 获取（阿里云百炼）

本工具依赖 **阿里云百炼 (DashScope)** 平台的 3 类模型，请在百炼控制台开通后获取 API Key：

| 模型 | 用途 | 百炼开通路径 |
|---|---|---|
| **qwen-vl-flash** 或 **qwen3-vl-plus** 或 **qwen3-vl-max** | 视觉理解 / OCR / 画面描述 | 控制台 → 模型广场 → 搜索 `qwen-vl` 开通 |
| **qwen-flash** 或 **qwen-plus** 或 **qwen3-7-max** | 文本生成 / 综合分析 | 控制台 → 模型广场 → 搜索 `qwen` 开通 |
| **paraformer-v2** | 语音识别 (ASR) | 控制台 → 模型广场 → 搜索 `paraformer` 开通 |

### 申请步骤

1. 打开 https://dashscope.aliyun.com/ 用阿里云账号登录
2. 右上角 → **API-KEY 管理** → **创建 API-KEY**（复制保存，关闭后无法再看）
3. **开通模型**（首次使用免费额度）：
   - 控制台 → **模型广场** → 搜索上述模型名 → 点 **「开通」**
4. 运行 `python setup_wizard.py`，把 API Key 粘进去（`sk-` 开头）

> 💰 默认档 `economy` 约 **0.5 元/10 分钟** 视频，`standard` 约 2 元，`quality` 约 8 元。

### ⚠️ Workspace 用户特别注意

如果你在百炼控制台创建了**业务空间（Workspace）**，你的 Key 会是 `sk-ws-` 开头，且有一个**专属端点地址**（非默认 `dashscope.aliyuncs.com`）。这种 Key 必须额外配置 Base URL，否则会 404。

**如何确认**：在百炼控制台 → 业务空间 → 选中你的空间 → 你会看到两个地址：

| 控制台字段 | 用途 | 填入本工具的位置 |
|-----------|------|-----------------|
| API Key | `sk-ws-H.xxxx` | 设置 → API 配置 → 通义千问 API Key |
| **openAiCompatible** ← 就是这个 | `https://ws-xxx.cn-beijing.maas.aliyuncs.com/compatible-mode/v1` | 设置 → API 配置 → Base URL |

> ⚠️ 注意：填的是 **openAiCompatible**（兼容模式地址），不是 dashScope（原生 API 地址）。两者不同，搞混会 404。

**通过 setup_wizard 配置**：向导会自动检测 `sk-ws-` Key 并提示你填 Base URL。

**通过 Web UI 配置**：设置 → API 配置 → 填入 Key 后，**务必修改下方 Base URL** 为你的专属地址（以 `/compatible-mode/v1` 结尾），否则点"测试连通性"会报 404。

**400/404 错误排查**：
- 检查 Base URL 是否以 `/compatible-mode/v1` 结尾（不是 `/api/v1`）
- 检查 Key 和 Base URL 是否属于同一个 Workspace（不同空间 Key 不通用）
- 确认已到百炼控制台开通所需模型

---

## 💻 命令行用法（CLI）

### 基础调用

```bash
# 最小: 视频路径即可, 默认 md 格式 + standard 档
python cli.py video.mp4

# 全参: 经济档, 仅分析前 15 秒, 输出 JSON
python cli.py video.mp4 --quality economy --first-n 15 --format json

# 自定义输出位置
python cli.py video.mp4 --output "D:\reports\demo.md"

# 跳过缓存, 强制重跑
python cli.py video.mp4 --no-cache

# 机器可读日志 (NDJSON)
python cli.py video.mp4 --log-format json --quiet
```

### 参数说明

| 参数 | 默认 | 说明 |
|---|---|---|
| `video` | (必填) | 视频文件绝对路径 |
| `--quality` | `standard` | `economy` / `standard` / `quality` |
| `--first-n` | `0` (全片) | 仅分析前 N 秒 |
| `--format` | `md` | `md` / `json` / `txt` / `docx` |
| `--output` | 自动生成 | 自定义输出路径 |
| `--no-cache` | `False` | 跳过缓存 |
| `--log-format` | `text` | `text` / `json` / `none` |
| `--quiet` | `False` | 抑制 INFO 日志 |

### 档位 / 成本对照

| 档位 | VL 模型 | LLM 模型 | 成本 (10 分钟视频) | 适用场景 |
|---|---|---|---|---|
| `economy` | qwen-vl-flash | qwen-flash | ~0.5 元 | 快速预览 / 批量筛查 |
| `standard` | qwen3-vl-plus | qwen-plus | ~2 元 | 日常使用 (推荐) |
| `quality` | qwen3-vl-max | qwen3-7-max | ~8 元 | 重要视频深度分析 |

---

## 🌐 Web UI 用法

`start_web.bat` / `start_web.sh` 启动后：

1. 浏览器自动打开 `http://127.0.0.1:8765`
2. 拖入视频 → 选档位 → 开始分析
3. 完成后 **下载报告** 按钮 → md / json / docx / txt 四种格式

Web UI 与 CLI 输出 100% 一致（共用同一渲染器）。

---

## 🤖 Agent 调用（tool_schema.json）

`tool_schema.json` 是 AI Agent（如 GPT / Claude / 自研 Agent）的调用规范。Agent 读这个 JSON 即可知道：

- 工具名称、版本、描述
- 所有参数 (含类型、必填、默认值、枚举)
- 前置依赖（Python 版本、ffmpeg、API Key 来源）
- 推荐的用户提问模板（quality / first_n / format）

### 调用示例

```bash
# Agent 在内部执行:
python cli.py "/abs/path/to/video.mp4" \
  --quality standard \
  --first-n 30 \
  --format md \
  --log-format json --quiet
```

返回值：包含 `analyzed_at` 时间戳的 4 模块报告。

---

## 🛠️ 开发指南

### 目录结构

```
JIUMIN-Video Analysis Tool/
├── cli.py                    # CLI 入口 (Agent 调用)
├── mcp_server.py             # MCP server 入口 (Claude Desktop)
├── serve.py                  # Web UI 入口 (FastAPI)
├── setup_wizard.py           # 首次运行配置向导
├── install-win.bat            # Windows 安装脚本
├── install-shell.sh           # macOS / Linux 安装脚本
├── start_web.bat / .sh       # 跨平台启动脚本
├── tool_schema.json          # Agent 调用规范
├── requirements.txt          # Python 依赖
├── .env.example              # 环境变量模板
├── ffmpeg_bin/               # ffmpeg / ffprobe (install 脚本自动下载, gitignored)
├── scripts/
│   └── install_ffmpeg.py     # 跨平台 ffmpeg 自动下载 (BtbN/ffmpeg-builds)
├── src/
│   ├── backend/              # FastAPI 后端
│   ├── pipeline/             # 视频处理 pipeline
│   ├── synthesize/           # 视频合成 (TTS / BGM / 字幕)
│   ├── utils/                # 通用工具 (含 report_combiner)
│   └── web/                  # 前端 (单页 Alpine.js)
└── data/
    ├── uploads/              # 用户上传视频 (运行时)
    ├── cache/                # 分析缓存 (运行时)
    └── settings.json         # API Key 配置 (首次运行后生成)
```

### 本地开发

```bash
git clone <repo-url>
cd "JIUMIN-Video Analysis Tool"
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python setup_wizard.py --non-interactive --api-key sk-xxx --quick

# Web UI 开发模式 (热重载)
uvicorn serve:app --reload --port 8765

# CLI 调试
python cli.py test.mp4 --log-format json --quiet
```

---

## ❓ 常见问题

**Q: install-win.bat 报 "python 不是内部或外部命令"？**
A: 没装 Python，或装时没勾 "Add Python to PATH"。重装时务必勾选。

**Q: 视频处理失败？**
A: 检查 ffmpeg。运行 `python setup_wizard.py --check` 看自检结果。ffmpeg 不在仓库里 — 第一次运行 `install-win.bat`/`install-shell.sh` 会自动从 [BtbN/ffmpeg-builds](https://github.com/BtbN/ffmpeg-builds/releases/latest) 下载到 `ffmpeg_bin/`；如果下载失败（无网/被墙），脚本会提示手动安装并给出对应平台命令。

**Q: install 时 ffmpeg 下载很慢 / 卡住？**
A: BtbN 的 release 在 GitHub，全球 CDN，国内偶尔会慢。可以：
1. 重跑 `install-win.bat` / `install-shell.sh` (脚本会自动跳过已下载的部分)
2. 或手动下载后放到 `ffmpeg_bin/`：Windows 把 `ffmpeg.exe` + `ffprobe.exe` 两个文件丢进去即可

**Q: API Key 报 401？**
A: 检查 `data/settings.json` 的 `dashscope_api_key` 是否正确；或到百炼控制台确认 key 未过期。

**Q: 模型没开通报 404？**
A: 到百炼控制台 → 模型广场 → 搜索需要的模型 → 点「开通」。

**Q: 想从 web 切换到 CLI？**
A: 直接 `python cli.py video.mp4`，二者共享同一 pipeline 和报告生成器。

**Q: 缓存怎么清？**
A: 删除 `data/cache/` 目录，或 CLI 加 `--no-cache`。

---

## 🤝 贡献

欢迎 PR / Issue。本项目采用 MIT 许可证。

主要贡献方向：
- 新模型接入 (Gemini / Claude / GLM-4V 等)
- 新增分镜算法 (TransNetV2 / AutoShot)
- Web UI 优化 (Vue / React 重构)
- 多语言报告 (i18n)

---

## 📄 许可证

本项目基于 [MIT License](LICENSE) 开源。

---

## 🙏 致谢

- 阿里云百炼 (DashScope) 提供视觉/语音/文本模型 API
- PySceneDetect 场景检测
- FastAPI / Alpine.js / uvicorn
- 所有 contributor