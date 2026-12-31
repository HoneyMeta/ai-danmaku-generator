"""Step 5 – assemble: merge written texts with rule texts, run QC, write
danmaku.jsonl (the canonical output) and a QC report. Rejected or missing
content slots are put into fix packs (fill/fix-NN.md) for a rewrite."""

from __future__ import annotations

import bisect
import datetime as _dt
import random
import re
from pathlib import Path

from . import qc, rules
from .lang import Lang, get_lang
from .planner import slot_line
from .util import DanmakuError, bigrams, jaccard, parse_jsonl_text, read_json, read_jsonl, write_json, write_jsonl

FIXABLE_BY_RULE = rules.RULE_CAPABLE


def load_fills(work: Path, lang: str | Lang = "zh") -> tuple[dict[str, str], list[str]]:
    """Read fill/pack-*.jsonl then fill/fix-*.jsonl (later files win)."""
    texts: dict[str, str] = {}
    errors: list[str] = []
    fill_dir = work / "fill"
    if not fill_dir.exists():
        return texts, errors
    files = sorted(fill_dir.glob("pack-*.jsonl")) + sorted(fill_dir.glob("fix-*.jsonl"))
    for f in files:
        recs, errs = parse_jsonl_text(f.read_text(encoding="utf-8-sig"))
        errors += [f"{f.name}: {e}" for e in errs]
        for r in recs:
            sid = str(r.get("id") or r.get("slot") or "").strip()
            if not sid:
                continue
            texts[sid] = rules.clean_llm_text(r.get("text", ""), lang)
    return texts, errors


