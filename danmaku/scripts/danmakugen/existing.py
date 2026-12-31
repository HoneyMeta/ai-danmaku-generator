"""Real danmaku a work already has (补弹幕 / gap-fill).

Reads Bilibili XML, this tool's JSONL and ArtPlayer / DPlayer JSON into one
record shape. A real comment keeps what it came with (the XML `p` attribute
verbatim) so a merged export can write it back unchanged. Kept comments get
stable ids e00001, e00002 … in time order, so generated replies can point
at them. No ASS input: it is lossy and full of effect tags."""

from __future__ import annotations

import html
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .lang import Lang, get_lang
from .util import DanmakuError, parse_jsonl_text

EXISTING = "existing"
GENERATED_SOURCES = {"llm", "rule", "rule-fallback", "generated"}
# Generated viewers' user hash starts with this. Real Bilibili hashes are hex,
# so a site owner can find (and remove) generated comments by this prefix.
GENERATED_HASH_PREFIX = "aidm"
SKIP_MODES = {7, 8, 9}  # positioned / code / BAS danmaku: effects, not plain comments
WHITE = 0xFFFFFF

_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_XML_DECL = re.compile(r"^\s*<\?xml[^>]*\?>")
_D_TAG = re.compile(r"<d\b([^>]*?)(?:/>|>(.*?)</d\s*>)", re.S)
_P_ATTR = re.compile(r"\bp\s*=\s*(\"([^\"]*)\"|'([^']*)')")


# ------------------------------------------------------------------ reading

def _decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def clean_text(text: str) -> str:
    """Control characters break XML / ASS and the fill packs: drop them."""
    return _CTRL.sub("", str(text))


def _color(v) -> int:
    if isinstance(v, bool):
        return WHITE
    if isinstance(v, (int, float)):
        return int(v) & 0xFFFFFF
    s = str(v or "").strip()
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        try:
            return int(h[:6], 16)
        except ValueError:
            return WHITE
    try:
        return int(float(s)) & 0xFFFFFF
    except ValueError:
        return WHITE


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _bili_mode(mode: int) -> int:
    """1/2/3/6 scroll (different directions), 4 bottom, 5 top → 1 / 4 / 5."""
    return mode if mode in (4, 5) else 1


def parse_file(path: str | Path) -> tuple[list[dict], dict]:
    """Records in file order (not range-checked yet) and what was skipped."""
    p = Path(path)
    if not p.is_file():
        raise DanmakuError(f"找不到已有弹幕文件：{p}")
    text = _decode(p.read_bytes()).lstrip("\ufeff")
    head = text.lstrip()[:200]
    if p.suffix.lower() in (".ass", ".ssa") or head.startswith("[Script Info]"):
        raise DanmakuError("不支持用 ASS 作已有弹幕（特效标签多，转换有损）。请用 B 站 XML、本工具的 JSONL，或 ArtPlayer / DPlayer 的 JSON")
    if head.startswith("<"):
        recs, info = parse_bili_xml(text)
    else:
        data = None
        if head.startswith("{") or head.startswith("["):
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                data = None
        recs, info = parse_json_data(data) if data is not None else parse_jsonl(text)
    info["file"] = str(p)
    return recs, info


def parse_bili_xml(text: str) -> tuple[list[dict], dict]:
    info = {"format": "bilibili-xml", "empty": 0, "advanced": 0, "bad": 0}
    body = _XML_DECL.sub("", _INVALID_XML.sub("", text.lstrip("\ufeff")), count=1)
    items: list[tuple[str | None, str]] = []
    try:
        root = ET.fromstring(body)
        items = [(d.get("p"), "".join(d.itertext())) for d in root.iter("d")]
        chatid = (root.findtext("chatid") or "").strip()
    except ET.ParseError:  # hand-edited files with a bare & or <: fall back to a tolerant scan
        chatid = ""
        for m in _D_TAG.finditer(body):
            pm = _P_ATTR.search(m.group(1) or "")
            p = html.unescape(pm.group(2) if pm.group(2) is not None else pm.group(3)) if pm else None
            items.append((p, html.unescape(m.group(2) or "")))
    if chatid:
        info["chatid"] = chatid
    out = []
    for p, txt in items:
        if not p:
            info["empty" if not clean_text(txt).strip() else "bad"] += 1  # a bare <d/> is just empty
            continue
        f = p.split(",")
        t = _num(f[0])
        try:
            mode = int(float(f[1])) if len(f) > 1 else 1
            size = int(float(f[2])) if len(f) > 2 else 25
            color = int(float(f[3])) & 0xFFFFFF if len(f) > 3 else WHITE
        except ValueError:
            info["bad"] += 1
            continue
        if t is None:
            info["bad"] += 1
            continue
        if mode in SKIP_MODES:
            info["advanced"] += 1
            continue
        txt = clean_text(txt)
        if not txt.strip():
            info["empty"] += 1
            continue
        rec = {"t": t, "text": txt, "mode": _bili_mode(mode), "size": size, "color": color, "p": p,
               "user": {"mid_hash": f[6] if len(f) > 6 else ""}}
        sent = _num(f[4]) if len(f) > 4 else None
        if sent is not None:
            rec["sent"] = int(sent)
        out.append(rec)
    return out, info


