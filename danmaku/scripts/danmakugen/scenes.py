"""Step 2 – merge and validate the understanding written by the assistant / LLM.

Inputs:  scenes/part-NN.json (one per understanding pack) + scenes/meta.json
Output:  scenes.json  {"meta": {...}, "segments": [...]} with numeric positions.
"""

from __future__ import annotations

import re
from pathlib import Path

from .ingest import BEAT_TYPES, MOODS
from .lang import get_lang
from .util import DanmakuError, fmt_pos, parse_json_loose, parse_time, read_json, write_json

CIRCLES = ["通用", "二次元", "游戏", "影视", "鬼畜", "体育", "科技", "生活", "音乐", "小说", "美食"]

_MOOD_ALIASES = {
    "happy": "funny", "comedy": "funny", "joy": "funny", "romantic": "sweet", "romance": "sweet", "love": "sweet",
    "excited": "hype", "exciting": "hype", "action": "hype", "fight": "hype", "horror": "scary", "fear": "scary",
    "suspense": "tense", "mystery": "tense", "calm": "daily", "normal": "daily", "neutral": "daily", "peaceful": "daily",
    "emotional": "touching", "moving": "touching", "warm": "touching", "cringe": "awkward", "weird": "absurd",
    "surprise": "twist", "shock": "twist", "reveal": "twist", "epic_": "epic", "disgusting": "gross", "rage": "angry",
}


def _norm_mood(v, allowed) -> str:
    s = str(v or "").strip().lower()
    if s in allowed:
        return s
    s = _MOOD_ALIASES.get(s, s)
    return s if s in allowed else ("daily" if "daily" in allowed else allowed[0])


def _pos(v, unit: str) -> float:
    if unit == "s":
        return round(parse_time(v), 3)
    s = re.sub(r"第|页|ページ|PAGE|^P\.?", "", str(v).strip().upper())  # P12, 第3页, page 3, 3ページ
    return float(int(float(s)))


def load_part(path: Path) -> dict:
    data = parse_json_loose(path.read_text(encoding="utf-8-sig"))
    if isinstance(data, list):
        data = {"segments": data}
    if not isinstance(data, dict) or "segments" not in data:
        raise DanmakuError(f"{path.name} 缺少 segments 字段")
    return data


def normalize_segments(raw_segments: list[dict], unit: str, warnings: list[str], where: str = "") -> list[dict]:
    segs: list[dict] = []
    for i, s in enumerate(raw_segments):
        try:
            start = _pos(s.get("start"), unit)
            end = _pos(s.get("end"), unit)
        except (TypeError, ValueError):
            warnings.append(f"{where} 第 {i + 1} 个片段的 start/end 无法解析，已跳过")
            continue
        if end < start:
            start, end = end, start
        beats = []
        for b in s.get("beats") or []:
            try:
                t = _pos(b.get("t", b.get("time", b.get("p", start))), unit)
            except (TypeError, ValueError):
                warnings.append(f"{where} 有一个爆点时间无法解析，已跳过")
                continue
            btype = _norm_mood(b.get("type"), BEAT_TYPES)
            try:
                intensity = int(b.get("intensity", 2))
            except (TypeError, ValueError):
                intensity = 2
            beats.append({"t": t, "type": btype, "note": str(b.get("note", "")).strip(), "intensity": max(1, min(3, intensity))})
        segs.append({
            "start": start, "end": end,
            "summary": str(s.get("summary", "")).strip(),
            "mood": _norm_mood(s.get("mood"), MOODS),
            "characters": [str(c) for c in (s.get("characters") or []) if str(c).strip()],
            "quotes": [str(q).strip() for q in (s.get("quotes") or []) if str(q).strip()],
            "beats": sorted(beats, key=lambda b: b["t"]),
        })
    return segs


