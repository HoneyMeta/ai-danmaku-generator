"""Distribution statistics of a set of danmaku, shared by `check` (compare a
generated / merged set with real danmaku or with the plan) and
`plan --style-from` (tune the planner to measured lengths, colours and
positions). Every metric is reported on its own; there is no overall score."""

from __future__ import annotations

import math
from pathlib import Path

from .existing import parse_file
from .qc import dedupe_key
from .util import DanmakuError, read_json, read_jsonl

WHITE = 0xFFFFFF
LEN_BUCKETS = [(1, 3), (4, 6), (7, 10), (11, 15), (16, 25), (26, 10**6)]


# ------------------------------------------------------------------- basics

def load_set(path: str | Path) -> list[dict]:
    """Any danmaku file `plan --existing` reads (Bilibili XML, JSONL, ArtPlayer / DPlayer JSON)."""
    recs, _info = parse_file(path)
    return recs


def _length(r: dict) -> int:
    text = r.get("text")
    if text:
        return len(str(text).strip())
    return int(r.get("len") or 0)  # a planned slot not written yet: its length hint


def _pct(n: int, d: int) -> float | None:
    return round(100.0 * n / d, 1) if d else None


def _quantile(sorted_vals: list[int], q: float) -> float | None:
    if not sorted_vals:
        return None
    i = min(len(sorted_vals) - 1, max(0, int(math.ceil(q * len(sorted_vals))) - 1))
    return sorted_vals[i]


def describe(records: list[dict], *, with_text: bool = True) -> dict:
    """Length, colour, position, size and repetition statistics.

    `with_text=False` for planned slots, whose texts are mostly not written yet."""
    n = len(records)
    lens = sorted(_length(r) for r in records)
    out: dict = {"count": n}
    out["lenMean"] = round(sum(lens) / n, 1) if n else None
    out["lenMedian"] = _quantile(lens, 0.5)
    out["lenP90"] = _quantile(lens, 0.9)
    out["lenShortPct"] = _pct(sum(1 for x in lens if x <= 3), n)
    out["lenLongPct"] = _pct(sum(1 for x in lens if x >= 16), n)
    out["lenBuckets"] = {f"{a}-{b}" if b < 10**6 else f"{a}+": _pct(sum(1 for x in lens if a <= x <= b), n) for a, b in LEN_BUCKETS}
    out["colorPct"] = _pct(sum(1 for r in records if int(r.get("color", WHITE)) & 0xFFFFFF != WHITE), n)
    out["topPct"] = _pct(sum(1 for r in records if int(r.get("mode", 1)) == 5), n)
    out["bottomPct"] = _pct(sum(1 for r in records if int(r.get("mode", 1)) == 4), n)
    out["smallPct"] = _pct(sum(1 for r in records if int(r.get("size", 25) or 25) < 25), n)
    if with_text:
        keys = [dedupe_key(str(r.get("text", ""))) for r in records]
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
        out["topRepeats"] = [[first_text[k][:20], c] for c, k in top[:3]]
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

def style_from(path: str | Path) -> dict:
    """What `plan --style-from` feeds the planner, measured from real danmaku."""
    recs = load_set(path)
    if len(recs) < 20:
        raise DanmakuError(f"参考弹幕只有 {len(recs)} 条，太少了，统计不出风格（至少 20 条）")
    d = describe(recs)
    return {"file": str(path), "count": d["count"], "medianLen": d["lenMedian"],
            "top": round((d["topPct"] or 0) / 100, 4), "bottom": round((d["bottomPct"] or 0) / 100, 4),
            "color": round((d["colorPct"] or 0) / 100, 4), "small": round((d["smallPct"] or 0) / 100, 4),
            "repeatPct": d["repeatPct"]}


# -------------------------------------------------------------------- check

