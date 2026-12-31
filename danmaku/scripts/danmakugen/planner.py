"""Step 3 – plan: decide *when*, *who* and *what kind* of danmaku, in code.

The LLM / assistant never decides the distribution. The planner builds an
intensity curve from segment moods and beats (reaction bursts after a beat,
"前方高能" warnings before it, opening/ending rush), samples slot positions,
assigns an intent, a typist from a long-tail audience, a length, colors and
an optional meme hint. Low-information slots are filled by rules right away;
content slots are grouped into fill packs for the assistant / LLM."""

from __future__ import annotations

import bisect
import datetime as _dt
import math
import random
import re
from pathlib import Path

from . import memes as memes_mod
from . import personas, rules
from .existing import load_existing, occupancy, quote_for_pack
from .lang import Lang, folder_lang, get_lang, store_lang
from .nicknames import make_audience_member
from .subtitles import cues_between
from .util import DanmakuError, read_json, stable_seed, text_width, write_json, write_jsonl

DENSITY = {
    "video": {"sparse": 5.0, "normal": 14.0, "dense": 35.0, "flood": 90.0},  # per minute
    "text": {"sparse": 0.15, "normal": 0.4, "dense": 1.0, "flood": 2.5},  # per paragraph
    "comic": {"sparse": 3.0, "normal": 7.0, "dense": 15.0, "flood": 30.0},  # per page
}

BASE_MIX = {
    "video": {"laugh": 13, "emotion": 8, "hype": 5, "question": 5, "quote": 5, "meta": 7, "reply": 6, "comment": 20, "roast": 12, "knowledge": 5, "meme": 9, "ship": 3, "prophecy": 2},
    "text": {"laugh": 10, "emotion": 10, "hype": 3, "question": 5, "quote": 6, "meta": 5, "reply": 8, "comment": 20, "roast": 15, "knowledge": 6, "meme": 9, "ship": 5, "prophecy": 2},
    "comic": {"laugh": 12, "emotion": 9, "hype": 6, "question": 5, "quote": 4, "meta": 5, "reply": 6, "comment": 20, "roast": 13, "knowledge": 5, "meme": 10, "ship": 4, "prophecy": 2},
}

MOOD_MOD = {
    "funny": {"laugh": 4, "roast": 1.5, "meme": 1.6, "emotion": 0.4},
    "touching": {"emotion": 5, "laugh": 0.2, "roast": 0.4, "meme": 0.5},
    "sad": {"emotion": 5, "laugh": 0.15, "roast": 0.4, "meme": 0.4},
    "sweet": {"ship": 6, "emotion": 2.5, "laugh": 0.6},
    "hype": {"hype": 5, "emotion": 1.5, "laugh": 0.5},
    "epic": {"hype": 5, "emotion": 2, "laugh": 0.4},
    "climax": {"hype": 6, "emotion": 2.5, "laugh": 0.4},
    "tense": {"emotion": 3, "question": 1.5, "laugh": 0.4},
    "scary": {"emotion": 4, "question": 1.3, "hype": 1.5, "laugh": 0.3},
    "twist": {"question": 5, "roast": 1.8, "knowledge": 1.3},
    "absurd": {"laugh": 2.5, "question": 2.5, "meme": 1.6, "roast": 1.6},
    "awkward": {"laugh": 2.2, "roast": 2.2},
    "cute": {"emotion": 4, "laugh": 0.8},
    "gross": {"emotion": 3, "laugh": 1.5},
    "angry": {"emotion": 3, "roast": 2},
    "quote": {"quote": 8, "laugh": 1.2},
    "daily": {"comment": 1.3, "meta": 1.2, "knowledge": 1.2, "laugh": 0.35},
}
# moods that are a *moment*: before the segment's first beat of that kind there is nothing to react to yet
EVENT_MOODS = {"touching", "sad", "hype", "epic", "climax", "scary", "twist", "funny", "absurd", "gross", "angry", "quote"}
LAUGHY = {"funny", "absurd", "awkward"}
NEGATIVE = {"sad", "touching", "scary", "tense", "angry"}
MOOD_RATE = {"funny": 1.3, "hype": 1.4, "epic": 1.4, "climax": 1.5, "touching": 1.2, "sad": 1.1, "sweet": 1.25, "tense": 1.0, "scary": 1.2,
             "twist": 1.3, "absurd": 1.3, "awkward": 1.15, "cute": 1.2, "gross": 1.1, "angry": 1.1, "daily": 0.75, "quote": 1.2}
PREWARN = {"hype", "epic", "climax", "scary", "twist", "touching", "sad", "funny"}
LLM_SHARE = {"laugh": 0.12, "emotion": 0.35, "hype": 0.25, "question": 0.35, "quote": 0.0, "meta": 0.15, "reply": 0.5,
             "comment": 1.0, "roast": 1.0, "knowledge": 1.0, "meme": 1.0, "ship": 0.8, "prophecy": 0.6}
COLORS = [0xFE0302, 0xFF7204, 0xFFAA02, 0xFFD302, 0xFFFF00, 0xA0EE00, 0x00CD00, 0x019899, 0x4266BE, 0x89D5FF, 0xCC0273]
WHITE = 0xFFFFFF


def target_curve(work: str | Path, density: str | float) -> dict:
    """The planned density: intensity per bin (1 s / paragraph / page) and the
    target total for `density`. Shared by plan, gap-fill and `check`."""
    work = Path(work)
    manifest = read_json(work / "manifest.json")
    scenes = read_json(work / "scenes.json")
    kind = manifest["kind"]
    segs = scenes["segments"]
    span1 = manifest["span"][1]
    if kind == "video":
        bins = _video_intensity(segs, span1)
        rate = DENSITY["video"].get(density, None) if isinstance(density, str) else float(density)
        if rate is None:
            raise DanmakuError(f"未知密度：{density}（sparse / normal / dense / flood 或每分钟条数）")
        n_target = max(1, int(round(rate * span1 / 60.0)))
    else:
        doc_paras = read_json(work / "text.json")["paragraphs"] if kind == "text" else None
        bins = _unit_intensity(segs, int(span1), doc_paras)
        rate = DENSITY[kind].get(density, None) if isinstance(density, str) else float(density)
        if rate is None:
            raise DanmakuError(f"未知密度：{density}")
        n_target = max(1, int(round(rate * span1)))
    return {"kind": kind, "bins": bins, "n_target": n_target, "origin": 0.0 if kind == "video" else 1.0,
            "window": gap_window(kind, span1)}


