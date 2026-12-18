from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass, field
from typing import Any

from .llm_client import CardDraft, ImageAttachment

# Match valid Anki cloze deletions such as {{c1::answer}} or {{c2::answer::hint}}
CLOZE_SYNTAX_RE = re.compile(r"\{\{c[1-9]\d*::(.+?)\}\}", re.DOTALL)
# Split tags by whitespace (including full-width spaces), commas, Chinese enumeration comma, semicolons
TAG_SPLIT_RE = re.compile(r"[\s,，、;；]+")


@dataclass
class ImportSummary:
    added: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    added_indices: list[int] = field(default_factory=list)


def split_and_clean_tags(raw: str | list[Any] | None) -> list[str]:
    """Split, sanitize, and deduplicate tag strings while preserving order."""
    if not raw:
        return []
    sources = [raw] if isinstance(raw, str) else list(raw)
    cleaned: list[str] = []
    for item in sources:
        for piece in TAG_SPLIT_RE.split(str(item or "").strip()):
            tag = piece.strip()
            if tag and tag not in cleaned:
                cleaned.append(tag)
    return cleaned


def has_valid_cloze(text: str) -> bool:
    return bool(CLOZE_SYNTAX_RE.search(text or ""))


def has_unhinted_cloze(text: str) -> bool:
    """Return True if any {{cN::...}} deletion in text lacks a non-empty ::hint."""
    matches = CLOZE_SYNTAX_RE.findall(text or "")
    if not matches:
        return False
    for body in matches:
        if "::" not in body:
            return True
        _, hint = body.split("::", 1)
        if not hint.strip():
            return True
    return False


def text_to_anki_html(text: str) -> str:
    """Convert plain multi-line text to Anki HTML while keeping quotes clean."""
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    escaped = html.escape(normalized, quote=False)
    return escaped.replace("\n", "<br>")


def _strip_tags(val: str) -> str:
    s = re.sub(r"<br\s*/?>", "\n", val, flags=re.IGNORECASE)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


def resolve_notetype(col: Any, kind: str) -> dict[str, Any]:
    """Find Basic or Cloze notetype by name first, then fallback by Anki notetype type."""
    want_cloze = kind.strip().lower() == "cloze"
    preferred_names = (
        ["Cloze", "填空题", "填空"] if want_cloze else ["Basic", "问答题", "基础"]
    )
    for name in preferred_names:
        nt = col.models.by_name(name)
        if nt is not None:
            return nt

    all_models = col.models.all()
    for name in preferred_names:
        low = name.lower()
        for nt in all_models:
            if str(nt.get("name", "")).lower() == low:
                return nt

    target_type = 1 if want_cloze else 0
    for nt in all_models:
        if nt.get("type") == target_type and len(nt.get("flds", [])) >= 2:
            return nt

    raise RuntimeError(f"未在当前 Anki 集合中找到可用的 {kind} 模板。")


def _existing_first_fields(col: Any, ntid: int) -> set[str]:
    result: set[str] = set()
    for (flds,) in col.db.all("SELECT flds FROM notes WHERE mid = ?", ntid):
        first = flds.split("\x1f")[0]
        result.add(first.strip())
        result.add(_strip_tags(first))
    return result


def _save_images_to_media(col: Any, images: list[ImageAttachment]) -> list[str]:
    saved_names: list[str] = []
    for img in images:
        ext = "jpg" if img.mime_type == "image/jpeg" else "png"
        digest = hashlib.sha1(img.data).hexdigest()[:12]
        desired = f"ai_quick_card_{digest}.{ext}"
        actual = col.media.write_data(desired, img.data)
        saved_names.append(actual)
    return saved_names


def import_cards_to_collection(
    col: Any,
    drafts: list[CardDraft],
    *,
    default_deck: str = "English",
    override_deck: str | None = None,
    extra_tags: list[str] | None = None,
    skip_duplicates: bool = True,
    attach_images: list[ImageAttachment] | None = None,
) -> ImportSummary:
    summary = ImportSummary()
    extra = split_and_clean_tags(extra_tags)
    dup_cache: dict[int, set[str]] = {}

    media_html = ""
    if attach_images:
        saved = _save_images_to_media(col, attach_images)
        if saved:
            media_html = "<br>" + "<br>".join(f'<img src="{html.escape(fn)}">' for fn in saved)

    for idx0, draft in enumerate(drafts):
        idx = idx0 + 1
        if not draft.selected:
            continue

        front_plain = (draft.front or "").strip()
        back_plain = (draft.back or "").strip()
        if not front_plain:
            summary.errors.append(f"第 {idx} 张卡片正面为空，已跳过。")
            continue

        try:
            nt = resolve_notetype(col, draft.notetype)
        except Exception as exc:
            summary.errors.append(f"第 {idx} 张卡片模板匹配失败：{exc}")
            continue

        is_cloze = int(nt.get("type", 0)) == 1 or draft.notetype.strip().lower() == "cloze"
        if is_cloze and not has_valid_cloze(front_plain):
            summary.errors.append(
                f"第 {idx} 张卡片模板为 Cloze，但「文字」中缺少有效的填空标记（如 {{{{c1::答案}}}}），已拦截未写入。"
            )
            continue

        ntid = int(nt["id"])
        flds = nt.get("flds", [])
        if len(flds) < 2:
            summary.errors.append(f"第 {idx} 张卡片模板 {nt.get('name')} 字段不足 2 个。")
            continue

        front_html = text_to_anki_html(front_plain)
        back_html = text_to_anki_html(back_plain) + media_html

        if skip_duplicates:
            if ntid not in dup_cache:
                dup_cache[ntid] = _existing_first_fields(col, ntid)
            if front_html in dup_cache[ntid] or front_plain in dup_cache[ntid]:
                summary.skipped += 1
                continue

        # Per-card deck (parsed from text or edited by user) takes precedence;
        # fall back to override_deck / default_deck when blank.
        deck_name = (draft.deck or override_deck or default_deck or "Default").strip()
        did = col.decks.id(deck_name)

        try:
            note = col.new_note(nt)
            note[flds[0]["name"]] = front_html
            note[flds[1]["name"]] = back_html
            note.tags = split_and_clean_tags(list(draft.tags) + extra)

            col.add_note(note, did)
            if skip_duplicates and ntid in dup_cache:
                dup_cache[ntid].add(front_html)
                dup_cache[ntid].add(front_plain)
            summary.added += 1
            summary.added_indices.append(idx0)
        except Exception as exc:
            summary.errors.append(f"第 {idx} 张卡片添加失败：{exc}")

    return summary
