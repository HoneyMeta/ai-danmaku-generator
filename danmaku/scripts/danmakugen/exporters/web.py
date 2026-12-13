"""JSON for web danmaku players: ArtPlayer (artplayer-plugin-danmuku),
DPlayer (API v3 response shape) and a plain array for your own front end."""

from __future__ import annotations

import json
from pathlib import Path


def _hex(color: int) -> str:
    return f"#{int(color) & 0xFFFFFF:06X}"


def write_artplayer(records: list[dict], path: str | Path) -> Path:
    mode_map = {1: 0, 5: 1, 4: 2}
    data = [{"text": r["text"], "time": round(float(r["t"]), 3), "color": _hex(r.get("color", 0xFFFFFF)),
             "mode": mode_map.get(int(r.get("mode", 1)), 0), "border": False} for r in records]
    path = Path(path)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def write_dplayer(records: list[dict], path: str | Path) -> Path:
    type_map = {1: 0, 5: 1, 4: 2}
    data = [[round(float(r["t"]), 3), type_map.get(int(r.get("mode", 1)), 0), int(r.get("color", 0xFFFFFF)), r["user"]["name"], r["text"]] for r in records]
    path = Path(path)
    path.write_text(json.dumps({"code": 0, "data": data}, ensure_ascii=False), encoding="utf-8")
    return path


def write_plain(records: list[dict], path: str | Path) -> Path:
    data = [{"time": r["t"], "text": r["text"], "color": _hex(r.get("color", 0xFFFFFF)), "mode": r.get("mode", 1),
             "size": r.get("size", 25), "author": r["user"]["name"], "level": r["user"]["level"]} for r in records]
    path = Path(path)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return path