def assemble(work: str | Path, *, allow_partial: bool = False, rule_fallback: bool = True, fix_pack_size: int = 40) -> dict:
    work = Path(work)
    plan = read_json(work / "plan.json")
    scenes = read_json(work / "scenes.json")
    seg_by_id = {s["id"]: s for s in scenes["segments"]}
    audience = plan["audience"]
    unit, kind = plan["unit"], plan["kind"]
    lang = get_lang(plan.get("lang"))
    dup_near, dup_of_real = lang.t("q_dup"), lang.t("q_dup_real")
    texts, parse_errors = load_fills(work, lang)
    rng = random.Random(plan["seed"] + 7)

    missing: list[dict] = []
    rejected: list[dict] = []
    skipped = 0
    fallback = 0
    final: list[dict] = []
    seen_recent: list[tuple[float, str, str]] = []  # (t, key, intent)

    char_names = []
    for c in scenes["meta"].get("characters") or []:
        char_names += [n for n in (c.get("nicks") or []) + [c["name"]] if lang.fits_name(n)]
    real = _RealIndex(read_jsonl(work / "existing.jsonl") if plan.get("existing") and (work / "existing.jsonl").exists() else [], unit, lang)
    dup_real = 0
    rules_only = plan.get("llm_share", 1.0) <= 0 and not allow_partial

    for s in plan["slots"]:
        if s["source"] == "rule":
            text = s.get("text") or ""
            src = "rule"
        elif s["id"] not in texts and rules_only and (alt := rules.rule_text(rng, s, {"chars": char_names, "quote": s.get("quote")}, kind, lang)):
            text, src = alt, "rule"  # the crowd at a strong beat is planned with lines to write, even with --rules-only
        else:
            if s["id"] not in texts:
                missing.append(s)
                continue
            text = qc.autofix(texts[s["id"]], lang)
            src = "llm"
            if not text:
                skipped += 1
                continue
            reason = qc.check(text, s, seg_by_id.get(s["seg"], {}).get("summary", ""), lang)
            if reason:
                rejected.append({"id": s["id"], "text": text, "reason": reason})
                if rule_fallback and s["intent"] in FIXABLE_BY_RULE:
                    alt = rules.rule_text(rng, s, {"chars": char_names, "quote": s.get("quote")}, kind, lang)
                    if alt:
                        text, src = alt, "rule-fallback"
                        fallback += 1
                    else:
                        continue
                else:
                    continue
        if not text:
            continue
        key = qc.dedupe_key(text, lang)
        window = 60 if unit == "s" else 1
        dup = False
        if s["intent"] not in ("quote", "laugh", "hype", "meta", "emotion", "question", "reply") and len(key) > lang.dup_exact:
            for (t0, k0, _i0) in reversed(seen_recent):
                if s["t"] - t0 > window:
                    break
                if k0 == key or (len(key) > lang.dup_similar and jaccard(bigrams(k0), bigrams(key)) >= 0.8):
                    dup = True
                    break
        if not dup and s["intent"] != "quote" and real.near_duplicate(s["t"], key):
            rejected.append({"id": s["id"], "text": text, "reason": dup_of_real})
            dup_real += 1
            continue
        if dup:
            rejected.append({"id": s["id"], "text": text, "reason": dup_near})
            continue
        seen_recent.append((s["t"], key, s["intent"]))
        u = audience[s["user"]]
        rec = {
            "id": s["id"], "t": s["t"], "text": text, "mode": s["mode"], "size": s["size"], "color": s["color"],
            "user": {"name": u["name"], "uid": u["uid"], "mid_hash": u["mid_hash"], "level": u["level"], "vip": u["vip"]},
            "persona": s["persona"], "intent": s["intent"], "source": src, "seg": s["seg"],
        }
        if s.get("meme") and _uses_meme(text, s["meme"]["text"], lang):
            rec["meme"] = s["meme"]["text"]
        if s.get("reply_to"):
            rec["reply_to"] = s["reply_to"]
        if kind == "text":
            rec["likes"] = _likes(rng, s)
        final.append(rec)

    if missing and not allow_partial:
        fixes = write_fix_packs(work, plan, scenes, missing, [], fix_pack_size)
        raise DanmakuError(
            f"还有 {len(missing)} 条没写（例如 {', '.join(m['id'] for m in missing[:5])}）。"
            f"已生成补写包：{', '.join(fixes)}；写完再运行 assemble，或加 --allow-partial 跳过"
        )

    final.sort(key=lambda r: (r["t"], r["id"]))
    write_jsonl(work / "danmaku.jsonl", final)
    rejected_llm = [r for r in rejected]
    fix_files = []
    rewrite_targets = [r for r in rejected if r["reason"] not in (dup_near, dup_of_real)]
    if rewrite_targets:
        by_id = {s["id"]: s for s in plan["slots"]}
        fix_files = write_fix_packs(work, plan, scenes, [by_id[r["id"]] for r in rewrite_targets], rewrite_targets, fix_pack_size)
    stats = summarize(final, plan, unit)
    report = {
        "created": _dt.datetime.now().isoformat(timespec="seconds"),
        "total": len(final), "planned": len(plan["slots"]), "missing": [m["id"] for m in missing],
        "skippedByWriter": skipped, "rejected": rejected_llm, "ruleFallback": fallback, "parseErrors": parse_errors,
        "stats": stats,
    }
    if plan.get("existing"):
        report["existing"] = len(real.records)
        report["duplicateOfExisting"] = dup_real
    write_json(work / "qc.json", report)
    if fix_files:
        nxt = "有被质检拦下的弹幕，可按 fill/fix-XX.md 重写到 fill/fix-XX.jsonl 再 assemble；或直接运行 export"
    elif not final and plan.get("existing"):
        nxt = "没有新弹幕（真实弹幕已经够了）；要导出真实弹幕可以 export --emit merged"
    elif plan.get("existing"):
        nxt = "运行 export 导出新弹幕；加 --emit merged 导出真实弹幕加新弹幕"
    else:
        nxt = "运行 export 生成 XML / ASS / HTML 报告 / 截图"
    out = {
        "danmaku": str(work / "danmaku.jsonl"), "total": len(final), "planned": len(plan["slots"]),
        "missing": len(missing), "rejected": len(rejected_llm), "ruleFallback": fallback, "skipped": skipped,
        "rejectedSamples": rejected_llm[:12], "fixPacks": fix_files, "parseErrors": parse_errors[:10],
        "stats": stats, "next": nxt,
    }
    if plan.get("existing"):
        out["existing"] = len(real.records)
        out["duplicateOfExisting"] = dup_real
    return out


DUP_REAL = get_lang("zh").t("q_dup_real")