def gap_window(kind: str, span1: float) -> int:
    """Bins compared at once when gap-filling: a few seconds for video (a real
    comment at 0:10 also covers 0:11), one paragraph / page for text and comics."""
    if kind == "video":
        return int(max(2, min(8, round(span1 / 30.0))))
    return 1


def gap_quota(bins: list[float], n_target: int, occupied: list[float], window: int) -> tuple[list[float], list[float]]:
    """Gap-fill quota per bin: max(0, target − existing), compared window by
    window and spread inside a window by story intensity.

    Taking the gap against the *target curve* keeps the merged result
    following the story: a beat that real viewers under-commented still gets
    its peak, a stretch they already flooded gets nothing. Filling only the
    troughs of the real curve would flatten it instead."""
    total = sum(max(0.0, v) for v in bins) or 1.0
    target = [n_target * max(0.0, v) / total for v in bins]
    quota = [0.0] * len(bins)
    window = max(1, int(window))
    for a in range(0, len(bins), window):
        b = min(len(bins), a + window)
        t_sum = sum(target[a:b])
        gap = t_sum - sum(occupied[a:b])
        if gap > 0 and t_sum > 0:
            for i in range(a, b):
                quota[i] = gap * target[i] / t_sum
    return quota, target


def gap_plan(real: list[dict], kind: str, curve: dict) -> tuple[list[float], int, dict]:
    """Quota per bin and the number of new comments for a gap-fill.

    Real comments count as occupied density. A heap of them at 0 s (common in
    real files) counts at most as much as the first second would hold, so it
    can't eat the opening. When the counted real comments reach the target
    total, nothing new is planned."""
    bins, n_target = curve["bins"], curve["n_target"]
    occ, pile = occupancy(real, kind, len(bins))
    total = sum(max(0.0, v) for v in bins) or 1.0
    target0 = n_target * max(0.0, bins[0]) / total if bins else 0.0
    pile_counted = min(pile, max(1, int(math.ceil(target0)))) if pile else 0
    if bins:
        occ[0] += pile_counted
    n_counted = len(real) - pile + pile_counted
    quota, _target = gap_quota(bins, n_target, occ, curve["window"])
    n_new = 0 if n_counted >= n_target else int(round(sum(quota)))
    info = {"target": n_target, "counted": n_counted, "pileAtStart": pile, "pileCounted": pile_counted, "gap": n_new,
            "window": curve["window"]}
    return quota, n_new, info