LABELS = [
    ("count", "条数", ""),
    ("rate", "密度", ""),
    ("densityR", "密度和剧情强度的相关系数 r", ""),
    ("peakPct", "最强 1/4 时段里的弹幕占比", "%"),
    ("refTimeR", "和参考弹幕的时间分布相关系数 r", ""),
    ("lenMean", "平均长度（字）", ""),
    ("lenMedian", "长度中位数", ""),
    ("lenP90", "长度 P90", ""),
    ("lenShortPct", "≤3 字的占比", "%"),
    ("lenLongPct", "≥16 字的占比", "%"),
    ("lenBuckets", "长度分布", ""),
    ("colorPct", "彩色弹幕占比", "%"),
    ("topPct", "顶部弹幕占比", "%"),
    ("bottomPct", "底部弹幕占比", "%"),
    ("smallPct", "小字号占比", "%"),
    ("repeatPct", "重复率（同一句出现两次以上的弹幕占比）", "%"),
    ("distinctPct", "不同文本占比", "%"),
    ("topRepeats", "最常重复的", ""),
]


def _fmt(v, unit: str) -> str:
    if v is None:
        return "-"
    if isinstance(v, dict):
        return " ".join(f"{k}:{'-' if x is None else x}%" for k, x in v.items())
    if isinstance(v, list):
        return "、".join(f"{t}×{c}" for t, c in v) or "（无）"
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
        label = "合并后（真实 + 新）" if which == "merged" else "新弹幕"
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
        against, comp_label, comp_text = "reference", f"参考（{Path(reference).name}）", True
    else:
        if not plan_data:
            raise DanmakuError("没有 plan.json：先运行 plan，或用 --reference 指定参考弹幕")
        comp = list(plan_data.get("slots", []))
        if which == "merged" and not input_file:
            comp = real + comp
        against, comp_label, comp_text = "plan", "计划", False

    def measure(recs: list[dict], with_text: bool) -> dict:
        d = describe(recs, with_text=with_text)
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
    lines = ["指标：" + label + " | " + comp_label]
    for key, name, u in LABELS:
        va, vb = a.get(key), b.get(key)
        if key == "refTimeR" and not reference:
            continue
        row: dict = {"key": key, "name": name, "value": va, "compare": vb}
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)) and not isinstance(va, bool):
            row["delta"] = round(va - vb, 2)
        if key == "count" and (a["outside"] or b["outside"]):
            row["note"] = f"超出作品范围、不计入密度的：{a['outside']} | {b['outside']}"
        elif key == "peakPct":
            row["note"] = f"完全按剧情强度分布时约为 {expected_peak}%"
        elif key == "refTimeR":
            row["note"] = "参考弹幕和这部作品是同一部时才有意义"
        elif key == "rate":
            row["note"] = {"video": "条/分钟", "text": "条/段", "comic": "条/页"}[kind]
        elif against == "plan" and key.startswith("len"):
            row["note"] = "计划这一列：已有文字的按文字算，待写的按约定字数算"
        metrics.append(row)
        line = f"{name}：{_fmt(va, u)} | {_fmt(vb, u)}"
        if row.get("note") and key in ("count", "peakPct", "rate", "refTimeR"):
            line += f"（{row['note']}）"
        lines.append(line)
    notes = []
    if against == "plan":
        notes.append("没给 --reference，和计划比：计划里待写的弹幕还没有文字，重复率等文字指标只有本组一列")
    if which == "merged" and against == "reference":
        notes.append("合并后的一组里本来就包含真实弹幕，和同一份真实弹幕比会偏像；看新弹幕的风格用 --set new")
    win_label = f"{window} 秒" if kind == "video" else (f"{window} 段" if kind == "text" else f"{window} 页")
    return {"set": which if not input_file else "input", "against": against, "label": label, "compareLabel": comp_label,
            "count": len(records), "window": win_label, "metrics": metrics, "table": lines, "notes": notes,
            "next": "逐项对照：差得多的指标可以调 --density、改写法或用 --style-from 参考真实弹幕再 plan"}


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