class _RealIndex:
    """Real comments by time, for the near-duplicate check.

    Short lines (up to lang.dup_similar) may repeat real ones on purpose (复读 / 哈哈哈 / 前排). A longer
    line is dropped only when nearly the same line is already on screen nearby."""

    def __init__(self, records: list[dict], unit: str, lang: str | Lang = "zh"):
        self.records = sorted(records, key=lambda r: float(r["t"]))
        self.ts = [float(r["t"]) for r in self.records]
        self.keys = [qc.dedupe_key(str(r.get("text", "")), lang) for r in self.records]
        self.short = get_lang(lang).dup_similar
        self.window = 15.0 if unit == "s" else 0.0
        self.unit = unit

    def near_duplicate(self, t: float, key: str) -> bool:
        if len(key) <= self.short or not self.records:
            return False
        t = float(t)
        if self.unit == "s":
            lo, hi = t - self.window, t + self.window
        elif self.unit == "para":
            lo, hi = float(int(t)), float(int(t)) + 0.999
        else:
            lo, hi = float(int(t)), float(int(t)) + 0.9999
        a = bisect.bisect_left(self.ts, lo)
        b = bisect.bisect_right(self.ts, hi)
        kb = bigrams(key)
        for k0 in self.keys[a:b]:
            if k0 == key or (len(k0) > self.short and jaccard(bigrams(k0), kb) >= 0.8):
                return True
        return False


def _uses_meme(text: str, meme: str, lang: str | Lang = "zh") -> bool:
    """The writer may bend a meme (换字/变形) or skip it: count it as used when
    it is there or most of its bigrams are."""
    lang = get_lang(lang)
    if lang.words:  # the same letters are in every English line: compare words, and only the telling ones
        said, meant = (re.findall(r"[a-z0-9']+", x.lower()) for x in (text, meme.replace(lang.slot, " ")))
        rare = {w for w in meant if len(w) > 3}
        return bool(meant) and (f" {' '.join(meant)} " in f" {' '.join(said)} " or (len(rare) >= 2 and rare <= set(said)))
    core = meme.replace(lang.slot, "").replace("xx", "").strip("，,！!？? ")
    if not core:
        return False
    if core in text:
        return True
    b = bigrams(core)
    return len(b) >= 2 and len(b & bigrams(text)) / len(b) >= 0.6


def _likes(rng: random.Random, slot: dict) -> int:
    base = rng.paretovariate(1.3) - 1
    boost = 3.0 if slot["intent"] in ("roast", "meme", "knowledge") else 1.0
    return int(min(9999, base * 6 * boost))


def summarize(final: list[dict], plan: dict, unit: str) -> dict:
    by_intent: dict[str, int] = {}
    by_persona: dict[str, int] = {}
    by_source: dict[str, int] = {}
    size = get_lang(plan.get("lang")).size
    users = set()
    total_len = 0
    for r in final:
        by_intent[r["intent"]] = by_intent.get(r["intent"], 0) + 1
        by_persona[r["persona"]] = by_persona.get(r["persona"], 0) + 1
        by_source[r["source"]] = by_source.get(r["source"], 0) + 1
        users.add(r["user"]["uid"])
        total_len += size(r["text"])
    lengths = sorted(size(r["text"]) for r in final)
    return {
        "byIntent": by_intent, "byPersona": by_persona, "bySource": by_source, "users": len(users),
        "avgLen": round(total_len / max(1, len(final)), 1), "medianLen": lengths[len(lengths) // 2] if lengths else 0,
        "memes": sum(1 for r in final if r.get("meme")),
    }


def write_fix_packs(work: Path, plan: dict, scenes: dict, slots: list[dict], rejected: list[dict], size: int) -> list[str]:
    fill_dir = work / "fill"
    fill_dir.mkdir(exist_ok=True)
    for old in fill_dir.glob("fix-*.md"):
        old.unlink()
    reasons = {r["id"]: r for r in rejected}
    lang = get_lang(plan.get("lang"))
    t = lang.t
    seg_by_id = {s["id"]: s for s in scenes["segments"]}
    files = []
    existing = sorted(fill_dir.glob("fix-*.jsonl"))
    start_no = len(existing) + 1
    for n, i in enumerate(range(0, len(slots), size)):
        chunk = slots[i : i + size]
        no = f"{start_no + n:02d}"
        lines = [t("x_title", no=no, n=len(chunk)), "", t("x_rules", no=no), ""]
        for s in chunk:
            seg = seg_by_id.get(s["seg"], {})
            parts = slot_line(s, plan["audience"], plan["unit"], lang)
            if s.get("meme"):
                m = s["meme"]
                parts.append(t("x_meme", text=m["text"], meaning=m["meaning"], slot=t("x_slot") if lang.slot in m["text"] else ""))
            if seg.get("summary"):
                parts.append(t("x_story", x=seg["summary"]))
            r = reasons.get(s["id"])
            if r:
                parts.append(t("x_rejected", text=r["text"], reason=r["reason"]))
            lines.append(" | ".join(parts))
        (fill_dir / f"fix-{no}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        files.append(str(fill_dir / f"fix-{no}.md"))
    return files