def plan(
    work: str | Path,
    *,
    density: str | float = "normal",
    seed: int | None = None,
    llm_share: float = 1.0,
    fresh_ratio: float = 0.12,
    pack_size: int = 40,
    persona_mix: dict[str, float] | None = None,
    year: int | None = None,
    existing: list[str | Path] | str | Path | None = None,
    style: dict | None = None,
    lang: str | Lang | None = None,
) -> dict:
    """Plan the danmaku. `existing`: real danmaku files the work already has
    (Bilibili XML / JSONL / ArtPlayer / DPlayer JSON); they count as occupied
    density and new comments only fill the gap. `style`: measured stats of
    reference danmaku (see `stats.style_from`) that tune lengths, colours and
    positions. `lang`: write in another language than the folder was prepared
    for; the folder keeps it for later plans."""
    work = Path(work)
    manifest = read_json(work / "manifest.json")
    if not (work / "scenes.json").exists():
        raise DanmakuError("缺少 scenes.json：先完成理解步骤并运行 scenes 命令")
    scenes = read_json(work / "scenes.json")
    before = folder_lang(work)
    lang = get_lang(lang) if lang else before
    if lang is not before:
        write_json(work / "manifest.json", store_lang(manifest, lang))
    kind, unit = manifest["kind"], manifest["unit"]
    meta, segs = scenes["meta"], scenes["segments"]
    seed = int(seed) if seed is not None else stable_seed(manifest["source"], density)
    rng = random.Random(seed)
    year = year or _dt.date.today().year
    span0, span1 = manifest["span"]

    # ------------------------------------------------------------ real comments
    real: list[dict] = []
    ex_info: dict | None = None
    existing_file = work / "existing.jsonl"
    if existing:
        real, ex_info = load_existing(existing, kind=kind, span=(span0, span1))
        write_jsonl(existing_file, real)
    elif existing_file.exists():
        existing_file.unlink()  # a plan without --existing: nothing to merge any more

    # ------------------------------------------------------------ positions
    curve = target_curve(work, density)
    bins, n_target = curve["bins"], curve["n_target"]
    origin = curve["origin"]
    if ex_info is not None:
        quota, n_new, gap_info = gap_plan(real, kind, curve)
        ex_info.update(gap_info)
        positions = _sample_positions(rng, quota, n_new, width=1.0, origin=origin) if n_new > 0 else []
    else:
        positions = _sample_positions(rng, bins, n_target, width=1.0, origin=origin)
    if kind == "text":
        positions = [float(int(p)) for p in positions]

    cues = read_json(work / "subs.json") if (work / "subs.json").exists() else []
    library = memes_mod.load_library(work, lang=lang)
    circles = meta.get("circles") or ["通用"]
    char_names = _char_names(meta, lang)
    paras = {p["idx"]: p["text"] for p in read_json(work / "text.json")["paragraphs"]} if kind == "text" else {}
    chapter_bounds = _chapter_bounds(manifest) if kind == "text" else []

    # ------------------------------------------------------------ audience
    n_users = max(6, int(len(positions) * 0.6))
    p_weights = personas.persona_weights(kind, circles, persona_mix, meta=meta, lang=lang)
    pids = list(p_weights)
    taken: set[str] = set()
    audience = []
    for i in range(n_users):
        member = make_audience_member(rng, taken, lang)
        member["persona"] = rng.choices(pids, weights=[p_weights[p] for p in pids])[0]
        member["activity"] = 1.0 / (i + 1) ** 0.7  # long tail, but no single viewer owns the screen
        audience.append(member)
    rng.shuffle(audience)
    for i, m in enumerate(audience):
        m["idx"] = i
    crowd = _Crowd(audience, unit, n_expected=len(positions), lang=lang)
    crowd.style = style
    real_t = [float(r["t"]) for r in real]

    # ------------------------------------------------------------ slots
    slots: list[dict] = []
    meme_uses: dict[str, int] = {}
    fresh_used = 0
    mix = dict(BASE_MIX[kind])
    if llm_share <= 0:
        mix = {k: v for k, v in mix.items() if k in rules.RULE_CAPABLE}
    if meta.get("romance") is False and "ship" in mix:
        mix["ship"] *= 0.3
    for pos in sorted(positions):
        seg = _segment_at(segs, pos, unit)
        if seg is None:
            continue
        react = _beat_reacting(seg, segs, pos, unit)
        ahead = _beat_ahead(segs, pos, unit)
        position = _position_flag(kind, pos, span1, chapter_bounds)
        quote = _quote_for(rng, kind, pos, seg, react, cues, paras, lang)
        mood = _mood_now(seg, react, pos, unit)
        after_neg = _after_negative(segs, pos, unit)
        recent = (bool(slots) and _has_recent(slots, pos, unit)) or (bool(real_t) and _real_recent(real_t, pos, unit))
        weights = _intent_weights(mix, seg, react, ahead, position, quote is not None, recent,
                                  mood=mood, after_negative=after_neg)
        intent = _weighted_choice(rng, weights)
        slot = _make_slot(rng, pos, intent, seg, react, ahead, position, quote, crowd, unit, llm_share, mood=mood)
        slots.append(slot)
        # bursts: 复读 / 刷屏
        if react and react["intensity"] >= 2 and abs(pos - react["t"]) < (3 if unit == "s" else 0.5) and not react.get("_burst"):
            react["_burst"] = True
            slots.extend(_burst(rng, react, seg, ahead, position, quote, crowd, unit, kind, span1))

    n_llm_slots = max(1, sum(1 for x in slots if x["source"] == "llm"))
    off_topic = {m["id"] for m in library if "ship" in m["intents"]} if meta.get("romance") is False else set()
    for s in slots:
        if s["intent"] == "meme" or (s["source"] == "llm" and s["intent"] in ("comment", "roast", "reply") and rng.random() < 0.12):
            avoid = set(meme_uses) | off_topic  # one hint per meme: a repeated hint reads like a bot
            cap = max(1, int(fresh_ratio * n_llm_slots))
            mood = (s.get("beat") or {}).get("type") or s.get("mood")
            m = memes_mod.pick(rng, library, mood="daily" if mood == "build" else mood, intent=s["intent"],
                               circles=circles, persona=s["persona"], avoid=avoid, allow_fresh=fresh_used < cap,
                               position=s.get("position"), strict_mood=s["intent"] != "meme")
            if m:
                s["meme"] = {"id": m["id"], "text": m["text"], "meaning": m["meaning"], "use": m["use"], "fresh": m["freshness"] == "fresh"}
                s["len"] = max(s["len"], lang.size(m["text"]) + lang.meme_room)
                meme_uses[m["id"]] = meme_uses.get(m["id"], 0) + 1
                if m["freshness"] == "fresh":
                    fresh_used += 1
                if s["intent"] == "meme":
                    s["source"] = "llm"
            elif s["intent"] == "meme":  # nothing fits: write it as a plain comment
                s["intent"] = "comment"
                s["source"] = "llm"

    if style and slots:
        _apply_style_lengths(slots, style, lang)
    slots.sort(key=lambda s: s["t"])
    for i, s in enumerate(slots, 1):
        s["id"] = f"d{i:05d}"

    # rule texts now, so fill packs can show them as context
    ctx_base = {"year": year}
    seg_by_id = {g["id"]: g for g in segs}
    for s in slots:
        if s["source"] == "rule" and s["intent"] != "reply":  # rule replies wait until they know what they answer
            ctx = dict(ctx_base, chars=_chars_for(s, char_names, seg_by_id, meta, lang), quote=s.get("quote"))
            txt = rules.rule_text(rng, s, ctx, kind, lang)
            if txt is None:
                s["source"] = "llm" if llm_share > 0 else "drop"
            else:
                s["text"] = txt

    slots = [s for s in slots if s["source"] != "drop"]
    packs = _group_packs(slots, pack_size)
    _assign_replies(rng, slots, unit, real=real)
    by_id = {s["id"]: s for s in slots}
    for s in slots:
        if s["source"] == "rule" and s["intent"] == "reply":
            target = by_id.get(s.get("reply_to") or "")
            s["reply_intent"] = target["intent"] if target else None
            s["text"] = rules.rule_text(rng, s, dict(ctx_base), kind, lang) or "+1"
    result = {
        "version": 1, "kind": kind, "unit": unit, "seed": seed, "density": density, "llm_share": llm_share,
        "created": _dt.datetime.now().isoformat(timespec="seconds"),
        "audience": [{k: v for k, v in m.items() if k != "activity"} for m in audience],
        "slots": slots, "packs": packs, "target": n_target,
    }
    store_lang(result, lang)
    if ex_info is not None:
        result["existing"] = ex_info
    if style:
        result["style"] = style
    write_json(work / "plan.json", result)
    fill_dir = work / "fill"
    fill_dir.mkdir(exist_ok=True)
    # a new plan means new slot ids: move whatever was written for the old one aside
    old_written = sorted(fill_dir.glob("*.jsonl"))
    if old_written:
        backup = fill_dir / "_old" / _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup.mkdir(parents=True, exist_ok=True)
        for f in old_written:
            f.replace(backup / f.name)
    for pattern in ("pack-*.md", "fix-*.md"):
        for old in fill_dir.glob(pattern):
            old.unlink()
    for pk in packs:
        (work / pk["file"]).write_text(render_fill_pack(work, result, pk, meta, segs, manifest, real=real), encoding="utf-8")
    n_llm = sum(1 for s in slots if s["source"] == "llm")
    by_intent: dict[str, int] = {}
    for s in slots:
        by_intent[s["intent"]] = by_intent.get(s["intent"], 0) + 1
    out = {
        "plan": str(work / "plan.json"), "slots": len(slots), "ruleFilled": len(slots) - n_llm, "toWrite": n_llm,
        "audience": len(audience), "packs": [str(work / p["file"]) for p in packs], "byIntent": by_intent,
        "memeHints": sum(1 for s in slots if s.get("meme")), "freshMemeHints": fresh_used, "seed": seed,
        "next": "逐个阅读 fill/pack-XX.md，写出 fill/pack-XX.jsonl，然后运行 assemble 命令" if packs else "没有需要写的弹幕，直接运行 assemble",
    }
    if ex_info is not None:
        out["existing"] = {k: ex_info[k] for k in ("kept", "parsed", "empty", "advanced", "bad", "outOfRange", "pileAtStart", "counted", "target", "gap")}
        out["existing"]["file"] = str(existing_file)
        out["repliesToExisting"] = sum(1 for s in slots if str(s.get("reply_to", "")).startswith("e"))
        pile_note = f"（开头 0 秒堆着的 {ex_info['pileAtStart']} 条只算 {ex_info['pileCounted']} 条）" if ex_info["pileAtStart"] else ""
        if not slots:
            out["message"] = (f"已有 {len(real)} 条真实弹幕{pile_note}，已经达到或超过目标 {n_target} 条（--density {density}），这次不补新弹幕。"
                              "想再补一些，调高 --density 重新 plan")
            out["next"] = "不需要写弹幕。要导出真实弹幕，可以 assemble 后 export --emit merged；想补就调高 --density 重新 plan"
        else:
            out["message"] = (f"已有 {len(real)} 条真实弹幕{pile_note}，目标 {n_target} 条；按剧情强度逐段补缺口，这次补 {len(slots)} 条"
                              f"（其中 {out['repliesToExisting']} 条回复真实弹幕）")
    if style:
        out["style"] = style
    return store_lang(out, lang)


