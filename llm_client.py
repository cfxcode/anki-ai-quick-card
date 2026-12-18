from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import requests

from .config_store import get_effective_system_prompt
from .history_log import append_log


@dataclass
class ImageAttachment:
    name: str
    mime_type: str  # e.g. "image/png" or "image/jpeg"
    data: bytes

    def to_base64(self) -> str:
        return base64.b64encode(self.data).decode("ascii")


@dataclass
class CardDraft:
    notetype: str = "Basic"  # "Basic" or "Cloze"
    deck: str = ""
    tags: list[str] = field(default_factory=list)
    front: str = ""
    back: str = ""
    selected: bool = True


class LLMError(RuntimeError):
    pass


_TAG_SPLIT_RE = re.compile(r"[\s,，、;；]+")
_VISION_HINT_RE = re.compile(r"(vision|[-_]vl\b|omni|multimodal|gpt-4o|gpt-4\.1|gpt-5|gemini|claude-3|claude-4|claude-sonnet|claude-opus|claude-haiku|glm-4v|step-1v|yi-vision)", re.IGNORECASE)
_TEXT_ONLY_MODEL_RE = re.compile(
    r"(deepseek-(chat|flash|reasoner|coder|v\d|r\d)|gpt-3\.5|o1-mini|o3-mini|"
    r"qwen-(plus|turbo|max|long)|qwq|qwen2\.5|qwen3|moonshot-v1|doubao-lite|doubao-pro)",
    re.IGNORECASE,
)


def is_known_text_only_model(model: str) -> bool:
    name = (model or "").strip()
    if not name:
        return False
    if _VISION_HINT_RE.search(name):
        return False
    return bool(_TEXT_ONLY_MODEL_RE.search(name))


def normalize_endpoint(base_url: str, protocol: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    if not url:
        raise LLMError("请先在「模型设置」中填写 Base URL。")

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise LLMError(f"Base URL 格式不正确：{url}（必须以 http:// 或 https:// 开头）")

    path = (parsed.path or "").rstrip("/")
    if protocol == "anthropic":
        if path.endswith("/messages"):
            return url
        if not path:
            return f"{url}/v1/messages"
        return f"{url}/messages"

    # Default: OpenAI-compatible chat completions
    if path.endswith("/chat/completions"):
        return url
    if not path:
        return f"{url}/v1/chat/completions"
    return f"{url}/chat/completions"


def _build_mode_instruction(
    mode: str,
    target_deck: str,
    extra_tags: list[str],
    has_images: bool,
) -> str:
    mode_map = {
        "auto": "模式：自动判断。如果内容（文字或图片）已是整理好的卡片列表，请原样忠实提取；如果是零散学习素材或截图+指令，请结合要求提炼高质量卡片。",
        "parse": "模式：仅忠实解析。请严格忠实还原文本或图片中列出的卡片内容，不要改写句子、不要增删注释。",
        "generate": "模式：从素材提炼。请结合文字说明与图片内容，主动提炼核心表达/知识点，生成适合记忆的高质量 Anki 卡片。",
    }
    lines = [mode_map.get(mode, mode_map["auto"])]
    if has_images:
        lines.append("本次输入包含图片，请仔细识别图片中的文字与上下文，并严格按照用户的文字说明处理。")
    if target_deck:
        lines.append(f"默认目标牌组：{target_deck}（除非内容明确指定了其他牌组）。")
    if extra_tags:
        lines.append(f"参考标签：{', '.join(extra_tags)}。")
    lines.append('请严格仅输出 JSON，格式为 {"cards": [...]}。')
    return "\n".join(lines)


def _build_user_message_content(
    protocol: str,
    text: str,
    images: list[ImageAttachment] | None,
) -> str | list[dict[str, Any]]:
    if not images:
        return text

    if protocol == "anthropic":
        blocks: list[dict[str, Any]] = []
        for img in images:
            blocks.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": img.mime_type,
                        "data": img.to_base64(),
                    },
                }
            )
        blocks.append({"type": "text", "text": text})
        return blocks

    # OpenAI-compatible multimodal content array
    blocks = [{"type": "text", "text": text}]
    for img in images:
        blocks.append(
            {
                "type": "image_url",
                "image_url": {
                    "url": f"data:{img.mime_type};base64,{img.to_base64()}",
                },
            }
        )
    return blocks


