"""Distribution statistics of a set of danmaku, shared by `check` (compare a
generated / merged set with real danmaku or with the plan) and
`plan --style-from` (tune the planner to measured lengths, colours and
positions). Every metric is reported on its own; there is no overall score."""

from __future__ import annotations

import math
from pathlib import Path

from .existing import parse_file
from .lang import Lang, get_lang, plan_lang
from .qc import dedupe_key
from .util import DanmakuError, read_json, read_jsonl

WHITE = 0xFFFFFF


# ------------------------------------------------------------------- basics

def load_set(path: str | Path) -> list[dict]:
    """Any danmaku file `plan --existing` reads (Bilibili XML, JSONL, ArtPlayer / DPlayer JSON)."""
    recs, _info = parse_file(path)
    return recs


def _length(r: dict, lang: Lang) -> int:
    text = r.get("text")
    if text:
        return lang.size(str(text).strip())
    return int(r.get("len") or 0)  # a planned slot not written yet: its length hint


def _pct(n: int, d: int) -> float | None:
    return round(100.0 * n / d, 1) if d else None


def _quantile(sorted_vals: list[int], q: float) -> float | None:
    if not sorted_vals:
        return None
    i = min(len(sorted_vals) - 1, max(0, int(math.ceil(q * len(sorted_vals))) - 1))
    return sorted_vals[i]


def same_language(records: list[dict], lang: Lang) -> bool:
    """Are most of these comments in the language of the danmaku? If not, lengths mean nothing (a Chinese line is one English word)."""
    return 2 * sum(1 for r in records if lang.fits(str(r.get("text", "")))) >= len(records)


def describe(records: list[dict], *, with_text: bool = True, lang: str | Lang = "zh") -> dict:
    """Length, colour, position, size and repetition statistics.

    `with_text=False` for planned slots, whose texts are mostly not written yet."""
    lang = get_lang(lang)
    n = len(records)
    lens = sorted(_length(r, lang) for r in records)
    out: dict = {"count": n}
    out["lenMean"] = round(sum(lens) / n, 1) if n else None
    out["lenMedian"] = _quantile(lens, 0.5)
    out["lenP90"] = _quantile(lens, 0.9)
    out["lenShortPct"] = _pct(sum(1 for x in lens if x <= lang.len_short), n)
    out["lenLongPct"] = _pct(sum(1 for x in lens if x >= lang.len_long), n)
    out["lenBuckets"] = {f"{a}+" if b >= 10**6 else f"{a}-{b}" if a < b else str(a): _pct(sum(1 for x in lens if a <= x <= b), n)
                         for a, b in lang.len_buckets}
    out["colorPct"] = _pct(sum(1 for r in records if int(r.get("color", WHITE)) & 0xFFFFFF != WHITE), n)
    out["topPct"] = _pct(sum(1 for r in records if int(r.get("mode", 1)) == 5), n)
    out["bottomPct"] = _pct(sum(1 for r in records if int(r.get("mode", 1)) == 4), n)
    out["smallPct"] = _pct(sum(1 for r in records if int(r.get("size", 25) or 25) < 25), n)
    if with_text:
        keys = [dedupe_key(str(r.get("text", "")), lang) for r in records]
        counts: dict[str, int] = {}
        for k in keys:
            if k:
                counts[k] = counts.get(k, 0) + 1
        out["repeatPct"] = _pct(sum(1 for k in keys if k and counts[k] >= 2), n)
        out["distinctPct"] = _pct(len(counts), n)
        first_text: dict[str, str] = {}
        for r, k in zip(records, keys):
            first_text.setdefault(k, str(r.get("text", "")).strip())
        top = sorted((c, k) for k, c in counts.items() if c >= 2)
        top.sort(key=lambda x: (-x[0], x[1]))
        out["topRepeats"] = [[first_text[k][: 40 if lang.words else 20], c] for c, k in top[:3]]
    else:
        out["repeatPct"] = out["distinctPct"] = None
        out["topRepeats"] = []
    return out


def pearson(a: list[float], b: list[float]) -> float | None:
    n = min(len(a), len(b))
    if n < 3:
        return None
    a, b = a[:n], b[:n]
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 0 or vb <= 0:
        return None
    return round(sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb), 2)