# ===================================================================== curves

def _video_intensity(segs: list[dict], duration: float) -> list[float]:
    n = max(1, int(math.ceil(duration)))
    inten = [0.12] * n
    for s in segs:
        base = MOOD_RATE.get(s["mood"], 1.0)
        for i in range(int(s["start"]), min(n, int(math.ceil(s["end"])) + 1)):
            inten[i] = max(inten[i], base)
        for b in s["beats"]:
            k = b["intensity"]
            for d in range(0, 8):
                i = int(b["t"] + 0.3 + d)
                if 0 <= i < n:
                    inten[i] += 3.0 * k * math.exp(-max(0.0, d - 1.2) / 2.5)
            if b["type"] in PREWARN:
                for d in range(2, 10):
                    i = int(b["t"] - d)
                    if 0 <= i < n:
                        inten[i] += 0.35 * k
    head = int(min(20, duration * 0.05)) + 1
    tail = int(min(25, duration * 0.06)) + 1
    for i in range(min(head, n)):
        inten[i] += 1.4
    for i in range(max(0, n - tail), n):
        inten[i] += 1.4
    return inten


def _unit_intensity(segs: list[dict], n_units: int, paras: list[dict] | None) -> list[float]:
    inten = [0.15] * n_units
    avg = None
    if paras:
        avg = sum(len(p["text"]) for p in paras) / max(1, len(paras))
    for s in segs:
        base = MOOD_RATE.get(s["mood"], 1.0)
        for u in range(int(s["start"]), int(s["end"]) + 1):
            if 1 <= u <= n_units:
                w = base
                if paras and avg:
                    w *= 0.5 + 0.5 * min(3.0, len(paras[u - 1]["text"]) / avg)
                inten[u - 1] = max(inten[u - 1], w)
        for b in s["beats"]:
            u = int(b["t"])
            if 1 <= u <= n_units:
                inten[u - 1] += 2.0 * b["intensity"]
            if u + 1 <= n_units:
                inten[u] += 0.4 * b["intensity"]
    return inten


def _sample_positions(rng: random.Random, bins: list[float], n: int, width: float, origin: float) -> list[float]:
    cum = []
    acc = 0.0
    for v in bins:
        acc += max(0.0, v)
        cum.append(acc)
    if acc <= 0:
        return []
    out = []
    for _ in range(n):
        r = rng.random() * acc
        i = bisect.bisect_left(cum, r)
        i = min(i, len(bins) - 1)
        out.append(origin + (i + rng.random()) * width)
    if origin == 0.0:  # video seconds: keep inside the clip
        top = len(bins) * width - 0.3
        out = [min(max(0.2, p), top) for p in out]
    return out


# ================================================================== context

def _segment_at(segs, pos, unit):
    if unit == "s":
        for s in segs:
            if s["start"] <= pos <= s["end"]:
                return s
        # nearest within 3 s
        best = min(segs, key=lambda s: min(abs(pos - s["start"]), abs(pos - s["end"])))
        return best if min(abs(pos - best["start"]), abs(pos - best["end"])) <= 3 else None
    u = int(pos)
    for s in segs:
        if int(s["start"]) <= u <= int(s["end"]):
            return s
    return None