def parse_json_data(data) -> tuple[list[dict], dict]:
    if isinstance(data, dict):
        for key in ("data", "danmaku", "danmuku", "comments"):
            if isinstance(data.get(key), list):
                items = data[key]
                break
        else:
            raise DanmakuError("认不出这个 JSON 里的弹幕（支持 ArtPlayer / DPlayer / 本工具导出的 JSON 和 JSONL）")
    elif isinstance(data, list):
        items = data
    else:
        raise DanmakuError("认不出这个 JSON 里的弹幕")
    if items and all(isinstance(x, dict) and "t" in x for x in items):
        return _from_jsonl_records(items, {"format": "jsonl"})
    info = {"format": "json", "empty": 0, "advanced": 0, "bad": 0}
    out = []
    kinds = set()
    for x in items:
        if isinstance(x, list):  # DPlayer v3: [time, type, color, author, text]
            kinds.add("dplayer")
            if len(x) < 5:
                info["bad"] += 1
                continue
            rec = {"t": _num(x[0]), "text": x[4], "mode": _dplayer_mode(x[1]), "color": _color(x[2]), "author": x[3]}
        elif isinstance(x, dict) and "type" in x:  # DPlayer v2 objects
            kinds.add("dplayer")
            rec = {"t": _num(x.get("time")), "text": x.get("text"), "mode": _dplayer_mode(x.get("type")),
                   "color": _color(x.get("color", WHITE)), "author": x.get("author")}
        elif isinstance(x, dict) and ("author" in x or "size" in x or "level" in x):  # this tool's danmaku.json
            kinds.add("danmaku-json")
            try:
                m = int(x.get("mode", 1))
            except (TypeError, ValueError):
                m = 1
            if m in SKIP_MODES:
                info["advanced"] += 1
                continue
            rec = {"t": _num(x.get("time")), "text": x.get("text"), "mode": _bili_mode(m), "color": _color(x.get("color", WHITE)),
                   "size": x.get("size", 25), "author": x.get("author"), "level": x.get("level")}
        elif isinstance(x, dict):  # ArtPlayer: mode 0 scroll / 1 top / 2 bottom
            kinds.add("artplayer")
            rec = {"t": _num(x.get("time")), "text": x.get("text"), "mode": {1: 5, 2: 4}.get(_int(x.get("mode")), 1),
                   "color": _color(x.get("color", WHITE))}
        else:
            info["bad"] += 1
            continue
        if rec["t"] is None:
            info["bad"] += 1
            continue
        txt = clean_text(rec.get("text") or "")
        if not txt.strip():
            info["empty"] += 1
            continue
        size = _int(rec.get("size")) or 25
        user = {"name": clean_text(rec.get("author") or "")[:32]}
        if rec.get("level") is not None:
            user["level"] = _int(rec.get("level"))
        out.append({"t": rec["t"], "text": txt, "mode": rec["mode"], "size": size, "color": rec["color"], "user": user})
    info["format"] = "+".join(sorted(kinds)) or "json"
    return out, info


def _int(v) -> int | None:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def _dplayer_mode(v) -> int:
    if isinstance(v, str) and not v.strip().lstrip("-").isdigit():
        return {"top": 5, "bottom": 4}.get(v.strip().lower(), 1)
    return {1: 5, 2: 4}.get(_int(v), 1)


def parse_jsonl(text: str) -> tuple[list[dict], dict]:
    recs, errs = parse_jsonl_text(text)
    if not recs:
        raise DanmakuError("没从文件里读到弹幕（支持 B 站 XML、本工具的 JSONL、ArtPlayer / DPlayer 的 JSON）"
                           + (f"：{errs[0]}" if errs else ""))
    recs, info = _from_jsonl_records(recs, {"format": "jsonl"})
    info["bad"] += len(errs)
    return recs, info


