"""Bilibili-style XML (loadable by 弹弹play, NipaPlay, PotPlayer plugins,
Danmaku Anywhere, DanmakuFactory, danmaku2ass ...)."""

from __future__ import annotations

import random
import time
from pathlib import Path
from xml.sax.saxutils import escape

_INVALID_XML = {c for c in range(0x20) if c not in (0x9, 0xA, 0xD)}


def _clean(text: str) -> str:
    return "".join(ch for ch in text if ord(ch) not in _INVALID_XML)


def write_bili_xml(records: list[dict], path: str | Path, *, seed: int = 0, chatid: int = 0) -> Path:
    rng = random.Random(seed + 101)
    now = int(time.time())
    used_dmid: set[int] = set()
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<i>",
        "  <chatserver>chat.bilibili.com</chatserver>",
        f"  <chatid>{chatid}</chatid>",
        "  <mission>0</mission>",
        f"  <maxlimit>{max(1000, len(records))}</maxlimit>",
        "  <state>0</state>",
        "  <real_name>0</real_name>",
        "  <source>k-v</source>",
    ]
    for r in records:
        dmid = rng.randint(10**15, 10**19 - 1)
        while dmid in used_dmid:
            dmid += 1
        used_dmid.add(dmid)
        sent = now - int(rng.paretovariate(0.9) * 3600 * 6) % (86400 * 900)
        weight = min(11, 1 + int(r.get("user", {}).get("level", 3)) * 2)
        p = f"{float(r['t']):.5f},{int(r.get('mode', 1))},{int(r.get('size', 25))},{int(r.get('color', 16777215))},{sent},0,{r.get('user', {}).get('mid_hash', '00000000')},{dmid},{weight}"
        lines.append(f'  <d p="{p}">{escape(_clean(r["text"]))}</d>')
    lines.append("</i>")
    path = Path(path)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
