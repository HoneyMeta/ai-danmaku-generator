"""Rule-based danmaku: the cheap, very human low-information comments
(哈哈哈 / 泪目 / ？？？ / 前排 / 复读) plus light per-user style noise."""

from __future__ import annotations

import datetime as _dt
import json
import random
import re
from functools import lru_cache

from . import personas
from .lang import Lang, get_lang
from .util import data_path

RULE_CAPABLE = {"laugh", "emotion", "hype", "question", "quote", "meta", "reply", "prophecy"}


@lru_cache(maxsize=None)
def templates(lang: str | Lang = "zh") -> dict:
    return json.loads(data_path(get_lang(lang).folder + "templates.json").read_text(encoding="utf-8"))


def _weighted(rng: random.Random, items: list) -> str:
    total = sum(w for _, w in items)
    r = rng.random() * total
    for t, w in items:
        r -= w
        if r <= 0:
            return t
    return items[-1][0]


def bucket_for(slot: dict, kind: str, lang: str | Lang = "zh") -> str:
    """The list of templates for a slot. "ending_text" or "_comic" stand in for "ending" and "_" in novels and comics."""
    tpl = templates(lang).get(slot["intent"], {})
    bucket = _bucket(slot, tpl)
    own = f"{bucket.strip('_')}_{kind}"
    return own if own in tpl else bucket


def _bucket(slot: dict, tpl: dict) -> str:
    intent = slot["intent"]
    beat = slot.get("beat") or {}
    mood = beat.get("type") or slot.get("mood") or "_"
    if intent == "meta":
        pos = slot.get("position")
        return pos if pos in ("opening", "ending") else "_"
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


def _put(template: str, key: str, value: str) -> str:
    """Replace a placeholder. The laughing w of "{char}www" keeps its distance from a name in Latin letters."""
    if value[-1:].isascii() and value[-1:].isalpha():
        template = template.replace(key + "w", key + " w")
    return template.replace(key, value)


def fill_placeholders(rng: random.Random, template: str, ctx: dict, lang: str | Lang = "zh") -> str | None:
    out = template
    if "{haha}" in out:
        out = out.replace("{haha}", get_lang(lang).laugh(rng))
    if "{char}" in out:
        chars = ctx.get("chars") or []
        if not chars:
            return None
        out = _put(out, "{char}", rng.choice(chars))
    if "{quote}" in out:
        q = ctx.get("quote")
        if not q:
            return None
        q = re.sub(r"[。，、；：,.;:]+$", "", q.strip()) or q  # keep ！？… — “给的？！！” reads naturally
        out = _put(out, "{quote}", q)
    if "{prev}" in out:
        p = ctx.get("prev")
        if not p:
            return None
        out = out.replace("{prev}", p[:10])
    out = out.replace("{year}", str(ctx.get("year") or _dt.date.today().year))
    out = out.replace("{n}", str(rng.randint(2, 9)))
    return out


def rule_text(rng: random.Random, slot: dict, ctx: dict, kind: str, lang: str | Lang = "zh") -> str | None:
    intent = slot["intent"]
    tpl = templates(lang).get(intent)
    if not tpl:
        return None
    bucket = bucket_for(slot, kind, lang)
    items = list(tpl.get(bucket) or tpl.get("_") or [])
    if not items:
        return None
    heavy = bucket in _HEAVY or slot.get("mood") in _HEAVY
    faces = templates(lang).get("kaomoji_" + bucket)  # those that go with tears, where the language has them
    for _ in range(8):
        t = _weighted(rng, items)
        txt = fill_placeholders(rng, t, ctx, lang)
        if txt:
            return apply_style(rng, txt, slot.get("persona", "laugher"), intent, cute_ok=not heavy, lang=lang, faces=faces)
    # fall back to the default bucket
    if bucket != "_" and tpl.get("_"):
        for _ in range(6):
            txt = fill_placeholders(rng, _weighted(rng, tpl["_"]), ctx, lang)
            if txt:
                return apply_style(rng, txt, slot.get("persona", "laugher"), intent, cute_ok=not heavy, lang=lang, faces=faces)
    return None


_HEAVY = {"angry", "scary", "gross", "tense", "sad"}


def apply_style(rng: random.Random, text: str, persona_id: str, intent: str, cute_ok: bool = True, lang: str | Lang = "zh",
                faces: list[str] | None = None) -> str:
    lang = get_lang(lang)
    try:
        style = personas.get(persona_id, lang).get("style", {})
    except KeyError:
        style = {}
    t = re.sub(lang.trailing, "", text)
    if intent in ("question",):
        return t
    if rng.random() > style.get("punct", 0.3):
        t = re.sub(r"[！!]+$", "", t) or t
    if rng.random() < style.get("exclaim", 0.1) and not re.search(lang.final, t):
        t += rng.choice(lang.exclaim)
    if intent == "quote":  # a quote is copied, not restyled
        return t
    if rng.random() < style.get("repeat", 0.0) and len(t) <= lang.stretch_max and re.search(lang.stretch, t):
        t += t[-1] * rng.randint(1, 3)
    if rng.random() < style.get("typo", 0.0):
        for a, b in lang.typos:
            if re.search(a, t):
                t = re.sub(a, b, t, count=1)
                break
    if (cute_ok or faces) and rng.random() < style.get("kaomoji", 0.0):  # no (*/ω＼*) after 我拳头硬了
        t += rng.choice(faces or templates(lang).get("kaomoji", ["QAQ"]))
    if style.get("caps") and intent in ("laugh", "hype", "emotion") and rng.random() < style["caps"]:
        t = t.upper()
    return t


def clean_llm_text(text: str, lang: str | Lang = "zh") -> str:
    t = str(text or "").strip().strip('"').strip("“”").strip()
    t = re.sub(r"\s+", " ", t)
    return re.sub(get_lang(lang).trailing, "", t)


def quote_fragment(rng: random.Random, paragraph: str, lang: str | Lang = "zh") -> str | None:
    """Pick a short, quotable clause from a novel paragraph."""
    lang = get_lang(lang)
    shortest, longest = lang.quote_len

    def whole_clauses(text: str) -> list[str]:
        parts = re.findall(lang.clause, text)
        return [p.strip() for p in parts if shortest <= len(p.strip()) <= longest]

    quoted = re.findall(lang.quoted, paragraph)
    if quoted:
        q = rng.choice(quoted)
        if len(q) <= longest and not re.search(lang.nested, q):
            return q
        pieces = whole_clauses(q)
        if pieces:
            return rng.choice(pieces)
    clauses = whole_clauses(paragraph)
    return rng.choice(clauses) if clauses else None