def merge(work: str | Path, allow_partial: bool = False) -> dict:
    work = Path(work)
    manifest = read_json(work / "manifest.json")
    unit = manifest["unit"]
    warnings: list[str] = []
    missing: list[str] = []
    segments: list[dict] = []
    for pk in manifest["packs"]:
        part = work / pk["part"]
        if not part.exists():
            missing.append(pk["part"])
            continue
        data = load_part(part)
        segs = normalize_segments(data["segments"], unit, warnings, where=part.name)
        if not segs:
            warnings.append(f"{part.name} 没有有效片段")
        segments.extend(segs)
    if missing and not allow_partial:
        raise DanmakuError("还缺这些理解结果：" + "、".join(missing) + "（先读对应的 understand/pack-XX.md 写出来；只想用已完成部分可加 --allow-partial）")
    if not segments:
        raise DanmakuError("没有任何片段，无法继续")
    segments.sort(key=lambda s: (s["start"], s["end"]))
    span0, span1 = manifest["span"]
    # clamp, fix overlaps and gaps so segments tile the span
    for i, s in enumerate(segments):
        s["start"] = max(span0, min(s["start"], span1))
        s["end"] = max(s["start"], min(s["end"], span1))
        if i > 0 and s["start"] < segments[i - 1]["end"] and unit == "s":
            s["start"] = segments[i - 1]["end"]
            s["end"] = max(s["end"], s["start"])
    gaps = []
    for a, b in zip(segments, segments[1:]):
        gap = b["start"] - a["end"]
        if (unit == "s" and gap > 5) or (unit != "s" and gap > 1):
            gaps.append(f"{fmt_pos(a['end'], unit)} – {fmt_pos(b['start'], unit)}")
    if gaps:
        warnings.append("这些区间没有片段覆盖（不会有弹幕）：" + "，".join(gaps[:10]))
    beats_out = 0
    for i, s in enumerate(segments):
        s["id"] = f"g{i + 1:03d}"
        kept = []
        for b in s["beats"]:
            if s["start"] - 1 <= b["t"] <= s["end"] + 1:
                kept.append(b)
            else:
                beats_out += 1
        s["beats"] = kept
    if beats_out:
        warnings.append(f"{beats_out} 个爆点不在所属片段的时间范围内，已忽略")
    if unit == "s" and span1 > 0:
        n_beats_all = sum(len(s["beats"]) for s in segments)
        per_min = n_beats_all / max(1.0, span1 / 60.0)
        if per_min > 5:
            warnings.append(f"爆点偏密：平均每分钟 {per_min:.1f} 个（建议 1~3 个）。爆点太多，弹幕就分不出轻重，可以删掉 intensity 1 的小爆点")

    meta_path = work / "scenes" / "meta.json"
    if meta_path.exists():
        meta = parse_json_loose(meta_path.read_text(encoding="utf-8-sig"))
    else:
        if not allow_partial:
            raise DanmakuError("缺少 scenes/meta.json（作品名、题材、剧情概要、角色、circles），请按最后一个理解包末尾的格式写出")
        meta = {}
        warnings.append("缺少 scenes/meta.json，使用默认值")
    meta = normalize_meta(meta, manifest)
    result = {"version": 1, "kind": manifest["kind"], "unit": unit, "meta": meta, "segments": segments}
    write_json(work / "scenes.json", result)
    n_beats = sum(len(s["beats"]) for s in segments)
    return {
        "scenes": str(work / "scenes.json"), "segments": len(segments), "beats": n_beats,
        "missingParts": missing, "warnings": warnings,
        "next": "运行 plan 命令规划弹幕（可选先用 memes add 加入新采集的热梗）",
    }


def normalize_meta(meta: dict, manifest: dict) -> dict:
    chars = []
    for c in meta.get("characters") or []:
        if isinstance(c, str):
            chars.append({"name": c, "nicks": [], "desc": ""})
        elif isinstance(c, dict) and c.get("name"):
            nicks = c.get("nicks") or c.get("nick") or []
            if isinstance(nicks, str):
                nicks = [nicks]
            chars.append({"name": str(c["name"]), "nicks": [str(n) for n in nicks], "desc": str(c.get("desc", ""))})
    lang = get_lang(manifest.get("lang"))
    circles = [c for c in map(lang.circle_id, meta.get("circles") or []) if c in CIRCLES] or ["通用"]
    out = {
        "title": str(meta.get("title") or manifest.get("title") or ""),
        "genre": str(meta.get("genre", "")),
        "synopsis": str(meta.get("synopsis", "")),
        "characters": chars,
        "circles": circles,
        "audience": str(meta.get("audience", "")),
        "tone": str(meta.get("tone", "")),
    }
    # optional, unknown when missing: "" = original work, a name = adapted from it
    if "source_material" in meta:
        sm = meta.get("source_material")
        out["source_material"] = "" if sm in (None, False, "", "无", "原创", "none", "original", "なし", "オリジナル") else str(sm)
    if "romance" in meta:
        r = meta.get("romance")
        out["romance"] = r if isinstance(r, bool) else str(r).strip().lower() in ("true", "yes", "1", "有", "是", "あり", "はい")
    return out