def _beat_reacting(seg, segs, pos, unit):
    best = None
    for s in segs:
        for b in s["beats"]:
            if unit == "s":
                ok = b["t"] - 0.2 <= pos <= b["t"] + 8
            elif unit == "para":
                ok = int(b["t"]) == int(pos)
            else:
                ok = int(b["t"]) == int(pos)
            if ok and (best is None or b["t"] > best["t"]):
                best = b
    return best


def _beat_ahead(segs, pos, unit):
    for s in segs:
        for b in s["beats"]:
            if b["type"] not in PREWARN:
                continue
            if unit == "s" and pos < b["t"] - 1.5 and b["t"] - pos <= 10:
                return b
            if unit != "s" and int(b["t"]) - int(pos) == 1:
                return b
    return None


def _chapter_bounds(manifest) -> list[tuple[int, int]]:
    return [(c["start"], c["end"]) for c in manifest.get("chapters", [])]


def _position_flag(kind, pos, span1, chapter_bounds) -> str | None:
    if kind == "video":
        if pos < min(25.0, span1 * 0.06):
            return "opening"
        if pos > span1 - min(30.0, span1 * 0.07):
            return "ending"
        return None
    if kind == "text":
        u = int(pos)
        for a, b in chapter_bounds:
            if u in (a, a + 1):
                return "opening"
            if u == b:
                return "ending"
        return None
    if int(pos) == 1:
        return "opening"
    if int(pos) >= int(span1):
        return "ending"
    return None


def clip_quote(q: str | None, max_w: float = 24.0) -> str | None:
    """Shorten a line for 复读 without cutting a word or clause in half.

    Width counts a CJK character as 1 and a Latin letter as about half."""
    if not q:
        return None
    q = q.strip()
    if text_width(q) <= max_w:
        return q
    best = None
    for m in re.finditer(r"[，。！？；…,.!?;]+", q):  # longest prefix that ends on a clause boundary
        head = q[: m.end()].strip()
        if text_width(head) > max_w:
            break
        if text_width(head) >= 3:
            best = head
    if best:
        return best
    if " " in q:  # Latin text: cut at a space
        words, head = q.split(), ""
        for wd in words:
            nxt = (head + " " + wd).strip()
            if text_width(nxt) > max_w:
                break
            head = nxt
        if text_width(head) >= 6:
            return head
    return None


def _quotes(seg, lang: Lang) -> list[str]:
    """The lines of the notes that viewers would repeat as they are: an English chat does not echo Chinese."""
    return [q for q in seg["quotes"] if lang.fits(q)]


def _quote_for(rng, kind, pos, seg, react, cues, paras, lang: Lang) -> str | None:
    if kind == "text":
        text = paras.get(int(pos))
        return rules.quote_fragment(rng, text, lang) if text and lang.fits(text) else None
    quotes = _quotes(seg, lang)
    if react and react["type"] == "quote" and quotes:
        return clip_quote(quotes[0])
    if kind == "video" and cues:
        near = cues_between(cues, pos - 5, pos - 0.2)
        near = [c for c in near if 2 <= len(c["text"]) and text_width(c["text"]) <= 24 and lang.fits(c["text"])]
        if near:
            return near[-1]["text"]
    if quotes and rng.random() < 0.5:
        return clip_quote(rng.choice(quotes))
    return None


def _has_recent(slots, pos, unit) -> bool:
    last = slots[-1]["t"]
    return (pos - last) <= (12 if unit == "s" else 0.99)


def _real_recent(real_t: list[float], pos: float, unit: str) -> bool:
    """Is there a real comment just before `pos` (something to reply to)?"""
    i = bisect.bisect_right(real_t, pos)
    return i > 0 and pos - real_t[i - 1] <= (12 if unit == "s" else 0.99)


def _mood_now(seg, react, pos, unit) -> str:
    """The mood a viewer is in at `pos`: the beat they are reacting to, else the
    segment's mood, except that a *moment* mood (泪目 / 哈哈哈) does not start
    before the segment's moment does."""
    if react:
        return react["type"]
    mood = seg["mood"]
    if mood in EVENT_MOODS and seg["beats"]:
        same = [b["t"] for b in seg["beats"] if b["type"] == mood] or [b["t"] for b in seg["beats"]]
        first = min(same)
        if (pos < first - 0.2) if unit == "s" else (int(pos) < int(first)):
            return "build"
    return mood


def _after_negative(segs, pos, unit) -> bool:
    """True shortly after a sad / scary / touching beat: nobody laughs there."""
    window = 25.0 if unit == "s" else (1 if unit == "para" else 0)
    latest = None
    for s in segs:
        for b in s["beats"]:
            if b["t"] <= pos and pos - b["t"] <= window and (latest is None or b["t"] > latest["t"]):
                latest = b
    return bool(latest and latest["type"] in NEGATIVE)


def _intent_weights(mix, seg, react, ahead, position, has_quote, has_recent, *, mood=None, after_negative=False) -> dict[str, float]:
    w = dict(mix)
    mood = mood or seg["mood"]
    seg_mood = None if mood == "build" else seg["mood"]
    for k, m in MOOD_MOD.get(seg_mood, {}).items():
        if k in w:
            w[k] *= m ** 0.5
    if react:
        boost = 1 + 0.3 * (react["intensity"] - 1)
        for k, m in MOOD_MOD.get(react["type"], {}).items():
            if k in w:
                w[k] *= m * boost
    else:
        if mood not in LAUGHY and "laugh" in w:  # no joke on screen: fewer 哈哈哈
            w["laugh"] *= 0.45
        if mood in ("build", "daily") and "emotion" in w:
            w["emotion"] *= 0.6
    if after_negative:
        for k, m in (("laugh", 0.08), ("roast", 0.5), ("meme", 0.5)):
            if k in w:
                w[k] *= m
    if "prophecy" in w:
        w["prophecy"] *= 6.0 if ahead else 0.15
    if position == "opening" and "meta" in w:
        w["meta"] *= 5.0
    elif position == "ending" and "meta" in w:
        w["meta"] *= 4.0
    elif "meta" in w:
        w["meta"] *= 0.6
    if not has_quote and "quote" in w:
        w["quote"] = 0.0
    if not has_recent and "reply" in w:
        w["reply"] = 0.0
    if not seg["characters"] and "ship" in w:
        w["ship"] *= 0.3
    return w