def _from_jsonl_records(items: list[dict], info: dict) -> tuple[list[dict], dict]:
    info.update(empty=0, advanced=0, bad=0)
    out = []
    for x in items:
        t = _num(x.get("t", x.get("time")))
        if t is None:
            info["bad"] += 1
            continue
        mode = _int(x.get("mode", 1)) or 1
        if mode in SKIP_MODES:
            info["advanced"] += 1
            continue
        txt = clean_text(x.get("text") or "")
        if not txt.strip():
            info["empty"] += 1
            continue
        rec = {k: v for k, v in x.items() if k not in ("id", "t", "time", "text", "mode", "size", "color", "user", "source")}
        if x.get("id"):
            rec["orig_id"] = str(x["id"])
        user = x.get("user") if isinstance(x.get("user"), dict) else {}
        rec.update(t=t, text=txt, mode=_bili_mode(mode), size=_int(x.get("size")) or 25, color=_color(x.get("color", WHITE)), user=dict(user))
        if x.get("source") in GENERATED_SOURCES:  # generated in an earlier round: keep the mark
            rec["source"] = x["source"]
        out.append(rec)
    return out, info


# ------------------------------------------------------------- normalising

def load_existing(paths: list[str | Path] | str | Path, *, kind: str, span: tuple[float, float]) -> tuple[list[dict], dict]:
    """Parse, drop what lies outside the work, sort and number.

    Video: 0 ≤ t ≤ duration. Novel: t is a paragraph number. Comic: page + progress."""
    if isinstance(paths, (str, Path)):
        paths = [paths]
    span1 = float(span[1])
    collected: list[tuple[float, int, int, dict]] = []
    info: dict = {"files": [], "parsed": 0, "kept": 0, "empty": 0, "advanced": 0, "bad": 0, "outOfRange": 0}
    for fi, path in enumerate(paths):
        recs, finfo = parse_file(path)
        info["files"].append({"file": finfo["file"], "format": finfo["format"], "records": len(recs)})
        if finfo.get("chatid") and "chatid" not in info:
            info["chatid"] = finfo["chatid"]
        for k in ("empty", "advanced", "bad"):
            info[k] += finfo.get(k, 0)
        info["parsed"] += len(recs)
        for no, r in enumerate(recs):
            t = float(r["t"])
            if kind == "video":
                ok = 0.0 <= t <= span1
            elif kind == "text":
                ok = 1 <= int(t) <= int(span1) and t >= 1
                t = int(t)
            else:
                ok = 1.0 <= t < span1 + 1
            if not ok:
                info["outOfRange"] += 1
                continue
            r["t"] = round(t, 3) if kind != "text" else t
            collected.append((r["t"], fi, no, r))
    collected.sort(key=lambda x: (x[0], x[1], x[2]))
    out = []
    for i, (_t, _fi, _no, r) in enumerate(collected, 1):
        user = r.get("user") or {}
        rec = {"id": f"e{i:05d}"}
        rec.update((k, v) for k, v in r.items() if k != "id")
        rec["source"] = r.get("source") or EXISTING
        rec["user"] = {"name": str(user.get("name") or ""), "uid": user.get("uid"), "mid_hash": str(user.get("mid_hash") or ""),
                       "level": user.get("level"), "vip": bool(user.get("vip", False))}
        rec.setdefault("persona", None)
        rec.setdefault("intent", None)
        out.append(rec)
    info["kept"] = len(out)
    return out, info


def is_existing(rec: dict) -> bool:
    return rec.get("source") == EXISTING


def is_generated(rec: dict) -> bool:
    return rec.get("source") != EXISTING


def generated_hash(h: str | None) -> str:
    """A generated viewer's user hash, always with the recognisable prefix."""
    h = str(h or "")
    if h.startswith(GENERATED_HASH_PREFIX):
        return h
    return GENERATED_HASH_PREFIX + (h[-6:] if h else "000000")


def quote_for_pack(text: str, limit: int | None = None, lang: str | Lang = "zh") -> str:
    """A real comment shown inside a fill pack: one line, no control characters,
    no 「」 that could end the quote early, cut to `limit` characters (lang.pack_quote)."""
    lang = get_lang(lang)
    limit = limit or lang.pack_quote
    t = _CTRL.sub(" ", str(text))
    t = re.sub(r"\s+", " ", t).strip()
    t = t.replace(lang.t("open"), lang.t("inner")[0]).replace(lang.t("close"), lang.t("inner")[1])
    if len(t) > limit:
        t = t[:limit] + "…"
    return t


def occupancy(existing: list[dict], kind: str, n_bins: int) -> tuple[list[float], int]:
    """How many real comments sit in each planning bin (1 s / paragraph / page).

    Returns (counts, pile): `pile` = video comments at the very start (t < 0.5 s).
    Real files often stack dozens of comments at 0 s; the caller decides how
    much of that pile may count, so it can't eat the opening quota."""
    occ = [0.0] * n_bins
    pile = 0
    for r in existing:
        t = float(r["t"])
        if kind == "video":
            if t < 0.5:
                pile += 1
                continue
            i = int(t)
        else:
            i = int(t) - 1
        if 0 <= i < n_bins:
            occ[i] += 1
        elif n_bins and i >= n_bins:
            occ[-1] += 1
    return occ, pile
