# JIUMIN-Video-Analysis-Tool 优化建议与修复汇总

> 本文档汇总了在 Windows 环境下从新用户视角发现的所有问题、修复方案及改动清单，供仓库主审阅合并。

---

## 1. CDN JS 国内加载缓慢/白屏

**问题**：`index.html` 从 `cdn.jsdelivr.net` 加载 Alpine.js 和 marked.js，国内访问极慢或超时，导致 Web UI 打开后长时间白屏。

**根因**：jsdelivr CDN 在中国大陆不稳定。

**修复**：将两个 JS 文件下载到 `src/web/` 本地，改为从本地加载。

**改动文件**：
- `src/web/alpine.min.js` — 新增（44KB）
- `src/web/marked.min.js` — 新增（39KB）
- `src/web/index.html` L7-8 — `<script src="https://cdn.jsdelivr.net/...">` → `<script src="/static/alpine.min.js">`

---

## 2. start_web.bat 浏览器无法自动打开

**问题**：双击 `start_web.bat` 后，浏览器不自动打开，CMD 窗口报 "系统找不到文件 http://127.0.0.1:!PORT!"。

**根因**：脚本使用 `!PORT!` 延迟变量展开语法（因为端口号在 `for` 循环内读取），但缺少 `setlocal enabledelayedexpansion`，导致 `!PORT!` 被当作字面字符串。

**修复**：在 `@echo off` 后添加 `setlocal enabledelayedexpansion`。

**改动文件**：
- `start_web.bat` L2 — 新增 `setlocal enabledelayedexpansion`

---

## 3. Workspace 专属 Key 首次配置必踩坑（404）

**问题**：在阿里云百炼创建业务空间（Workspace）的用户，拿到的 Key 以 `sk-ws-` 开头，必须搭配专属端点才能用。但 `setup_wizard.py` 只问 Key，不问 `base_url`。用户填完 Key 点测试永远 404，不知道哪里出错。

**修复**：
- `setup_wizard.py`：检测到 Key 以 `sk-ws-` 开头时，自动提示用户填写专属 `base_url`（引导用户到控制台复制 `openAiCompatible` 地址）
- `settings.py`：新增校验 — workspace Key 配默认 base_url 时弹警告
- `index.html`：base_url 输入框 hint 明确告诉用户到控制台复制 `openAiCompatible` 地址
- `README.md`：新增 "Workspace 用户特别注意" 章节，含字段对照表和排查步骤

**改动文件**：
- `setup_wizard.py` — 新增 workspace Key 检测 + base_url 提示
- `src/utils/settings.py` `validate_settings()` — 新增 workspace Key URL 校验
- `src/web/index.html` — 优化 base_url hint 文案
- `README.md` — 新增 workspace 专属章节

---

## 4. 连通性测试 404 不区分根因

**问题**：测试连通性报 404，用户不知道是 Key 错了、模型没开通、还是 base_url 不对。workspace 用户尤其困惑。

**修复**：根据 Key 类型和错误码给出针对性提示：
- workspace Key（`sk-ws-`）404 → 提示检查 base_url
- 普通 Key 404 → 提示到百炼控制台开通模型
- 401 → 提示 Key 无效
- 超时 → 提示网络问题

**改动文件**：
- `src/backend/api.py` `test_api_keys()` — 404 分支区分 workspace/普通用户

---

## 5. 连通性测试超时过长（30s → 8s）

**问题**：点击"测试连通性"，最长等待 90 秒（3 个服务串行 × 30s 超时），用户体验极差。

**修复**：
- 超时从 30s 降到 8s
- LLM 和 VL 两个 API 调用改为 `asyncio.gather` 并行执行
- Paraformer 测试改为仅 import 检查（不发 API 请求）

**改动文件**：
- `src/backend/api.py` `_call_openai_chat()` — `timeout=30` → `timeout=8`
- `src/backend/api.py` `test_api_keys()` — LLM/VL 并行 + Paraformer 轻量化

---

## 6. install-win.bat 结尾像菜单但不可交互

**问题**：安装完成后显示 `[A] Start Web UI / [B] Command-line / [C] Claude Desktop MCP`，用户按 A/B/C 没反应，只能按任意键关窗。

**根因**：只是 `echo` 文字 + `pause`，没有用 `choice` 命令做交互式选择。

**修复**：改用 `choice /c 123` 交互菜单，选 1 自动启动 Web UI，选 2 显示 CLI 指引，选 3 退出。

**改动文件**：
- `install-win.bat` — 结尾改为 `choice` 交互菜单

---

## 7. 设置页 base_url 无格式校验

**问题**：用户在 UI 里把 base_url 填成 `/api/v1`（DashScope 原生 API 地址），保存后测试 404，无任何提示。工具使用的是 OpenAI 兼容模式，base_url 必须以 `/compatible-mode/v1` 结尾。

**修复**：保存设置时校验 base_url，不以 `/compatible-mode/v1` 结尾则弹警告。

**改动文件**：
- `src/utils/settings.py` `validate_settings()` — 新增 base_url 结尾校验

---

## 8. 设置页新增恢复默认按钮

**问题**：用户改乱配置后不知道怎么还原，只能手动编辑 `settings.json`。

**修复**：设置页底部新增"恢复默认"按钮，一键重置所有设置为出厂值。

**改动文件**：
- `src/web/index.html` — 新增按钮 + `resetSettings()` 函数
- `src/backend/api.py` — 新增 `POST /api/settings/reset` 接口

---

## 9. 数据路径显示优化

**问题**：设置页"数据位置"仅显示一个绝对路径（如 `D:\JIUMIN-...\data\settings.json`），用户误以为路径写死在 D 盘，担心移动项目后数据丢失。

**根因**：路径本身已是动态计算（基于项目根目录），但 UI 没有展示清楚。

**修复**：设置页"数据位置"区域展示项目根目录、数据目录、输出目录三个字段，用户可以直观看到路径跟随项目位置变化。

**改动文件**：
- `src/backend/api.py` `get_settings()` — 新增 `project_root` / `data_dir` / `output_dir` 字段
- `src/web/index.html` — 数据位置区域改版展示

---

## 10. 保存设置成功无反馈

**问题**：点"保存"后窗口直接关闭，用户不确定是否保存成功。

**修复**：保存成功后按钮短暂显示 "✓ 已保存"，600ms 后再关闭窗口；有警告时延迟 1.5 秒关闭让用户看到提示。

**改动文件**：
- `src/web/index.html` `saveSettings()` — 新增保存成功视觉反馈

---

## 改动文件清单

| 文件 | 变更类型 | 说明 |
|------|----------|------|
| `src/web/alpine.min.js` | 新增 | Alpine.js 本地副本 |
| `src/web/marked.min.js` | 新增 | marked.js 本地副本 |
| `src/web/index.html` | 修改 | CDN→本地、UI 优化、保存反馈、恢复默认、数据路径展示、base_url hint |
| `src/backend/api.py` | 修改 | 连通性测试加速、404 区分根因、reset 接口、数据路径字段 |
| `src/utils/settings.py` | 修改 | workspace Key + base_url 格式校验 |
| `setup_wizard.py` | 修改 | workspace Key 检测 + base_url 提示 |
| `start_web.bat` | 修改 | `setlocal enabledelayedexpansion` |
| `install-win.bat` | 修改 | 结尾改为交互式菜单 |
| `README.md` | 修改 | workspace 章节 |