def _weighted_choice(rng, weights: dict[str, float]) -> str:
    items = [(k, v) for k, v in weights.items() if v > 0]
    total = sum(v for _, v in items)
    r = rng.random() * total
    for k, v in items:
        r -= v
        if r <= 0:
            return k
    return items[-1][0]


class _Crowd:
    """Who types next: activity-weighted per intent, with a minimum gap
    between two posts of one viewer and a cap on how much one viewer posts."""

    def __init__(self, audience: list[dict], unit: str, n_expected: int, lang: str | Lang = "zh"):
        self.audience = audience
        self.lang = get_lang(lang)
        self.gap = 8.0 if unit == "s" else 1
        self.cap = max(6, int(math.ceil(0.04 * n_expected)))
        self.last: dict[int, float] = {}
        self.count: dict[int, int] = {}
        self.cum: dict[str, list[float]] = {}
        for intent in personas.INTENTS:
            acc, cum = 0.0, []
            for m in audience:
                acc += m["activity"] * personas.get(m["persona"], self.lang)["intents"].get(intent, 0.12)
                cum.append(acc)
            self.cum[intent] = cum

    def _ok(self, i: int, pos: float) -> bool:
        return pos - self.last.get(i, -1e9) >= self.gap and self.count.get(i, 0) < self.cap

    def pick(self, rng: random.Random, intent: str, pos: float) -> dict:
        cum = self.cum[intent]
        u = None
        for _ in range(8):
            i = min(bisect.bisect_left(cum, rng.random() * cum[-1]), len(self.audience) - 1)
            if self._ok(i, pos):
                u = self.audience[i]
                break
        if u is None:  # everyone likely for this intent just posted: let a quieter viewer speak
            free = [m for m in self.audience if self._ok(m["idx"], pos)]
            if not free:
                free = [m for m in self.audience if pos - self.last.get(m["idx"], -1e9) >= self.gap] or self.audience
            u = rng.choice(free)
        self.last[u["idx"]] = pos
        self.count[u["idx"]] = self.count.get(u["idx"], 0) + 1
        return u


def _make_slot(rng, pos, intent, seg, react, ahead, position, quote, crowd: _Crowd, unit, llm_share, mood=None) -> dict:
    user = crowd.pick(rng, intent, pos)
    # 段评 are read slowly and get more thought than a scrolling comment
    share = min(1.0, LLM_SHARE.get(intent, 1.0) * {"s": 1.0, "para": 1.6, "page": 1.2}.get(unit, 1.0))
    if llm_share <= 0:
        share = 0.0
    elif llm_share >= 2:
        share = 0.0 if intent == "quote" else 1.0
    source = "llm" if rng.random() < share else "rule"
    if source == "rule" and intent not in rules.RULE_CAPABLE:
        source = "llm"
    mode, color, size = 1, WHITE, 25
    style = getattr(crowd, "style", None)
    if style:  # measured from reference danmaku (--style-from)
        r = rng.random()
        if r < style["top"]:
            mode = 5
        elif r < style["top"] + style["bottom"]:
            mode = 4
        if rng.random() < style["color"]:
            color = rng.choice(COLORS)
        if rng.random() < style["small"]:
            size = 18
    else:
        if intent in ("hype", "prophecy") and rng.random() < 0.15:
            mode, color = 5, rng.choice([0xFE0302, 0xFFD302, 0xFF7204])
        elif user["vip"] and rng.random() < 0.35:
            color = rng.choice(COLORS)
        if rng.random() < 0.04:
            size = 18
        if rng.random() < 0.01 and mode == 1:
            mode = 4
    slot = {
        "t": round(pos, 3) if unit == "s" else (round(pos, 3) if unit == "page" else int(pos)),
        "intent": intent, "source": source, "user": user["idx"], "persona": user["persona"],
        "len": personas.sample_len(rng, user["persona"], intent, crowd.lang),
        "mode": mode, "size": size, "color": color, "seg": seg["id"], "mood": mood or seg["mood"],
        "position": position,
    }
    if react:
        slot["beat"] = {"t": react["t"], "type": react["type"], "note": react["note"], "k": react["intensity"]}
    if ahead and intent == "prophecy":
        slot["ahead"] = {"t": ahead["t"], "type": ahead["type"], "note": ahead["note"]}
    if quote and intent == "quote":
        slot["quote"] = quote
    return slot