def _call_chat_llm(
    cfg: dict[str, Any],
    system_prompt: str,
    user_text: str,
    *,
    images: list[ImageAttachment] | None = None,
    max_tokens: int | None = None,
) -> str:
    protocol = str(cfg.get("api_protocol") or "openai").strip().lower()
    base_url = str(cfg.get("base_url") or "").strip()
    api_key = str(cfg.get("api_key") or "").strip()
    model = str(cfg.get("model") or "").strip()
    temperature = float(cfg.get("temperature", 0.2))
    timeout = int(cfg.get("timeout", 90))

    if not model:
        raise LLMError("请先在「模型设置」中填写模型名称（Model）。")

    endpoint = normalize_endpoint(base_url, protocol)

    is_local = any(h in endpoint for h in ("localhost", "127.0.0.1", "0.0.0.0"))
    if not api_key and not is_local:
        raise LLMError("请先在「模型设置」中填写 API Key。")

    user_content = _build_user_message_content(protocol, user_text, images)

    headers: dict[str, str] = {"Content-Type": "application/json"}
    if protocol == "anthropic":
        if api_key:
            headers["x-api-key"] = api_key
        headers["anthropic-version"] = "2023-06-01"
        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens or 4096,
            "temperature": temperature,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_content}],
        }
    else:
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

    try:
        resp = requests.post(endpoint, headers=headers, json=payload, timeout=timeout)
    except requests.exceptions.Timeout as exc:
        raise LLMError(f"请求超时（超过 {timeout} 秒），可尝试在设置中调大超时时间或检查网络代理。") from exc
    except requests.exceptions.ConnectionError as exc:
        raise LLMError(f"无法连接到模型接口：{endpoint}\n详情：{exc}") from exc
    except requests.exceptions.RequestException as exc:
        raise LLMError(f"网络请求失败：{exc}") from exc

    if resp.status_code >= 400:
        detail = resp.text.strip()
        try:
            err_json = resp.json()
            if isinstance(err_json, dict):
                err_obj = err_json.get("error")
                if isinstance(err_obj, dict) and err_obj.get("message"):
                    detail = str(err_obj["message"])
                elif err_obj:
                    detail = str(err_obj)
        except Exception:
            pass
        hint = ""
        if images:
            hint = "\n\n提示：本次请求附带了图片，请确认所配置模型支持视觉/多模态输入（如 gemini-2.5-flash、gpt-4o、claude-sonnet、qwen-vl 等）。"
        raise LLMError(f"模型接口返回错误 (HTTP {resp.status_code})：\n{detail[:600]}{hint}")

    try:
        data = resp.json()
    except Exception as exc:
        raise LLMError(f"接口返回的不是有效 JSON：{resp.text[:400]}") from exc

    text = _extract_text_from_response(data, protocol)
    if not text.strip():
        raise LLMError("模型返回内容为空，请检查模型配置或重试。")
    return text


def _extract_text_from_response(data: dict[str, Any], protocol: str) -> str:
    if protocol == "anthropic":
        content = data.get("content")
        if isinstance(content, list):
            parts = []
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    parts.append(str(block.get("text") or ""))
            return "\n".join(parts)
        return str(content or "")

    choices = data.get("choices")
    if isinstance(choices, list) and choices:
        msg = choices[0].get("message") if isinstance(choices[0], dict) else None
        if isinstance(msg, dict):
            content = msg.get("content")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                parts = []
                for item in content:
                    if isinstance(item, dict) and item.get("text"):
                        parts.append(str(item["text"]))
                return "\n".join(parts)
    raise LLMError(f"无法从响应中解析文本内容：{json.dumps(data, ensure_ascii=False)[:400]}")


def _strip_thinking_and_fences(raw: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL | re.IGNORECASE).strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, flags=re.IGNORECASE)
    if fence:
        return fence.group(1).strip()
    return cleaned


