"""Audience personas: who is typing, how they talk, what they react to."""

from __future__ import annotations

import json
import random
from functools import lru_cache

from .util import data_path

INTENTS = ["laugh", "emotion", "hype", "question", "quote", "meta", "reply", "comment", "roast", "knowledge", "meme", "ship", "prophecy"]

INTENT_LABELS = {
    "laugh": "笑", "emotion": "情绪", "hype": "高能/名场面", "question": "疑问", "quote": "复读台词", "meta": "打卡/观看行为",
    "reply": "回复楼上", "comment": "评论", "roast": "吐槽", "knowledge": "考据/科普", "meme": "玩梗", "ship": "嗑CP", "prophecy": "预警/伏笔",
}


@lru_cache(maxsize=1)
def load_personas() -> dict:
    data = json.loads(data_path("personas.json").read_text(encoding="utf-8"))
    data["by_id"] = {p["id"]: p for p in data["personas"]}
    return data


def persona_weights(kind: str, circles: list[str], mix: dict[str, float] | None = None, meta: dict | None = None) -> dict[str, float]:
    data = load_personas()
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


def get(pid: str) -> dict:
    return load_personas()["by_id"][pid]


def describe(pid: str) -> str:
    p = get(pid)
    return f"{p['name']}：{p['voice']}"


def sample_len(rng: random.Random, pid: str, intent: str) -> int:
    lo, hi = get(pid).get("len", [3, 16])
    if intent in ("laugh", "question", "emotion", "meta"):
        hi = min(hi, 10)
    if intent == "knowledge":
        lo = max(lo, 8)
    # skew toward the short end like real danmaku
    x = rng.random() ** 1.6
    return int(round(lo + (hi - lo) * x))