def _burst(rng, beat, seg, ahead, position, quote, crowd, unit, kind, span1) -> list[dict]:
    out = []
    k = beat["intensity"]
    mood = beat["type"]
    if beat["type"] == "quote" or (quote and rng.random() < 0.4 and beat["type"] in ("funny", "epic", "hype", "climax")):
        own = _quotes(seg, crowd.lang) if beat["type"] == "quote" else []
        q = clip_quote(own[0]) if own else quote
        if q:
            n = rng.randint(1, 2) + 2 * (k - 1) if kind == "video" else rng.randint(1, 2)
            for _ in range(n):
                p = _jitter(rng, beat["t"], unit, span1, 0.6, 5.0)
                out.append(_make_slot(rng, p, "quote", seg, beat, None, position, q, crowd, unit, 1.0, mood=mood))
            return out
    if k >= 3 and beat["type"] in ("funny", "absurd", "awkward"):
        n = rng.randint(3, 6) if kind == "video" else rng.randint(1, 3)
        for _ in range(n):
            p = _jitter(rng, beat["t"], unit, span1, 0.5, 4.0)
            out.append(_make_slot(rng, p, "laugh", seg, beat, None, position, None, crowd, unit, 1.0, mood=mood))
    elif k >= 3 and beat["type"] in ("hype", "epic", "climax", "touching", "sad"):
        intent = "hype" if beat["type"] in ("hype", "epic", "climax") else "emotion"
        n = rng.randint(2, 4) if kind == "video" else rng.randint(1, 2)
        for _ in range(n):
            p = _jitter(rng, beat["t"], unit, span1, 0.5, 5.0)
            out.append(_make_slot(rng, p, intent, seg, beat, None, position, None, crowd, unit, 1.0, mood=mood))
    return out