def parse_cards_from_llm_output(raw_text: str) -> list[CardDraft]:
    cleaned = _strip_thinking_and_fences(raw_text)
    parsed_obj: Any = None

    candidates = [cleaned]
    obj_start, obj_end = cleaned.find("{"), cleaned.rfind("}")
    if obj_start != -1 and obj_end > obj_start:
        candidates.append(cleaned[obj_start : obj_end + 1])
    arr_start, arr_end = cleaned.find("["), cleaned.rfind("]")
    if arr_start != -1 and arr_end > arr_start:
        candidates.append(cleaned[arr_start : arr_end + 1])

    last_err: Exception | None = None
    for cand in candidates:
        try:
            parsed_obj = json.loads(cand)
            break
        except Exception as exc:
            last_err = exc

    if parsed_obj is None:
        raise LLMError(
            f"无法解析模型返回的 JSON：{last_err}\n\n模型原始返回：\n{raw_text[:800]}"
        )

    if isinstance(parsed_obj, dict):
        items = parsed_obj.get("cards")
        if items is None:
            if "front" in parsed_obj or "text" in parsed_obj:
                items = [parsed_obj]
            else:
                raise LLMError(f"JSON 中缺少 cards 数组。\n原始返回：\n{raw_text[:600]}")
    elif isinstance(parsed_obj, list):
        items = parsed_obj
    else:
        raise LLMError(f"无法识别的 JSON 结构。\n原始返回：\n{raw_text[:600]}")

    drafts: list[CardDraft] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        front = str(item.get("front") or item.get("text") or item.get("question") or "").strip()
        back = str(item.get("back") or item.get("back_extra") or item.get("extra") or item.get("answer") or "").strip()
        if not front:
            continue

        raw_nt = str(item.get("notetype") or item.get("type") or item.get("model") or "").strip().lower()
        if "cloze" in raw_nt or "填空" in raw_nt or "{{c" in front:
            notetype = "Cloze"
        else:
            notetype = "Basic"

        deck = str(item.get("deck") or "").strip()

        raw_tags = item.get("tags") or []
        tags: list[str] = []
        if isinstance(raw_tags, str):
            for piece in _TAG_SPLIT_RE.split(raw_tags.strip()):
                if piece and piece not in tags:
                    tags.append(piece)
        elif isinstance(raw_tags, list):
            for t in raw_tags:
                for piece in _TAG_SPLIT_RE.split(str(t).strip()):
                    if piece and piece not in tags:
                        tags.append(piece)

        drafts.append(
            CardDraft(
                notetype=notetype,
                deck=deck,
                tags=tags,
                front=front,
                back=back,
                selected=True,
            )
        )

    return drafts


def generate_cards(
    cfg: dict[str, Any],
    user_text: str,
    *,
    images: list[ImageAttachment] | None = None,
    mode: str = "auto",
    target_deck: str = "",
    extra_tags: list[str] | None = None,
) -> list[CardDraft]:
    text = (user_text or "").strip()
    imgs = images or []
    if not text and not imgs:
        raise LLMError("请先输入文字或粘贴/添加至少一张图片。")

    model = str(cfg.get("model") or "").strip()
    if imgs and is_known_text_only_model(model):
        raise LLMError(
            f"当前配置的模型「{model}」为纯文本模型，不支持图片/视觉输入。\n\n"
            "请先点击右上角「⚙️ 模型设置」切换为支持视觉的多模态模型（如 gemini-2.5-flash、gpt-4o-mini、claude-sonnet、qwen-vl-plus 等），"
            "或移除图片后仅用文字制卡。"
        )

    sys_prompt = get_effective_system_prompt(cfg)
    mode_hint = _build_mode_instruction(mode, target_deck, extra_tags or [], bool(imgs))
    if text:
        full_user = f"{mode_hint}\n\n---\n用户文字说明 / 内容：\n{text}"
    else:
        full_user = f"{mode_hint}\n\n---\n请根据附带的图片内容识别并生成 Anki 卡片。"

    log_base = {
        "model": model,
        "protocol": str(cfg.get("api_protocol") or "openai"),
        "mode": mode,
        "target_deck": target_deck,
        "extra_tags": list(extra_tags or []),
        "image_count": len(imgs),
        "image_names": [im.name for im in imgs],
        "user_text": text,
    }

    raw = ""
    try:
        raw = _call_chat_llm(cfg, sys_prompt, full_user, images=imgs)
        drafts = parse_cards_from_llm_output(raw)
    except Exception as exc:
        append_log(
            {
                **log_base,
                "status": "error",
                "raw_response": raw,
                "cards": [],
                "error": str(exc),
            }
        )
        raise

    append_log(
        {
            **log_base,
            "status": "ok" if drafts else "empty",
            "raw_response": raw,
            "cards": [
                {
                    "notetype": d.notetype,
                    "deck": d.deck,
                    "tags": d.tags,
                    "front": d.front,
                    "back": d.back,
                }
                for d in drafts
            ],
            "error": "",
        }
    )
    return drafts


def test_connection(cfg: dict[str, Any]) -> str:
    reply = _call_chat_llm(
        cfg,
        "You are a helpful assistant.",
        "Reply with exactly: OK",
        max_tokens=32,
    )
    return reply.strip()[:120]
