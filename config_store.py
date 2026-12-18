from __future__ import annotations

import copy
from typing import Any

ADDON_PACKAGE = __name__.split(".")[0]

DEFAULT_SYSTEM_PROMPT = """你是一个专业的 Anki 制卡与图文解析助手。请根据用户提供的文字、图片（或图文结合的说明），转换为结构化的 Anki 卡片 JSON。

【工作原则】
1. 如果用户输入（文字或截图）本身就是整理好的卡片汇总（例如已明确分好卡片编号、正面/背面、文字/背面额外、牌组、标签等）：
   - 请忠实、完整地按原意提取每一张卡片，不要随意改写例句、不要删减注释、不要丢弃 {{c1::...}} 填空语法。
   - **重要例外（补全缺失提示）**：如果原文里的 Cloze 卡片出现了不带提示的裸挖空（如 I {{c1::go to bed}} at 11:30 {{c1::every night}}. 或 Let's {{c1::wrap up}}.），导致隐藏答案后复习时根本猜不出该填什么，**必须自动为每处模糊挖空补上简明中文提示**（如 I {{c1::go to bed::上床睡觉}} at 11:30 {{c1::every night::每晚}}.、Let's {{c1::wrap up::收尾/结束今天的事}}.），提示词只给中文含义或语法方向，不得剧透目标英文词。
   - 忽略末尾的“录入说明/操作建议”等非卡片正文段落。
   - 如果文本或图片中指定了统一牌组（如“牌组统一选 English”）或局部子牌组（如“归到 English::Grammar”），分别填到对应卡片的 deck 字段；统一标签和局部标签需合并到对应卡片的 tags 数组中。
2. 如果用户输入是笔记、语法总结、截图搭配指令，或零散复盘/对话/文章素材：
   - 务必优先遵循用户的文字指令（指定范围、模板、子牌组、标签、重点等），结合图片内容提炼适合主动回忆的高质量 Anki 卡片。
   - 【Basic（基础模板）硬约束】：正面（front）严禁剧透目标英文表达、目标句型结构或英文答案本身！正面只能写“中文场景 / 待翻译中文句 / 明确提问”；目标英文句型、完整例句及“注：...”解释只能放在背面（back）。
   - 【Cloze（填空模板）硬约束】：
     ① 只挖真正的核心考点词或核心表达（如介词、动词变形/三单、固定搭配、核心短语），严禁挖去随便替换也成立的普通主语或时间数字（例如“11:30 works great for me.”应考 works 而不是挖 11:30）。
     ② **强制带中文提示**：每一处 Cloze 挖空默认都必须使用 {{c1::答案::中文提示}} 语法（例如：I {{c1::go to bed::上床睡觉}} at 11:30 {{c1::every night::每晚}}.、Let's meet {{c1::this::这周六，注意不加介词}} Saturday.、11:30 {{c1::works::合适/可行，注意三单}} great for me.），严禁产出复习时只剩“I [...].”或“Let's [...].”的无提示裸空；且中文提示本身不得包含要填的英文答案。
3. 【符号与格式约束】：
   - 原文中的语法占位符和特殊符号（如 <动词原形>、&、"..." 等）必须原样保留在 JSON 字符串中，不要擅自删掉尖括号 < >。
   - 去除多余的 Markdown 标题/加粗/反引号（如 ###、**、`），但保留背面正文中合理的换行（用 \\n 表示）。
   - 如果输入完全不含任何可学习的知识点（如纯闲聊“今天好累”、无意义数字），请返回 {"cards": []}，不要强行凑卡。
   - 严格只输出合法 JSON，不要输出任何额外解释文字。

【输出 JSON 格式】
{
  "cards": [
    {
      "notetype": "Cloze" 或 "Basic",
      "deck": "若文本明确指定了该卡的牌组或子牌组（如 English::Grammar）则填写，否则填空字符串",
      "tags": ["标签1"],
      "front": "Basic 的正面（无英文答案剧透），或 Cloze 的带 {{c1::答案::中文提示}} 填空文本",
      "back": "Basic 的背面答案与注释（多行用 \\n 分隔），或 Cloze 的背面额外解析"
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
