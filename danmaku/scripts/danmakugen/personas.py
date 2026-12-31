"""Audience personas: who is typing, how they talk, what they react to."""

from __future__ import annotations

import json
import random
from functools import lru_cache

from .lang import Lang, get_lang
from .util import data_path

INTENTS = ["laugh", "emotion", "hype", "question", "quote", "meta", "reply", "comment", "roast", "knowledge", "meme", "ship", "prophecy"]


@lru_cache(maxsize=None)
def load_personas(lang: str | Lang = "zh") -> dict:
    lang = get_lang(lang)
    data = json.loads(data_path(lang.folder + "personas.json").read_text(encoding="utf-8"))
    data["by_id"] = {p["id"]: p for p in data["personas"]}
    data["circle_boost"] = {lang.circle_id(c): boost for c, boost in data.get("circle_boost", {}).items()}
    return data


def persona_weights(kind: str, circles: list[str], mix: dict[str, float] | None = None, meta: dict | None = None,
                    lang: str | Lang = "zh") -> dict[str, float]:
    data = load_personas(lang)
    w = {p["id"]: float(p.get("weight", 1.0)) for p in data["personas"]}
    for c in circles:
        for pid, m in data.get("circle_boost", {}).get(c, {}).items():
            if pid in w:
                w[pid] *= m
    for pid, m in data.get("kind_boost", {}).get(kind, {}).items():
        if pid in w:
            w[pid] *= m
    meta = meta or {}
    # the work decides who shows up: no 原著党 without an original, few CP fans without romance
    if meta.get("source_material") == "" and "source_fan" in w:
        w["source_fan"] *= 0.15
    if meta.get("romance") is False and "shipper" in w:
        w["shipper"] *= 0.35
    if mix:
        for pid, m in mix.items():
            if pid in w:
                w[pid] = max(0.0, float(m))
    return w


def get(pid: str, lang: str | Lang = "zh") -> dict:
    return load_personas(lang)["by_id"][pid]


def describe(pid: str, lang: str | Lang = "zh") -> str:
    p = get(pid, lang)
    return get_lang(lang).t("f_persona", name=p["name"], voice=p["voice"])


def sample_len(rng: random.Random, pid: str, intent: str, lang: str | Lang = "zh") -> int:
    lang = get_lang(lang)
    lo, hi = get(pid, lang).get("len", [3, 16])
    if intent in ("laugh", "question", "emotion", "meta"):
        hi = min(hi, lang.short_max)
    if intent == "knowledge":
        lo = max(lo, lang.knowledge_min)
    # skew toward the short end like real danmaku
    x = rng.random() ** 1.6
    return int(round(lo + (hi - lo) * x))
