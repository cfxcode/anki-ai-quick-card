# AI Quick Card (Anki AI 智能制卡插件)

一个轻量、零第三方依赖的 Anki 桌面端插件：粘贴一段文字或截图（支持**图文结合**），通过可配置的 LLM 大模型一键解析/提炼为 `Basic` / `Cloze` 卡片，经可视化预览编辑后直接批量写入 Anki。

## 核心特性

- **文字 + 图片多模态输入**
  - 支持直接粘贴整段卡片汇总、口语复盘、聊天记录、学习笔记。
  - 支持在输入框直接 `Cmd+V` / `Ctrl+V` 粘贴截图、拖入本地图片或点按钮多选图片，可配合文字指令（例如粘贴截图后写“把图里的表达做成口语填空卡”）。
  - 自动缩放压缩超大截图；可选勾选“将图片一并附在卡片背面”，自动写入 Anki 媒体库。
- **三种智能模式**
  - **自动判断（默认）**：已整理好的卡片清单则忠实原样提取，零散素材则自动提炼制卡。
  - **仅忠实解析**：严格还原原文、注释与 `{{c1::...}}` 填空语法，不乱改写。
  - **从素材提炼**：主动总结知识点生成卡片。
- **灵活的大模型配置**
  - 支持 **OpenAI 兼容协议**（内置 OpenAI、DeepSeek、Google Gemini、阿里云百炼、硅基流动、OpenRouter、本地 Ollama 等预设）及 **Anthropic (Claude)** 协议。
  - 图形化设置面板，支持 **一键测试连接**、自定义系统提示词、默认牌组与默认标签。
  - 兼容带 `<think>...</think>` 推理标签的模型输出。
- **预览编辑与安全入库**
  - 后台异步请求模型，不阻塞 Anki 主界面。
  - 支持逐条勾选、删除、切换 `Basic` / `Cloze` 模板、修改正背面/牌组/标签；自动标出缺少填空标记（`⚠️缺填空`）或缺少中文提示（`⚠️无提示`）的 Cloze 卡片。
  - 内置本地生成日志（**`📋 日志`** / **`工具 → AI 智能制卡日志...`**），自动记录最近 100 次输入文本、模型原始输出与解析结果（保存在 `user_files/logs/history.jsonl`，不含 API Key），方便随时排查。
  - 通过 Anki 原生集合接口写入，内置同模板首字段防重，写入后自动刷新界面并触发同步检测。

## 兼容环境

- Anki 桌面端 `23.10+`（已在 **macOS Anki 26.11 / Python 3.13 / PyQt6** 上测试通过）。
- 仅使用 Anki 内置依赖（`PyQt6`、`requests`），无需额外 `pip install`。

## 安装方法

直接克隆到 Anki 的插件目录 `addons21` 下并重启 Anki 即可：

**macOS:**
```bash
git clone https://github.com/cfxcode/anki-ai-quick-card.git \
  "$HOME/Library/Application Support/Anki2/addons21/ai_quick_card"
```

**Windows (PowerShell):**
```powershell
git clone https://github.com/cfxcode/anki-ai-quick-card.git `
  "$env:APPDATA\Anki2\addons21\ai_quick_card"
```

**Linux:**
```bash
git clone https://github.com/cfxcode/anki-ai-quick-card.git \
  "$HOME/.local/share/Anki2/addons21/ai_quick_card"
```

重启 Anki 后即可在顶部菜单栏 **`工具 (Tools)`** 中看到入口：
- **`AI 智能制卡...`**（快捷键：`Cmd + Shift + G` / `Ctrl + Shift + G`）
- **`AI 智能制卡设置...`**（也可以在 `工具 → 插件 → AI Quick Card → 配置` 中打开）

## 使用流程

1. 打开 **`工具 → AI 智能制卡设置...`**，选择服务商预设或自定义填好 `Base URL`、`API Key`、`Model`，点 **“测试连接”** 验证并保存。
2. 按 `Cmd + Shift + G`（Windows 为 `Ctrl + Shift + G`）打开主窗口。
3. 粘贴文字、截图或图文组合，按 **`Cmd + Enter` / `Ctrl + Enter`** 调用大模型生成预览。
4. 在下方核对或微调卡片内容，点击 **“添加选中卡片到 Anki”** 即可完成批量入库。

> **隐私与安全提示**：你的 API Key 会保存在 Anki 本地的 `meta.json` 中（已加入 `.gitignore`），不会被提交到 Git 仓库。

## 项目结构

```text
├── __init__.py          # 插件入口与菜单注册
├── main_dialog.py       # 图文输入、预览编辑与批量入库主窗口
├── settings_dialog.py   # LLM 参数配置与连接测试对话框
├── history_log.py       # 本地生成日志记录与图形化日志查看器
├── llm_client.py        # OpenAI 兼容 / Anthropic 多模态客户端与 JSON 容错解析
├── card_importer.py     # Anki 原生入库、媒体写入与防重逻辑
├── config_store.py      # 配置读写、服务商预设与默认提示词
├── config.json          # 默认配置模板
├── config.md            # 插件配置说明
└── manifest.json        # Anki 插件元信息
```

## License

MIT
