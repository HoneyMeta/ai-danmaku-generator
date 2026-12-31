"""Meme library: built-in evergreen pack + freshly collected memes with a TTL.

Fresh memes come from the assistant's web search (agent mode) or the LLM /
hot-list refresh (library mode). They are stored per work folder and in a
shared cache (~/.ai-danmaku-generator/memes.fresh.jsonl) so later runs reuse them
until they expire. Every language has files of its own (memes.fresh.en.jsonl)."""

from __future__ import annotations

import datetime as _dt
import random
import re
from functools import lru_cache
from pathlib import Path

from .personas import INTENTS
from .ingest import MOODS
from .lang import Lang, folder_lang, get_lang, store_lang
from .scenes import CIRCLES
from .util import DanmakuError, data_path, home_dir, read_jsonl, write_jsonl

FRESHNESS = ["evergreen", "aging", "dated", "fresh"]


def _today() -> _dt.date:
    return _dt.date.today()


def normalize(entry: dict, *, fresh: bool = False, today: _dt.date | None = None, lang: str | Lang = "zh") -> dict | None:
    """`lang`: the language of an entry that does not say so itself."""
    text = str(entry.get("text") or entry.get("meme") or "").strip()
    if not text:
        return None
    try:
        lang = get_lang(entry.get("lang") or lang)
    except DanmakuError:  # a meme in a language there is no danmaku for
        return None
    if not lang.fits_name(text):  # a Chinese meme in the English library
        return None
    today = today or _today()
    mid = str(entry.get("id") or "").strip() or "m-" + re.sub(r"\s+", "-", text)[:24]
    out = {
        "id": mid,
        "text": text,
        "variants": [str(v) for v in (entry.get("variants") or []) if str(v).strip()][:6],
        "meaning": str(entry.get("meaning", "")).strip(),
        "use": str(entry.get("use", "")).strip(),
        "intents": [i for i in (entry.get("intents") or []) if i in INTENTS] or ["meme"],
        "moods": [m for m in (entry.get("moods") or []) if m in MOODS],
        "circles": [c for c in map(lang.circle_id, entry.get("circles") or []) if c in CIRCLES] or ["通用"],
        "since": entry.get("since"),
        "freshness": entry.get("freshness") if entry.get("freshness") in FRESHNESS else ("fresh" if fresh else "evergreen"),
        "risk": entry.get("risk") if entry.get("risk") in ("none", "mild") else "none",
        "example": str(entry.get("example", "")).strip(),
    }
    # memes that only make sense at the start (前排) or the end (完结撒花) of a work
    if entry.get("when") in ("opening", "ending"):
        out["when"] = entry["when"]
    if fresh or out["freshness"] == "fresh":
        out["freshness"] = "fresh"
        collected = str(entry.get("collected_at") or today.isoformat())[:10]
        try:
            _dt.date.fromisoformat(collected)
        except ValueError:
            collected = today.isoformat()
        out["collected_at"] = collected
        try:
            out["ttl_days"] = max(1, int(entry.get("ttl_days", 90)))
        except (TypeError, ValueError):
            out["ttl_days"] = 90
        try:
            out["heat"] = max(1, min(5, int(entry.get("heat", 3))))
        except (TypeError, ValueError):
            out["heat"] = 3
        out["source"] = str(entry.get("source", ""))
        out["category"] = str(entry.get("category", ""))
    return store_lang(out, lang)


def is_expired(m: dict, today: _dt.date | None = None) -> bool:
    if m.get("freshness") != "fresh":
        return False
    today = today or _today()
    try:
        d = _dt.date.fromisoformat(m["collected_at"])
    except (KeyError, ValueError):
        return False
    return (today - d).days > int(m.get("ttl_days", 90))


@lru_cache(maxsize=None)
def load_evergreen(lang: str | Lang = "zh") -> tuple[dict, ...]:
    lang = get_lang(lang)
    p = data_path(lang.folder + "memes_evergreen.jsonl")
    if not p.exists():
        return tuple()
    out = []
    for e in read_jsonl(p):
        n = normalize(e, lang=lang)
        if n:
            out.append(n)
    return tuple(out)


def _fresh_file(folder: str | Path, lang: Lang) -> Path:
    return Path(folder) / ("memes.fresh.jsonl" if lang.code == "zh" else f"memes.fresh.{lang.code}.jsonl")


def cache_file(lang: str | Lang = "zh") -> Path:
    return _fresh_file(home_dir(), get_lang(lang))


def _read_fresh(path: Path, lang: Lang, today: _dt.date | None = None) -> dict[str, dict]:
    """The memes of one file by text, without the expired ones and without any of another language."""
    out: dict[str, dict] = {}
    for e in read_jsonl(path) if path.exists() else []:
        n = normalize(e, fresh=True, lang=lang)
        if n and get_lang(n.get("lang")) is lang and not is_expired(n, today):
            out[n["text"]] = n
    return out


