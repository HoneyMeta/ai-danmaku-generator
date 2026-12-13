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
from .nicknames import make_audience_member
from .subtitles import cues_between
from .util import DanmakuError, fmt_pos, fmt_time, read_json, stable_seed, text_width, write_json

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
) -> dict:
    work = Path(work)
    manifest = read_json(work / "manifest.json")
    if not (work / "scenes.json").exists():
        raise DanmakuError("缺少 scenes.json：先完成理解步骤并运行 scenes 命令")
    scenes = read_json(work / "scenes.json")
    kind, unit = manifest["kind"], manifest["unit"]
    meta, segs = scenes["meta"], scenes["segments"]
    seed = int(seed) if seed is not None else stable_seed(manifest["source"], density)
    rng = random.Random(seed)
    year = year or _dt.date.today().year
    span0, span1 = manifest["span"]

    # ------------------------------------------------------------ positions
    if kind == "video":
        bins = _video_intensity(segs, span1)
        rate = DENSITY["video"].get(density, None) if isinstance(density, str) else float(density)
        if rate is None:
            raise DanmakuError(f"未知密度：{density}（sparse / normal / dense / flood 或每分钟条数）")
        n_target = max(1, int(round(rate * span1 / 60.0)))
        positions = _sample_positions(rng, bins, n_target, width=1.0, origin=0.0)
    else:
        doc_paras = read_json(work / "text.json")["paragraphs"] if kind == "text" else None
        bins = _unit_intensity(segs, int(span1), doc_paras)
        rate = DENSITY[kind].get(density, None) if isinstance(density, str) else float(density)
        if rate is None:
            raise DanmakuError(f"未知密度：{density}")
        n_target = max(1, int(round(rate * span1)))
        positions = _sample_positions(rng, bins, n_target, width=1.0, origin=1.0)
        if kind == "text":
            positions = [float(int(p)) for p in positions]

    cues = read_json(work / "subs.json") if (work / "subs.json").exists() else []
    library = memes_mod.load_library(work)
    circles = meta.get("circles") or ["通用"]
    char_names = _char_names(meta)
    paras = {p["idx"]: p["text"] for p in read_json(work / "text.json")["paragraphs"]} if kind == "text" else {}
    chapter_bounds = _chapter_bounds(manifest) if kind == "text" else []

    # ------------------------------------------------------------ audience
    n_users = max(6, int(len(positions) * 0.6))
    p_weights = personas.persona_weights(kind, circles, persona_mix, meta=meta)
    pids = list(p_weights)
    taken: set[str] = set()
    audience = []
    for i in range(n_users):
        member = make_audience_member(rng, taken)
        member["persona"] = rng.choices(pids, weights=[p_weights[p] for p in pids])[0]
        member["activity"] = 1.0 / (i + 1) ** 0.7  # long tail, but no single viewer owns the screen
        audience.append(member)
    rng.shuffle(audience)
    for i, m in enumerate(audience):
        m["idx"] = i
    crowd = _Crowd(audience, unit, n_expected=len(positions))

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
        quote = _quote_for(rng, kind, pos, seg, react, cues, paras)
        mood = _mood_now(seg, react, pos, unit)
        after_neg = _after_negative(segs, pos, unit)
        weights = _intent_weights(mix, seg, react, ahead, position, quote is not None, bool(slots) and _has_recent(slots, pos, unit),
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
                s["len"] = max(s["len"], len(m["text"]) + 2)
                meme_uses[m["id"]] = meme_uses.get(m["id"], 0) + 1
                if m["freshness"] == "fresh":
                    fresh_used += 1
                if s["intent"] == "meme":
                    s["source"] = "llm"
            elif s["intent"] == "meme":  # nothing fits: write it as a plain comment
                s["intent"] = "comment"
                s["source"] = "llm"

    slots.sort(key=lambda s: s["t"])
    for i, s in enumerate(slots, 1):
        s["id"] = f"d{i:05d}"

    # rule texts now, so fill packs can show them as context
    ctx_base = {"year": year}
    seg_by_id = {g["id"]: g for g in segs}
    for s in slots:
        if s["source"] == "rule" and s["intent"] != "reply":  # rule replies wait until they know what they answer
            ctx = dict(ctx_base, chars=_chars_for(s, char_names, seg_by_id, meta), quote=s.get("quote"))
            txt = rules.rule_text(rng, s, ctx, kind)
            if txt is None:
                s["source"] = "llm" if llm_share > 0 else "drop"
            else:
                s["text"] = txt

    slots = [s for s in slots if s["source"] != "drop"]
    packs = _group_packs(slots, pack_size)
    _assign_replies(rng, slots, unit)
    by_id = {s["id"]: s for s in slots}
    for s in slots:
        if s["source"] == "rule" and s["intent"] == "reply":
            target = by_id.get(s.get("reply_to") or "")
            s["reply_intent"] = target["intent"] if target else None
            s["text"] = rules.rule_text(rng, s, dict(ctx_base), kind) or "+1"
    result = {
        "version": 1, "kind": kind, "unit": unit, "seed": seed, "density": density, "llm_share": llm_share,
        "created": _dt.datetime.now().isoformat(timespec="seconds"),
        "audience": [{k: v for k, v in m.items() if k != "activity"} for m in audience],
        "slots": slots, "packs": packs,
    }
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
        (work / pk["file"]).write_text(render_fill_pack(work, result, pk, meta, segs, manifest), encoding="utf-8")
    n_llm = sum(1 for s in slots if s["source"] == "llm")
    by_intent: dict[str, int] = {}
    for s in slots:
        by_intent[s["intent"]] = by_intent.get(s["intent"], 0) + 1
    return {
        "plan": str(work / "plan.json"), "slots": len(slots), "ruleFilled": len(slots) - n_llm, "toWrite": n_llm,
        "audience": len(audience), "packs": [str(work / p["file"]) for p in packs], "byIntent": by_intent,
        "memeHints": sum(1 for s in slots if s.get("meme")), "freshMemeHints": fresh_used, "seed": seed,
        "next": "逐个阅读 fill/pack-XX.md，写出 fill/pack-XX.jsonl，然后运行 assemble 命令" if packs else "没有需要写的弹幕，直接运行 assemble",
    }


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


def _quote_for(rng, kind, pos, seg, react, cues, paras) -> str | None:
    if kind == "text":
        text = paras.get(int(pos))
        return rules.quote_fragment(rng, text) if text else None
    if react and react["type"] == "quote" and seg["quotes"]:
        return clip_quote(seg["quotes"][0])
    if kind == "video" and cues:
        near = cues_between(cues, pos - 5, pos - 0.2)
        near = [c for c in near if 2 <= len(c["text"]) and text_width(c["text"]) <= 24]
        if near:
            return near[-1]["text"]
    if seg["quotes"] and rng.random() < 0.5:
        return clip_quote(rng.choice(seg["quotes"]))
    return None


def _has_recent(slots, pos, unit) -> bool:
    last = slots[-1]["t"]
    return (pos - last) <= (12 if unit == "s" else 0.99)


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

    def __init__(self, audience: list[dict], unit: str, n_expected: int):
        self.audience = audience
        self.gap = 8.0 if unit == "s" else 1
        self.cap = max(6, int(math.ceil(0.04 * n_expected)))
        self.last: dict[int, float] = {}
        self.count: dict[int, int] = {}
        self.cum: dict[str, list[float]] = {}
        for intent in personas.INTENTS:
            acc, cum = 0.0, []
            for m in audience:
                acc += m["activity"] * personas.get(m["persona"])["intents"].get(intent, 0.12)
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
        "len": personas.sample_len(rng, user["persona"], intent),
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
        q = clip_quote(seg["quotes"][0]) if (beat["type"] == "quote" and seg["quotes"]) else quote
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


def _jitter(rng, t, unit, span1, lo, hi):
    if unit == "s":
        return min(span1 - 0.3, t + lo + rng.random() * (hi - lo))
    if unit == "page":
        return int(t) + rng.random() * 0.999
    return float(int(t))


def _chars_for(slot, char_names, seg_by_id=None, meta=None) -> list[str]:
    """Names (and nicknames) of the characters on screen in this slot's segment."""
    seg = (seg_by_id or {}).get(slot.get("seg"))
    if not seg or not seg.get("characters"):
        return char_names
    known = {c["name"]: c for c in (meta or {}).get("characters") or []}
    out: list[str] = []
    for name in seg["characters"]:
        c = known.get(name)
        if c:
            out += [n for n in (c.get("nicks") or []) if n and len(n) <= 8] + [c["name"]]
        elif len(name) <= 8:
            out.append(name)
    return out or char_names


def _char_names(meta) -> list[str]:
    names = []
    for c in meta.get("characters") or []:
        names.extend(c.get("nicks") or [])
        names.append(c["name"])
    return [n for n in names if n and len(n) <= 8]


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


def _assign_replies(rng, slots, unit):
    window = 12 if unit == "s" else 0.99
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
                w *= math.exp(-(s["t"] - p["t"]) / (6.0 if unit == "s" else 1.0))  # 楼上 is usually just above
                cands.append((p, w))
        if cands:
            total = sum(w for _, w in cands)
            r = rng.random() * total
            for p, w in cands:
                r -= w
                if r <= 0:
                    s["reply_to"] = p["id"]
                    break


# ============================================================ pack rendering

def render_fill_pack(work: Path, plan_data: dict, pack: dict, meta: dict, segs: list[dict], manifest: dict) -> str:
    unit = plan_data["unit"]
    kind = plan_data["kind"]
    slots = plan_data["slots"]
    by_id = {s["id"]: s for s in slots}
    audience = plan_data["audience"]
    t0, t1 = pack["t0"], pack["t1"]
    n_packs = len(plan_data["packs"])
    lines = [
        f"# 填写包 {pack['id']} / {n_packs:02d} · {fmt_pos(t0, unit)} – {fmt_pos(t1, unit)} · 需要写 {len(pack['slots'])} 条",
        "",
        f"作品：{meta.get('title', '')}　题材：{meta.get('genre', '')}　圈层：{'、'.join(meta.get('circles', []))}",
    ]
    if meta.get("synopsis"):
        lines.append(f"剧情概要：{meta['synopsis']}")
    if meta.get("characters"):
        lines.append("角色：" + "；".join(f"{c['name']}" + (f"（外号：{'/'.join(c['nicks'])}）" if c.get("nicks") else "") + (f" {c['desc']}" if c.get("desc") else "") for c in meta["characters"][:12]))
    if meta.get("audience"):
        lines.append(f"观众：{meta['audience']}")
    lines += [
        "",
        "你是这群网友本人，替每个编号写一条弹幕。写法规则见 `references/danmaku_style.md`，要点：",
        "- 像真人在屏幕前随手打的字：短、口语、可以不完整，不加句号；**不要复述剧情、不要描述画面、不要写成影评**",
        "- 严格贴合该条的「人设」「意图」和「约字数」（±50%），同一时间段的人反应要有差异",
        "- 「可用梗」只是建议：贴合画面就用（可以变形），不贴合就换个更合适的梗或干脆不用，别硬塞；不解释梗",
        "- 「回复」要接住被回复那条",
        "- 实在写不出好的可以给空字符串跳过（≤10%）",
        "",
        "## 片段笔记",
    ]
    for s in segs:
        if s["end"] < t0 - (5 if unit == "s" else 0) or s["start"] > t1 + (5 if unit == "s" else 0):
            continue
        beats = "；".join(f"{fmt_pos(b['t'], unit)} {b['type']}({b['intensity']}) {b['note']}" for b in s["beats"])
        line = f"- [{fmt_pos(s['start'], unit)}–{fmt_pos(s['end'], unit)}] {s['summary']}（情绪 {s['mood']}）"
        if s["characters"]:
            line += f" 人物：{'、'.join(s['characters'])}"
        if s["quotes"]:
            line += f" 台词：{' / '.join(s['quotes'][:3])}"
        if beats:
            line += f" 爆点：{beats}"
        lines.append(line)
    used_personas = sorted({by_id[sid]["persona"] for sid in pack["slots"]})
    lines += ["", "## 人设"]
    lines += [f"- {personas.describe(pid)}" for pid in used_personas]
    lines += ["", "## 时间线（→ 开头的是你要写的；其余是已有弹幕，供参考和接话）", ""]
    pack_ids = set(pack["slots"])
    lo = t0 - (6 if unit == "s" else 0)
    for s in slots:
        if s["t"] < lo or s["t"] > t1:
            continue
        u = audience[s["user"]]
        if s["id"] in pack_ids:
            parts = [f"→ {s['id']}", fmt_pos(s["t"], unit), f"{personas.get(s['persona'])['name']}@{u['name']}",
                     personas.INTENT_LABELS[s["intent"]], f"约{s['len']}字"]
            if s.get("beat"):
                parts.append(f"反应：{s['beat']['note'] or s['beat']['type']}")
            if s.get("ahead"):
                parts.append(f"预警：{s['ahead']['note'] or s['ahead']['type']}（别直接剧透）")
            if s.get("meme"):
                m = s["meme"]
                parts.append(f"可用梗：{m['text']}（{m['meaning'] or m['use']}）")
            if s.get("reply_to"):
                tgt = by_id.get(s["reply_to"])
                ttxt = tgt.get("text") if tgt else None
                parts.append(f"回复 {s['reply_to']}" + (f"「{ttxt}」" if ttxt else "（同包内，先写它）"))
            lines.append(" | ".join(parts))
        elif s.get("text"):
            lines.append(f"  {fmt_pos(s['t'], unit)} {audience[s['user']]['name']}：{s['text']}")
    out_rel = pack["out"]
    lines += [
        "",
        f"## 输出：{out_rel}",
        "",
        "每行一个 JSON（JSONL），覆盖上面所有 → 编号，不要多写、不要改编号：",
        "",
        "```jsonl",
        f'{{"id": "{pack["slots"][0]}", "text": "弹幕内容"}}',
        "```",
    ]
    return "\n".join(lines) + "\n"