def _apply_style_lengths(slots: list[dict], style: dict, lang: str | Lang = "zh") -> None:
    """Scale the length hints so their median matches the reference danmaku."""
    want = style.get("medianLen")
    lens = sorted(s["len"] for s in slots)
    have = lens[len(lens) // 2] if lens else 0
    if not want or not have:
        return
    k = float(want) / have
    lang = get_lang(lang)
    for s in slots:
        floor = lang.size(s["meme"]["text"]) if s.get("meme") else 1
        s["len"] = int(max(floor, 1, min(lang.len_cap, round(s["len"] * k))))


def _jitter(rng, t, unit, span1, lo, hi):
    if unit == "s":
        return min(span1 - 0.3, t + lo + rng.random() * (hi - lo))
    if unit == "page":
        return int(t) + rng.random() * 0.999
    return float(int(t))


def _short_name(name: str, lang: Lang) -> bool:
    return bool(name) and len(name) <= lang.name_max and lang.fits_name(name)


def _chars_for(slot, char_names, seg_by_id=None, meta=None, lang: str | Lang = "zh") -> list[str]:
    """Names (and nicknames) of the characters on screen in this slot's segment."""
    lang = get_lang(lang)
    seg = (seg_by_id or {}).get(slot.get("seg"))
    if not seg or not seg.get("characters"):
        return char_names
    known = {c["name"]: c for c in (meta or {}).get("characters") or []}
    out: list[str] = []
    for name in seg["characters"]:
        c = known.get(name)
        if c:
            out += [n for n in (c.get("nicks") or []) if _short_name(n, lang)] + ([c["name"]] if lang.fits_name(c["name"]) else [])
        elif _short_name(name, lang):
            out.append(name)
    return out or char_names


def _char_names(meta, lang: str | Lang = "zh") -> list[str]:
    lang = get_lang(lang)
    names = []
    for c in meta.get("characters") or []:
        names.extend(c.get("nicks") or [])
        names.append(c["name"])
    return [n for n in names if _short_name(n, lang)]


# ===================================================================== packs

def _group_packs(slots: list[dict], pack_size: int) -> list[dict]:
    llm = [s for s in slots if s["source"] == "llm"]
    packs = []
    if not llm:
        return packs
    n_packs = math.ceil(len(llm) / max(5, pack_size))
    size = math.ceil(len(llm) / n_packs)  # balanced: no tiny tail pack
    for i in range(0, len(llm), size):
        chunk = llm[i : i + size]
        pid = f"{len(packs) + 1:02d}"
        for s in chunk:
            s["pack"] = pid
        packs.append({"id": pid, "file": f"fill/pack-{pid}.md", "out": f"fill/pack-{pid}.jsonl", "t0": chunk[0]["t"], "t1": chunk[-1]["t"], "slots": [s["id"] for s in chunk]})
    return packs


def _assign_replies(rng, slots, unit, real: list[dict] | None = None):
    """Pick what each reply answers: a nearby generated comment, or (gap-fill)
    a real comment that was already there."""
    window = 12 if unit == "s" else 0.99
    decay = 6.0 if unit == "s" else 1.0
    real = real or []
    real_t = [float(r["t"]) for r in real]
    for i, s in enumerate(slots):
        if s["intent"] != "reply":
            continue
        cands = []
        for j in range(i - 1, max(-1, i - 25), -1):
            p = slots[j]
            if s["t"] - p["t"] > window:
                break
            if p["intent"] == "reply" and p["source"] == "rule":  # nobody answers a bare "+1"
                continue
            if p["source"] == "rule" or (p["source"] == "llm" and p.get("pack") == s.get("pack")):
                w = 3.0 if p["intent"] in ("comment", "roast", "meme", "knowledge", "ship", "prophecy") else 1.0
                w *= math.exp(-(s["t"] - p["t"]) / decay)  # 楼上 is usually just above
                cands.append((p, w))
        if real_t:
            hi = bisect.bisect_right(real_t, float(s["t"]))
            for j in range(hi - 1, max(-1, hi - 25), -1):
                r = real[j]
                if float(s["t"]) - real_t[j] > window:
                    break
                if len(str(r.get("text", "")).strip()) < 2:  # a lone "?" is not worth a reply
                    continue
                cands.append((r, 2.0 * math.exp(-(float(s["t"]) - real_t[j]) / decay)))
        if cands:
            total = sum(w for _, w in cands)
            r = rng.random() * total
            for p, w in cands:
                r -= w
                if r <= 0:
                    s["reply_to"] = p["id"]
                    break


# ============================================================ pack rendering

REAL_IN_PACK = 40  # real comments shown per fill pack besides the ones being replied to


def render_fill_pack(work: Path, plan_data: dict, pack: dict, meta: dict, segs: list[dict], manifest: dict,
                     real: list[dict] | None = None) -> str:
    lang = get_lang(plan_data.get("lang"))
    t, comma, semi = lang.t, lang.t("list"), lang.t("semi")
    unit = plan_data["unit"]
    slots = plan_data["slots"]
    by_id = {s["id"]: s for s in slots}
    audience = plan_data["audience"]
    t0, t1 = pack["t0"], pack["t1"]

    def pos(v: float) -> str:
        return lang.pos(v, unit)

    def quoted(text: str) -> str:
        return t("open") + text + t("close")

    lines = [
        t("f_title", id=pack["id"], total=len(plan_data["packs"]), a=pos(t0), b=pos(t1), n=len(pack["slots"])),
        "",
        t("f_work", title=meta.get("title", ""), genre=meta.get("genre", ""), circles=comma.join(lang.circle_names(meta.get("circles", [])))),
    ]
    if meta.get("synopsis"):
        lines.append(t("f_synopsis", x=meta["synopsis"]))
    if meta.get("characters"):
        lines.append(t("f_characters") + semi.join(
            c["name"] + (t("f_nicks", x="/".join(c["nicks"])) if c.get("nicks") else "") + (f" {c['desc']}" if c.get("desc") else "")
            for c in meta["characters"][:12]))
    if meta.get("audience"):
        lines.append(t("f_audience", x=meta["audience"]))
    lines += ["", t("f_rules"), "", t("f_notes")]
    for s in segs:
        if s["end"] < t0 - (5 if unit == "s" else 0) or s["start"] > t1 + (5 if unit == "s" else 0):
            continue
        beats = semi.join(f"{pos(b['t'])} {b['type']}({b['intensity']}) {b['note']}" for b in s["beats"])
        line = f"- [{pos(s['start'])}–{pos(s['end'])}] {s['summary']}" + t("f_mood", x=s["mood"])
        if s["characters"]:
            line += t("f_people", x=comma.join(s["characters"]))
        if s["quotes"]:
            line += t("f_quotes", x=" / ".join(s["quotes"][:3]))
        if beats:
            line += t("f_beats", x=beats)
        lines.append(line)
    used_personas = sorted({by_id[sid]["persona"] for sid in pack["slots"]})
    lines += ["", t("f_personas")]
    lines += [f"- {personas.describe(pid, lang)}" for pid in used_personas]
    pack_ids = set(pack["slots"])
    lo = t0 - (6 if unit == "s" else 0)
    real_by_id = {r["id"]: r for r in real or []}
    shown_real = _real_for_pack(real or [], [by_id[sid] for sid in pack["slots"]], lo, t1)
    lines += ["", t("f_timeline"), ""]
    if shown_real:
        lines += [t("f_real_note"), ""]
    timeline = [(s["t"], 0, s["id"], s) for s in slots if lo <= s["t"] <= t1]
    timeline += [(r["t"], 1, r["id"], r) for r in shown_real]
    timeline.sort(key=lambda x: (x[0], x[1], x[2]))
    for _t, is_real, _id, s in timeline:
        if is_real:
            lines.append(f"  {pos(s['t'])} " + t("f_real", id=s["id"]) + quoted(quote_for_pack(s["text"], lang=lang)))
        elif s["id"] in pack_ids:
            parts = slot_line(s, audience, unit, lang)
            if s.get("ahead"):
                parts.append(t("f_ahead", x=s["ahead"]["note"] or s["ahead"]["type"]))
            if s.get("meme"):
                m = s["meme"]
                parts.append(t("f_meme", text=m["text"], meaning=m["meaning"] or m["use"], slot=t("f_slot") if lang.slot in m["text"] else ""))
            if s.get("reply_to"):
                rid = s["reply_to"]
                if rid in real_by_id:
                    parts.append(t("f_reply_real", id=rid) + quoted(quote_for_pack(real_by_id[rid]["text"], lang=lang)))
                else:
                    written = (by_id.get(rid) or {}).get("text")
                    parts.append(t("f_reply", id=rid) + (quoted(written) if written else t("f_reply_unwritten")))
            lines.append(" | ".join(parts))
        elif s.get("text"):
            lines.append(f"  {pos(s['t'])} " + t("f_said", name=audience[s["user"]]["name"], text=s["text"]))
    lines += ["", t("f_out", out=pack["out"], first=pack["slots"][0])]
    return "\n".join(lines) + "\n"


def slot_line(s: dict, audience: list[dict], unit: str, lang: Lang) -> list[str]:
    """What a fill pack and a fix pack both say about a line that has to be written."""
    parts = [f"→ {s['id']}", lang.pos(s["t"], unit), f"{personas.get(s['persona'], lang)['name']}@{audience[s['user']]['name']}",
             lang.intents[s["intent"]], lang.t("f_len", n=s["len"])]
    if s.get("beat"):
        parts.append(lang.t("f_react", x=s["beat"]["note"] or s["beat"]["type"]))
    return parts


def _real_for_pack(real: list[dict], pack_slots: list[dict], lo: float, hi: float) -> list[dict]:
    """Real comments worth showing in a fill pack: every one a slot replies to,
    plus an even sample of the rest in the pack's time range."""
    if not real:
        return []
    wanted = {s.get("reply_to") for s in pack_slots if str(s.get("reply_to", "")).startswith("e")}
    inside = [r for r in real if lo <= r["t"] <= hi]
    picked = {r["id"] for r in inside if r["id"] in wanted}
    rest = [r for r in inside if r["id"] not in picked]
    if len(rest) > REAL_IN_PACK:
        step = len(rest) / REAL_IN_PACK
        rest = [rest[int(i * step)] for i in range(REAL_IN_PACK)]
    picked |= {r["id"] for r in rest}
    out = [r for r in real if r["id"] in picked]
    out += [r for r in real if r["id"] in wanted and r["id"] not in picked]  # a target just before the window
    seen: set[str] = set()
    return [r for r in sorted(out, key=lambda r: (r["t"], r["id"])) if not (r["id"] in seen or seen.add(r["id"]))]