def load_fresh(work: str | Path | None = None, include_cache: bool = True, lang: str | Lang | None = None) -> list[dict]:
    """Without `lang`: the language of the work folder."""
    lang = get_lang(lang) if lang else folder_lang(work)
    by_text = _read_fresh(cache_file(lang), lang) if include_cache else {}
    if work:
        by_text.update(_read_fresh(_fresh_file(work, lang), lang))  # the work's own file wins
    return list(by_text.values())


def load_library(work: str | Path | None = None, include_cache: bool = True, include_dated: bool = True,
                 lang: str | Lang | None = None) -> list[dict]:
    lang = get_lang(lang) if lang else folder_lang(work)
    lib = [dict(m) for m in load_evergreen(lang) if include_dated or m["freshness"] != "dated"]
    seen = {m["text"] for m in lib}
    for m in load_fresh(work, include_cache, lang):
        if m["text"] in seen:
            continue
        lib.append(m)
        seen.add(m["text"])
    return lib


def add_fresh(entries: list[dict], work: str | Path | None = None, to_cache: bool = True, lang: str | Lang | None = None) -> dict:
    """An entry that names its own "lang" goes to the files of that language, the others to those of `lang`
    (without it: the language of the work folder, or Chinese)."""
    default = get_lang(lang) if lang else folder_lang(work)
    today = _today()
    norm: dict[Lang, list[dict]] = {}
    rejected = []
    for e in entries:
        n = normalize(e, fresh=True, today=today, lang=default)
        if not n:
            rejected.append(e)
            continue
        norm.setdefault(get_lang(n.get("lang")), []).append(n)
    if not norm:
        raise DanmakuError("没有可用的热梗条目（每条至少要有 text 字段）")
    written = []
    for own, group in norm.items():
        targets: list[Path] = []
        if work:
            targets.append(_fresh_file(work, own))
        if to_cache:
            targets.append(cache_file(own))
        for target in targets:
            existing = _read_fresh(target, own, today)
            for n in group:
                existing[n["text"]] = n
            write_jsonl(target, existing.values())
            written.append(str(target))
    return {"added": sum(map(len, norm.values())), "rejected": len(rejected), "files": written}


def score(m: dict, *, mood: str | None, intent: str | None, circles: list[str], persona: str | None = None) -> float:
    s = 1.0
    if mood and mood in m["moods"]:
        s *= 3.0
    elif mood and m["moods"]:
        s *= 0.3
    if intent and intent in m["intents"]:
        s *= 2.0
    if circles:
        if "通用" in m["circles"] or set(circles) & set(m["circles"]):
            s *= 1.5
        else:
            s *= 0.35
    fr = m["freshness"]
    if fr == "fresh":  # hot, but not so hot that it shows up whatever the scene
        s *= 1.0 + 0.15 * m.get("heat", 3)
    elif fr == "aging":
        s *= 0.6
    elif fr == "dated":
        s *= 2.0 if persona == "veteran" else 0.08
    if m["risk"] == "mild":
        s *= 0.5
    return s


def pick(rng: random.Random, library: list[dict], *, mood: str | None, intent: str | None, circles: list[str],
         persona: str | None = None, avoid: set[str] | None = None, allow_fresh: bool = True,
         position: str | None = None, strict_mood: bool = False) -> dict | None:
    """strict_mood: only memes made for this mood (or for any mood) qualify."""
    cands = []
    for m in library:
        if avoid and m["id"] in avoid:
            continue
        if strict_mood and mood and m["moods"] and mood not in m["moods"]:
            continue
        if not allow_fresh and m["freshness"] == "fresh":
            continue
        if m.get("when") and m["when"] != position:
            continue
        if not position and m["intents"] == ["meta"]:  # 打卡-style memes belong to the opening / ending rush
            continue
        w = score(m, mood=mood, intent=intent, circles=circles, persona=persona)
        if w > 0.05:
            cands.append((m, w))
    if not cands:
        return None
    total = sum(w for _, w in cands)
    r = rng.random() * total
    for m, w in cands:
        r -= w
        if r <= 0:
            return m
    return cands[-1][0]


def stats(library: list[dict]) -> dict:
    out: dict = {"total": len(library), "freshness": {}, "circles": {}}
    for m in library:
        out["freshness"][m["freshness"]] = out["freshness"].get(m["freshness"], 0) + 1
        for c in m["circles"]:
            out["circles"][c] = out["circles"].get(c, 0) + 1
    return out


def search(library: list[dict], query: str, limit: int = 20) -> list[dict]:
    q = query.strip().lower()
    hits = [m for m in library if q in m["text"].lower() or q in m["meaning"].lower() or any(q in v.lower() for v in m["variants"])]
    return hits[:limit]
