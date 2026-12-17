# AI Quick Card (AI 智能制卡) 配置说明

建议直接通过图形化界面修改配置：**工具 → AI 智能制卡设置...**（或在“AI 智能制卡”窗口右上角点击“⚙️ 模型设置”）。

- `api_protocol`: 接口协议，`openai`（OpenAI 兼容接口，适用于 OpenAI / DeepSeek / Gemini / 百炼 / 硅基流动 / OpenRouter / Ollama 等）或 `anthropic`（Claude 官方 Messages API）
- `base_url`: 接口基础地址（例如 `https://api.deepseek.com/v1`）
- `api_key`: API 密钥
- `model`: 模型名称（例如 `deepseek-chat`、`gpt-4o-mini`、`gemini-2.5-flash`）
- `temperature`: 生成温度，默认 `0.2`
- `timeout`: 请求超时秒数，默认 `90`
- `default_deck`: 默认写入的牌组名（例如 `English`）
- `default_tags`: 默认附加标签，多个标签用空格分隔（例如 `口语`）
- `default_mode`: 默认解析模式，`auto`（自动判断）、`parse`（仅忠实解析）、`generate`（从素材提炼）
- `skip_duplicates`: 是否自动跳过同模板首字段已存在的重复卡片
- `system_prompt`: 自定义系统提示词，留空则使用内置提示词
