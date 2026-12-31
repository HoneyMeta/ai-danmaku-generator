"""Quality control for written danmaku: catches the "LLM voice".

Each check returns a reason string (reject) or None. Auto-fixes (trailing
period, piled-up exclamation marks) are applied before checking."""

from __future__ import annotations

import re

from .lang import Lang, get_lang
from .util import bigrams, jaccard

_EXCL = re.compile(r"([！!]){4,}")
_Q = re.compile(r"([？?]){8,}")


def autofix(text: str, lang: str | Lang = "zh") -> str:
    t = text.strip()
    t = re.sub(r"^[-•*]\s+", "", t)
    for pattern, new in get_lang(lang).fixes:
        t = re.sub(pattern, new, t)
    t = _EXCL.sub(lambda m: m.group(1) * 3, t)
    t = _Q.sub(lambda m: m.group(1) * 6, t)
    return t.strip()


def check(text: str, slot: dict, seg_summary: str = "", lang: str | Lang = "zh") -> str | None:
    lang = get_lang(lang)
    t = text
    if not t.strip():
        return lang.t("q_empty")
    intent = slot.get("intent", "comment")
    hint = int(slot.get("len") or 10)
    limit = max(lang.limit[0], int(hint * 2.5))
    if intent in ("knowledge",):
        limit = max(limit, lang.limit[1])
    if lang.size(t) > limit:
        return lang.t("q_long", n=lang.size(t), hint=hint)
    if re.search(lang.slot_left, t):  # a meme slot template (一种很新的XX) copied as is
        return lang.t("q_slot")
    low = t.lower() if lang.words else t
    for w in lang.ai_tells:
        if w in low:
            return lang.t("q_ai", w=w)
    for w in lang.bookish:
        if w in low:
            return lang.t("q_bookish", w=w)
    for w in lang.describe_start:
        if low.startswith(w):
            return lang.t("q_describe", w=w)
    if lang.tidy(t):
        return lang.t("q_tidy")
    if seg_summary and len(t) >= 10 and intent not in ("quote", "knowledge"):
        if _alike(t, seg_summary, lang) >= 0.38:
            return lang.t("q_retell")
    return None


def _alike(a: str, b: str, lang: Lang) -> float:
    """Pairs of letters are the same in any two English sentences, so there whole words are compared."""
    units = (lambda s: set(re.findall(r"[a-z']{3,}", s.lower()))) if lang.words else bigrams
    return jaccard(units(a), units(b))


def dedupe_key(text: str, lang: str | Lang = "zh") -> str:
    return re.sub(get_lang(lang).ignored, "", text).lower()