def window_counts(records: list[dict], kind: str, n_bins: int, window: int) -> list[int]:
    """Comments per window of `window` planning bins (seconds / paragraphs / pages)."""
    n_win = max(1, int(math.ceil(n_bins / window)))
    out = [0] * n_win
    for r in records:
        t = float(r["t"])
        i = int(t) if kind == "video" else int(t) - 1
        if 0 <= i < n_bins:
            out[i // window] += 1
        elif i == n_bins and kind == "video":  # t == duration
            out[-1] += 1
    return out


def check_window(kind: str, n_bins: int) -> int:
    """About 30 windows across the work, at least 2 s for video."""
    w = int(math.ceil(n_bins / 30.0)) or 1
    return max(2, w) if kind == "video" else max(1, w)


# --------------------------------------------------------------- style-from

def style_from(path: str | Path, lang: str | Lang = "zh") -> dict:
    """What `plan --style-from` feeds the planner, measured from real danmaku.
    `lang` is the language of the plan; danmaku in another one say nothing about lengths."""
    lang = get_lang(lang)
    recs = load_set(path)
    if len(recs) < 20:
        raise DanmakuError(f"参考弹幕只有 {len(recs)} 条，太少了，统计不出风格（至少 20 条）")
    d = describe(recs, lang=lang)
    return {"file": str(path), "count": d["count"], "medianLen": d["lenMedian"] if same_language(recs, lang) else None,
            "top": round((d["topPct"] or 0) / 100, 4), "bottom": round((d["bottomPct"] or 0) / 100, 4),
            "color": round((d["colorPct"] or 0) / 100, 4), "small": round((d["smallPct"] or 0) / 100, 4),
            "repeatPct": d["repeatPct"]}


# -------------------------------------------------------------------- check

METRICS = {  # -> its unit; the names are the m_* strings of the language
    "count": "", "rate": "", "densityR": "", "peakPct": "%", "refTimeR": "", "lenMean": "", "lenMedian": "", "lenP90": "",
    "lenShortPct": "%", "lenLongPct": "%", "lenBuckets": "", "colorPct": "%", "topPct": "%", "bottomPct": "%", "smallPct": "%",
    "repeatPct": "%", "distinctPct": "%", "topRepeats": "",
}


def _fmt(v, unit: str, lang: Lang) -> str:
    if v is None:
        return "-"
    if isinstance(v, dict):
        return " ".join(f"{k}:{'-' if x is None else x}%" for k, x in v.items())
    if isinstance(v, list):
        return lang.t("list").join(f"{t}×{c}" for t, c in v) or lang.t("c_none")
    return f"{v}{unit}"


def check(work: str | Path, *, reference: str | Path | None = None, which: str = "new", input_file: str | Path | None = None) -> dict:
    """Compare a danmaku set with real danmaku (`reference`) or with the plan.

    `which`: "new" = this work's generated danmaku.jsonl; "merged" = the real
    comments from `plan --existing` plus the generated ones. `input_file`
    checks any danmaku file instead (an exported XML, say)."""
    from .planner import target_curve

    work = Path(work)
    manifest = read_json(work / "manifest.json")
    if not (work / "scenes.json").exists():
        raise DanmakuError("缺少 scenes.json：先完成理解步骤并运行 scenes 命令")
    kind = manifest["kind"]
    span1 = float(manifest["span"][1])
    plan_data = read_json(work / "plan.json") if (work / "plan.json").exists() else {}
    lang = plan_lang(work, plan_data)
    tr = lang.t
    real = read_jsonl(work / "existing.jsonl") if plan_data.get("existing") and (work / "existing.jsonl").exists() else []
    if which not in ("new", "merged"):
        raise DanmakuError(f"未知的 --set：{which}（new / merged）")

    if input_file:
        records = load_set(input_file)
        label = Path(input_file).name
    else:
        if not (work / "danmaku.jsonl").exists():
            raise DanmakuError("还没有 danmaku.jsonl，先运行 assemble（或用 --input 指定要检查的弹幕文件）")
        records = read_jsonl(work / "danmaku.jsonl")
        if which == "merged":
            if not plan_data.get("existing"):
                raise DanmakuError("这个工作目录的 plan 没有用 --existing，没有可合并的真实弹幕")
            records = real + records
        label = tr("c_merged") if which == "merged" else tr("c_new")
    if not records:
        if real and which == "new" and not input_file:
            raise DanmakuError("没有新弹幕（真实弹幕已经达到目标密度）；检查真实弹幕加新弹幕用 --set merged")
        raise DanmakuError("要检查的弹幕是空的")

    curve = target_curve(work, plan_data.get("density", "normal"))
    bins = curve["bins"]
    n_bins = len(bins)
    window = check_window(kind, n_bins)
    inten = [sum(bins[i:i + window]) for i in range(0, n_bins, window)]
    peak_cut = sorted(inten, reverse=True)[max(0, int(math.ceil(len(inten) / 4)) - 1)] if inten else 0
    peak_idx = {i for i, v in enumerate(inten) if v >= peak_cut}

    if reference:
        comp = load_set(reference)
        if not comp:
            raise DanmakuError("参考弹幕是空的")
        against, comp_label, comp_text = "reference", tr("c_reference", x=Path(reference).name), True
    else:
        if not plan_data:
            raise DanmakuError("没有 plan.json：先运行 plan，或用 --reference 指定参考弹幕")
        comp = list(plan_data.get("slots", []))
        if which == "merged" and not input_file:
            comp = real + comp
        against, comp_label, comp_text = "plan", tr("c_plan"), False

    def measure(recs: list[dict], with_text: bool) -> dict:
        d = describe(recs, with_text=with_text, lang=lang)
        inside = [r for r in recs if _in_span(r, kind, span1)]
        wc = window_counts(inside, kind, n_bins, window)
        d["_windows"] = wc
        d["outside"] = len(recs) - len(inside)
        d["rate"] = _rate(len(inside), kind, span1)
        d["densityR"] = pearson([float(x) for x in wc], inten)
        d["peakPct"] = _pct(sum(c for i, c in enumerate(wc) if i in peak_idx), sum(wc))
        return d

    a = measure(records, True)
    b = measure(comp, comp_text)
    a["refTimeR"] = pearson([float(x) for x in a["_windows"]], [float(x) for x in b["_windows"]]) if reference else None
    b["refTimeR"] = None
    expected_peak = _pct(int(round(1000 * sum(v for i, v in enumerate(inten) if i in peak_idx))), int(round(1000 * sum(inten))))

    metrics = []
    lines = [tr("c_head", a=label, b=comp_label)]
    for key, u in METRICS.items():
        name = tr("m_" + key)
        va, vb = a.get(key), b.get(key)
        if key == "refTimeR" and not reference:
            continue
        row: dict = {"key": key, "name": name, "value": va, "compare": vb}
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)) and not isinstance(va, bool):
            row["delta"] = round(va - vb, 2)
        if key == "count" and (a["outside"] or b["outside"]):
            row["note"] = tr("c_outside", a=a["outside"], b=b["outside"])
        elif key == "peakPct":
            row["note"] = tr("c_peak", x=expected_peak)
        elif key == "refTimeR":
            row["note"] = tr("c_same_work")
        elif key == "rate":
            row["note"] = tr("c_rate_" + kind)
        elif against == "plan" and key.startswith("len"):
            row["note"] = tr("c_plan_len")
        metrics.append(row)
        line = tr("c_line", name=name, a=_fmt(va, u, lang), b=_fmt(vb, u, lang))
        if row.get("note") and key in ("count", "peakPct", "rate", "refTimeR"):
            line += tr("c_note", x=row["note"])
        lines.append(line)
    notes = []
    if against == "plan":
        notes.append(tr("c_no_reference"))
    elif not same_language(comp, lang):
        notes.append(tr("c_other_language"))
    if which == "merged" and against == "reference":
        notes.append(tr("c_includes_real"))
    return {"set": which if not input_file else "input", "against": against, "label": label, "compareLabel": comp_label,
            "count": len(records), "window": tr("c_win_" + kind, n=window), "metrics": metrics, "table": lines, "notes": notes,
            "next": tr("c_next")}


def _in_span(r: dict, kind: str, span1: float) -> bool:
    try:
        t = float(r["t"])
    except (KeyError, TypeError, ValueError):
        return False
    if kind == "video":
        return 0 <= t <= span1
    return 1 <= t < span1 + 1


def _rate(n: int, kind: str, span1: float) -> float | None:
    if span1 <= 0:
        return None
    if kind == "video":
        return round(n / (span1 / 60.0), 1)
    return round(n / span1, 2)
