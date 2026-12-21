"""Bilibili-style XML (loadable by 弹弹play, NipaPlay, PotPlayer plugins,
Danmaku Anywhere, DanmakuFactory, danmaku2ass ...).

Real comments from a gap-fill (`source == "existing"`) are written back with
their original `p` attribute untouched. Generated comments get a user hash
starting with GENERATED_HASH_PREFIX, so a site owner can find and remove them."""

from __future__ import annotations

import random
import time
import zlib
from pathlib import Path
from xml.sax.saxutils import escape

from ..existing import generated_hash, is_existing

_INVALID_XML = {c for c in range(0x20) if c not in (0x9, 0xA, 0xD)}


def _clean(text: str) -> str:
    return "".join(ch for ch in text if ord(ch) not in _INVALID_XML)


def _attr(p: str) -> str:
    return escape(p, {'"': "&quot;"})


def write_bili_xml(records: list[dict], path: str | Path, *, seed: int = 0, chatid: int | str = 0, now: int | None = None) -> Path:
    """`now`: the reference time for invented send timestamps (default: the
    current time). Pass the newest real send time to keep the output reproducible."""
    rng = random.Random(seed + 101)
    now = int(now) if now is not None else int(time.time())
    used_dmid: set[int] = set()
    for r in records:  # never reuse a real comment's id
        if is_existing(r) and r.get("p"):
            f = str(r["p"]).split(",")
            if len(f) > 7 and f[7].strip().isdigit():
                used_dmid.add(int(f[7]))
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<i>",
        "  <chatserver>chat.bilibili.com</chatserver>",
        f"  <chatid>{escape(str(chatid))}</chatid>",
        "  <mission>0</mission>",
        f"  <maxlimit>{max(1000, len(records))}</maxlimit>",
        "  <state>0</state>",
        "  <real_name>0</real_name>",
        "  <source>k-v</source>",
    ]
    for r in records:
        text = escape(_clean(str(r["text"])))
        if is_existing(r) and r.get("p"):
            lines.append(f'  <d p="{_attr(str(r["p"]))}">{text}</d>')
            continue
        dmid = rng.randint(10**15, 10**19 - 1)
        while dmid in used_dmid:
            dmid += 1
        used_dmid.add(dmid)
        sent = now - int(rng.paretovariate(0.9) * 3600 * 6) % (86400 * 900)
        user = r.get("user") or {}
        level = user.get("level")
        weight = min(11, 1 + int(level if level is not None else 3) * 2)
        if is_existing(r):  # a real comment from JSON / JSONL: its own hash, or one made from its author
            uhash = str(user.get("mid_hash") or f"{zlib.crc32(str(user.get('name') or '').encode()) & 0xFFFFFFFF:x}")
        else:
            uhash = generated_hash(user.get("mid_hash"))
        p = f"{float(r['t']):.5f},{int(r.get('mode', 1))},{int(r.get('size', 25))},{int(r.get('color', 16777215))},{sent},0,{uhash},{dmid},{weight}"
        lines.append(f'  <d p="{_attr(p)}">{text}</d>')
    lines.append("</i>")
    path = Path(path)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
