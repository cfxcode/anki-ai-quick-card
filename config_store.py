from __future__ import annotations

import copy
from typing import Any

ADDON_PACKAGE = __name__.split(".")[0]

DEFAULT_SYSTEM_PROMPT = """你是一个专业的 Anki 制卡与图文解析助手。请根据用户提供的文字、图片（或图文结合的说明），转换为结构化的 Anki 卡片 JSON。

【工作原则】
1. 如果用户输入（文字或截图）本身就是整理好的卡片汇总（例如包含卡片编号、模板说明、正面/背面、文字/背面额外、牌组、标签等）：
   - 请忠实、完整地按原意提取每一张卡片，不要随意改写例句、不要删减注释、不要丢弃 {{c1::...}} 填空语法。
   - 忽略末尾的“录入说明/操作建议”等非卡片正文段落。
   - 如果文本或图片中统一指定了牌组（如“牌组统一选 English”）或统一标签（如“标签统一填 口语”），应用到所有卡片。
2. 如果用户输入是截图/照片搭配简短指令（例如“把图里标出来的表达做成口语卡”“解释这张图里的生词”），或是零散的复盘记录、对话、文章、笔记素材：
   - 务必优先遵循用户的文字指令（指定范围、模板、语言风格、标签、重点等），结合图片内容提炼出清晰、适合记忆的高质量 Anki 卡片。
   - 介词、固定搭配、关键词记忆优先使用 Cloze（填空模板），在 front 中使用 {{c1::答案}}，在 back 中写简明考点解析。
   - 整句翻译、口语表达、问答概念使用 Basic（基础模板），在 front 写场景+问题/中文，在 back 第一行写地道英文/答案，第二行用“注：...”写简明用法说明。
3. 严格只输出合法 JSON，不要输出任何额外解释文字或 Markdown 之外的废话。

【输出 JSON 格式】
{
  "cards": [
    {
      "notetype": "Cloze" 或 "Basic",
      "deck": "若文本明确指定牌组则填牌组名，否则填空字符串",
      "tags": ["标签1"],
      "front": "Basic 的正面内容，或 Cloze 的带 {{c1::...}} 填空文本",
      "back": "Basic 的背面内容（多行用 \\n 分隔），或 Cloze 的背面额外说明"
    }
  ]
}"""

PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    "OpenAI 兼容 (自定义)": {
        "api_protocol": "openai",
        "base_url": "",
        "model": "",
    },
    "DeepSeek": {
        "api_protocol": "openai",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
    },
    "OpenAI": {
        "api_protocol": "openai",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
    "Google Gemini (OpenAI 兼容)": {
        "api_protocol": "openai",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-2.5-flash",
    },
    "阿里云百炼 (DashScope)": {
        "api_protocol": "openai",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
    },
    "硅基流动 (SiliconFlow)": {
        "api_protocol": "openai",
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "deepseek-ai/DeepSeek-V3",
    },
    "OpenRouter": {
        "api_protocol": "openai",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-4o-mini",
    },
    "Anthropic (Claude)": {
        "api_protocol": "anthropic",
        "base_url": "https://api.anthropic.com/v1",
        "model": "claude-sonnet-4-5",
    },
    "本地 Ollama": {
        "api_protocol": "openai",
        "base_url": "http://localhost:11434/v1",
        "model": "qwen2.5:7b",
    },
}

DEFAULT_CONFIG: dict[str, Any] = {
    "provider_preset": "OpenAI 兼容 (自定义)",
    "api_protocol": "openai",
    "base_url": "https://api.openai.com/v1",
    "api_key": "",
    "model": "gpt-4o-mini",
    "temperature": 0.2,
    "timeout": 90,
    "default_deck": "English",
    "default_tags": "口语",
    "default_mode": "auto",
    "skip_duplicates": True,
    "system_prompt": "",
}


def get_config() -> dict[str, Any]:
    from aqt import mw

    merged = copy.deepcopy(DEFAULT_CONFIG)
    if mw is not None:
        raw = mw.addonManager.getConfig(ADDON_PACKAGE)
        if isinstance(raw, dict):
            merged.update(raw)
    return merged


def save_config(cfg: dict[str, Any]) -> None:
    from aqt import mw

    merged = copy.deepcopy(DEFAULT_CONFIG)
    merged.update(cfg)
    if mw is not None:
        mw.addonManager.writeConfig(ADDON_PACKAGE, merged)


def get_effective_system_prompt(cfg: dict[str, Any]) -> str:
    custom = str(cfg.get("system_prompt") or "").strip()
    return custom if custom else DEFAULT_SYSTEM_PROMPT
