"""Rule-based danmaku: the cheap, very human low-information comments
(哈哈哈 / 泪目 / ？？？ / 前排 / 复读) plus light per-user style noise."""

from __future__ import annotations

import datetime as _dt
import json
import random
import re
from functools import lru_cache

from . import personas
from .util import data_path

RULE_CAPABLE = {"laugh", "emotion", "hype", "question", "quote", "meta", "reply", "prophecy"}

_TYPO = [("的", "滴"), ("吗", "嘛"), ("没有", "木有"), ("怎么", "咋"), ("什么", "啥"), ("这样", "酱"), ("好像", "好想"), ("在", "再")]


@lru_cache(maxsize=1)
def templates() -> dict:
    return json.loads(data_path("templates.json").read_text(encoding="utf-8"))


def _weighted(rng: random.Random, items: list) -> str:
    total = sum(w for _, w in items)
    r = rng.random() * total
    for t, w in items:
        r -= w
        if r <= 0:
            return t
    return items[-1][0]


def haha(rng: random.Random) -> str:
    style = rng.random()
    n = int(3 + (rng.random() ** 1.5) * 16)
    if style < 0.78:
        return "哈" * n
    if style < 0.88:
        return "h" * max(4, n // 2)
    if style < 0.94:
        return "哈哈哈哈" + "哈" * rng.randint(0, 6) + rng.choice(["嗝", "哈哈", "？", ""])
    return "2333" + "3" * rng.randint(0, 6)


def bucket_for(slot: dict, kind: str) -> str:
    intent = slot["intent"]
    beat = slot.get("beat") or {}
    mood = beat.get("type") or slot.get("mood") or "_"
    tpl = templates().get(intent, {})
    if intent == "meta":
        pos = slot.get("position")
        if pos in ("opening", "ending"):
            return f"{pos}_text" if kind == "text" else pos
        return "_"
    if intent == "reply":
        target = slot.get("reply_intent")
        if target == "prophecy":
            return "spoiler"
        if target in ("laugh", "roast", "meme"):
            return "funny"
        return "_"
    if intent == "prophecy":
        ahead = (slot.get("ahead") or {}).get("type")
        mapping = {"touching": "touching", "sad": "touching", "scary": "scary", "funny": "funny"}
        return mapping.get(ahead or "", "_")
    if intent == "question" and mood == "twist":
        return "twist"
    if intent == "hype" and mood == "scary":
        return "scary"
    if mood in tpl:
        return mood
    seg_mood = slot.get("mood")
    if seg_mood in tpl:
        return seg_mood
    return "_"


def fill_placeholders(rng: random.Random, template: str, ctx: dict) -> str | None:
    out = template
    if "{haha}" in out:
        out = out.replace("{haha}", haha(rng))
    if "{char}" in out:
        chars = ctx.get("chars") or []
        if not chars:
            return None
        out = out.replace("{char}", rng.choice(chars))
    if "{quote}" in out:
        q = ctx.get("quote")
        if not q:
            return None
        q = re.sub(r"[。，、；：,.;:]+$", "", q.strip()) or q  # keep ！？… — “给的？！！” reads naturally
        out = out.replace("{quote}", q)
    if "{prev}" in out:
        p = ctx.get("prev")
        if not p:
            return None
        out = out.replace("{prev}", p[:10])
    out = out.replace("{year}", str(ctx.get("year") or _dt.date.today().year))
    out = out.replace("{n}", str(rng.randint(2, 9)))
    return out


def rule_text(rng: random.Random, slot: dict, ctx: dict, kind: str) -> str | None:
    intent = slot["intent"]
    tpl = templates().get(intent)
    if not tpl:
        return None
    bucket = bucket_for(slot, kind)
    items = list(tpl.get(bucket) or tpl.get("_") or [])
    if not items:
        return None
    heavy = bucket in _HEAVY or slot.get("mood") in _HEAVY
    for _ in range(8):
        t = _weighted(rng, items)
        txt = fill_placeholders(rng, t, ctx)
        if txt:
            return apply_style(rng, txt, slot.get("persona", "laugher"), intent, cute_ok=not heavy)
    # fall back to the default bucket
    if bucket != "_" and tpl.get("_"):
        for _ in range(6):
            txt = fill_placeholders(rng, _weighted(rng, tpl["_"]), ctx)
            if txt:
                return apply_style(rng, txt, slot.get("persona", "laugher"), intent, cute_ok=not heavy)
    return None


_TRAIL_PUNCT = re.compile(r"[。，,.]+$")
_HEAVY = {"angry", "scary", "gross", "tense", "sad"}
# characters people actually stretch when typing fast (啊啊啊 / 哭哭 / 冲冲冲); 是是是 or 体体 read as a bug
_STRETCHABLE = set("啊哈呜嘤草死爱冲好哭吼嗷哇呀诶欸哦噢嗯唔嘿呃啦嗷耶")


def apply_style(rng: random.Random, text: str, persona_id: str, intent: str, cute_ok: bool = True) -> str:
    try:
        style = personas.get(persona_id).get("style", {})
    except KeyError:
        style = {}
    t = _TRAIL_PUNCT.sub("", text)
    if intent in ("question",):
        return t
    if rng.random() > style.get("punct", 0.3):
        t = re.sub(r"[！!]+$", "", t) or t
    if rng.random() < style.get("exclaim", 0.1) and not re.search(r"[？?！!]$", t):
        t += rng.choice(["！", "！！", "!!!", "！！！"])
    if intent == "quote":  # a quote is copied, not restyled
        return t
    if rng.random() < style.get("repeat", 0.0) and t and t[-1] in _STRETCHABLE and len(t) <= 8:
        t += t[-1] * rng.randint(1, 3)
    if rng.random() < style.get("typo", 0.0):
        for a, b in _TYPO:
            if a in t:
                t = t.replace(a, b, 1)
                break
    if cute_ok and rng.random() < style.get("kaomoji", 0.0):  # no (*/ω＼*) after 我拳头硬了
        t += rng.choice(templates().get("kaomoji", ["QAQ"]))
    return t


def clean_llm_text(text: str) -> str:
    t = str(text or "").strip().strip('"').strip("“”").strip()
    t = re.sub(r"\s+", " ", t)
    t = _TRAIL_PUNCT.sub("", t)
    return t


def quote_fragment(rng: random.Random, paragraph: str, max_len: int = 16) -> str | None:
    """Pick a short, quotable clause from a novel paragraph."""
    def whole_clauses(text: str) -> list[str]:
        # keep a clause's own ！/？ but never cut in the middle of one
        parts = re.findall(r"[^，。！？；…!?;,‘’“”「」]+[！？!?]*", text)
        return [p.strip() for p in parts if 3 <= len(p.strip()) <= max_len]

    quoted = re.findall(r"[「“\"]([^」”\"]{2,40})[」”\"]", paragraph)
    if quoted:
        q = rng.choice(quoted)
        if len(q) <= max_len and not re.search(r"[‘’「」]", q):
            return q
        pieces = whole_clauses(q)
        if pieces:
            return rng.choice(pieces)
    clauses = whole_clauses(paragraph)
    return rng.choice(clauses) if clauses else None
