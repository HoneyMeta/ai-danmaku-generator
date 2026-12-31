"""Library mode: the whole pipeline with an LLM key.

prepare → understand each pack (vision or subtitles/text) → meta → scenes
→ (optional) fresh memes → plan → fill packs → assemble (+ one rewrite round)
→ export. Finished steps are reused when you run it again on the same
work folder, so an interrupted run does not pay twice."""

from __future__ import annotations

import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import assembler as assemble_mod
from . import memes as memes_mod
from . import planner, ingest as prepare_mod, prompts, scenes as scenes_mod
from .exporters import export as export_mod, video_request
from .lang import Lang, folder_lang, get_lang, store_lang
from .llm import LLM, LLMConfig, LLMError, create
from .util import DanmakuError, parse_json_loose, parse_jsonl_text, read_json, read_jsonl, write_json, write_jsonl

Progress = Callable[[str, dict], None]


@dataclass
class GenerateResult:
    work_dir: Path
    danmaku: list[dict]
    files: dict = field(default_factory=dict)
    stats: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"workDir": str(self.work_dir), "count": len(self.danmaku), "files": self.files, "stats": self.stats, "warnings": self.warnings}


def _noop(stage: str, info: dict) -> None:
    pass


def generate(
    source: str | Path,
    *,
    llm: LLM | LLMConfig | None = None,
    work_dir: str | Path | None = None,
    density: str | float = "normal",
    formats: str | list[str] | None = None,
    seed: int | None = None,
    title: str | None = None,
    subs: str | Path | None = None,
    asr: bool = False,
    refresh_memes: bool | str = "auto",
    hot_url: str | None = None,
    fresh_memes: list[dict] | str | Path | None = None,
    fresh_ratio: float = 0.12,
    llm_share: float = 1.0,
    persona_mix: dict[str, float] | None = None,
    pack_size: int = 40,
    rewrite_rounds: int = 1,
    reuse: bool = True,
    chapters: str | list | None = None,
    pages: str | list | None = None,
    prepare_options: dict | None = None,
    export_options: dict | None = None,
    on_progress: Progress | None = None,
    existing: list[str | Path] | str | Path | None = None,
    lang: str | Lang | None = None,
) -> GenerateResult:
    """Generate danmaku for a video, novel (.txt/.md/.epub) or comic (folder/.cbz/.pdf/.epub).

    `chapters` ("3-5,8", "第12章-第15章") and `pages` ("10-24") take only a part of a long
    novel or comic; every part gets a work folder of its own.
    `existing`: real danmaku files the work already has (gap-fill); pass
    `export_options={"emit": "merged"}` to export them together with the new ones.
    `lang`: what the danmaku are written in, zh (default), en or ja; the work itself may be in any language.
    `formats="+mp4"` also burns the danmaku into the video, `"+overlay"` makes a transparent video of the
    danmaku alone; `export_options={"clip": "01:20-01:50"}` takes only that part."""
    say = on_progress or _noop
    model = llm if isinstance(llm, LLM) else create(llm)
    warnings: list[str] = []

    # 1. prepare (reused when the work folder already belongs to this source)
    src = Path(source).expanduser().resolve()
    guess = get_lang(lang) if lang else folder_lang(work_dir)
    part = prepare_mod.choose(src, (prepare_options or {}).get("kind"), chapters, pages, guess)
    tag = part["tag"] if part else ""
    work = Path(work_dir).expanduser().resolve() if work_dir else prepare_mod.default_work_dir(src, tag)
    old = work / "manifest.json"
    before = read_json(old) if old.exists() else {}
    had = folder_lang(work)
    lang = get_lang(lang) if lang else had
    if lang is not guess:  # chapter headings are found by the rules of the language
        part = prepare_mod.choose(src, (prepare_options or {}).get("kind"), chapters, pages, lang)
    same = reuse and before.get("source") == str(src) and before.get("part", "") == tag and not prepare_options and not subs
    if same and lang is not had:
        same = all((work / p["part"]).exists() for p in before["packs"])  # the packs still to be read are in the old language
        if same:  # the story notes may be in any language, but the characters need the names these viewers use
            write_json(old, store_lang(before, lang))
            (work / "scenes" / "meta.json").unlink(missing_ok=True)
    if same:
        say("prepare", {"source": str(src), "reused": True})
    else:
        say("prepare", {"source": str(src)})
        prepare_mod.prepare(src, work, **{"title": title, "subs": subs, "asr": asr, "part": part, "force": before.get("part", "") != tag, "lang": lang,
                                        **(prepare_options or {})})
        for f in (work / "scenes").glob("*.json"):
            f.unlink()
    manifest = read_json(work / "manifest.json")
    lang = folder_lang(work)
    kind = manifest["kind"]
    video_request(formats, (export_options or {}).get("clip"), manifest)  # a wrong clip should fail before the model is paid

    # 2. understand
    vision = model.config.has_vision
    if kind == "comic" and not vision:
        raise LLMError("漫画需要能看图的模型：claude / deepseek / qwen / doubao / glm / gemini 默认就能看图，其它服务商用 --vision-model 指定一个")
    if kind == "video" and not vision and manifest["subtitles"]["count"] == 0:
        raise LLMError("当前模型看不了图，视频也没有字幕：换一个支持视觉的模型，或用 subs= 提供字幕、asr=True 语音识别")
    if kind == "video" and not vision:
        warnings.append("当前模型不支持看图，视频理解只用了字幕")
    _understand(model, work, manifest, vision, say, lang)
    meta_path = work / "scenes" / "meta.json"
    if not (reuse and meta_path.exists()):
        _write_meta(model, work, manifest, say, lang)
    say("scenes", {})
    sc = scenes_mod.merge(work)
    warnings += sc.get("warnings", [])[:5]

    # 3. memes
    if fresh_memes:
        entries = read_jsonl(fresh_memes) if isinstance(fresh_memes, (str, Path)) else list(fresh_memes)
        memes_mod.add_fresh(entries, work, to_cache=True, lang=lang)
    if refresh_memes and not fresh_memes:
        circles = read_json(work / "scenes.json")["meta"].get("circles") or ["通用"]
        if refresh_memes is True or hot_url or _fresh_is_stale(lang):
            try:
                n = _collect_memes(model, work, circles, hot_url, say, lang, warnings)
                if n:
                    say("memes", {"added": n})
            except (LLMError, DanmakuError, OSError) as e:
                warnings.append(f"热梗刷新失败，只用内置梗库：{e}")

    # 4. plan
    say("plan", {"density": density})
    pl = planner.plan(work, density=density, seed=seed, llm_share=llm_share, fresh_ratio=fresh_ratio, pack_size=pack_size, persona_mix=persona_mix,
                      existing=existing)

    # 5. fill + assemble (+ rewrite)
    packs = read_json(work / "plan.json")["packs"]
    _fill(model, work, [(work / p["file"], work / p["out"], p["slots"]) for p in packs], "fill", say, lang)
    result = None
    for round_no in range(rewrite_rounds + 1):
        last = round_no == rewrite_rounds
        try:
            result = assemble_mod.assemble(work, allow_partial=last)
        except DanmakuError:
            if last:
                raise
            _fill_fix_packs(model, work, say, lang)
            continue
        if result["fixPacks"] and not last:
            say("rewrite", {"count": result["rejected"]})
            _fill_fix_packs(model, work, say, lang)
            continue
        break
    assert result is not None
    if result["missing"]:
        warnings.append(f"{result['missing']} 条没写出来，已跳过")

    # 6. export
    say("export", {})
    if result["total"] == 0 and (export_options or {}).get("emit", "new") == "new":
        warnings.append("已有的真实弹幕已经达到目标密度，没有新弹幕可导出；要导出真实弹幕用 export_options={'emit': 'merged'}")
        ex = {"files": {}, "warnings": []}
    else:
        ex = export_mod(work, formats, **{"on_progress": on_progress, **(export_options or {})})
    warnings += ex["warnings"]
    records = read_jsonl(work / "danmaku.jsonl")
    stats = dict(result["stats"], planned=pl["slots"], rejected=result["rejected"], ruleFallback=result["ruleFallback"])
    say("done", {"count": len(records)})
    return GenerateResult(work_dir=work, danmaku=records, files=ex["files"], stats=stats, warnings=warnings)


# ------------------------------------------------------------- understanding

def _understand(model: LLM, work: Path, manifest: dict, vision: bool, say: Progress, lang: Lang) -> None:
    kind = manifest["kind"]
    todo = [p for p in manifest["packs"] if not (work / p["part"]).exists()]
    if not todo:
        return

    def run(pack: dict) -> str:
        md = (work / pack["file"]).read_text(encoding="utf-8")
        images = [work / f for f in pack.get("images", [])] if vision else []
        user = prompts.understand_user(md, images_attached=len(images), vision=vision, kind=kind, lang=lang)
        data = _ask_json(model, prompts.understand_system(lang), user, images, lang)
        if isinstance(data, list):
            data = {"segments": data}
        if not isinstance(data, dict) or not data.get("segments"):
            raise LLMError(f"理解包 {pack['id']} 没有返回片段")
        write_json(work / pack["part"], data)
        return pack["id"]

    _parallel(model, todo, run, "understand", say)


def _write_meta(model: LLM, work: Path, manifest: dict, say: Progress, lang: Lang) -> None:
    say("meta", {})
    segs: list[dict] = []
    warn: list[str] = []
    for p in manifest["packs"]:
        part = scenes_mod.load_part(work / p["part"])
        segs += scenes_mod.normalize_segments(part.get("segments", []), manifest["unit"], warn)
    sample = ""
    if manifest["kind"] == "video" and (work / "subs.json").exists():
        sample = "\n".join(c["text"] for c in read_json(work / "subs.json")[:120])
    elif manifest["kind"] == "text":
        sample = "\n".join(p["text"] for p in read_json(work / "text.json")["paragraphs"][:40])
    data = _ask_json(model, prompts.meta_system(lang), prompts.meta_user(manifest, segs, sample, lang), [], lang)
    if not isinstance(data, dict):
        raise LLMError("作品信息不是 JSON 对象")
    write_json(work / "scenes" / "meta.json", data)


def _ask_json(model: LLM, system: str, user: str, images: list[Path], lang: Lang):
    text = model.complete(system, user, images or None, json_mode=True)
    try:
        return parse_json_loose(text)
    except (ValueError, DanmakuError):
        text = model.complete(system, user + "\n\n" + lang.t("p_json_again"), images or None, json_mode=True)
        return parse_json_loose(text)


# ---------------------------------------------------------------------- fill

def _fill(model: LLM, work: Path, jobs: list[tuple[Path, Path, list[str]]], stage: str, say: Progress, lang: Lang) -> None:
    jobs = [j for j in jobs if not j[1].exists()]
    if not jobs:
        return

    def run(job) -> str:
        md_path, out_path, ids = job
        md = md_path.read_text(encoding="utf-8")
        want = set(ids)
        got: dict[str, str] = {}
        for attempt in range(2):
            again = "\n" + lang.t("p_fill_again", got=len(got), want=len(want)) + "\n" if attempt else ""
            text = model.complete(prompts.fill_system(lang), prompts.fill_user(md, lang) + again)
            recs, _errs = parse_jsonl_text(text)
            for r in recs:
                sid = str(r.get("id", "")).strip()
                if sid in want and isinstance(r.get("text"), str):
                    got[sid] = r["text"]
            if len(got) >= 0.8 * len(want):
                break
        write_jsonl(out_path, [{"id": sid, "text": got[sid]} for sid in ids if sid in got])
        return md_path.stem

    _parallel(model, jobs, run, stage, say)


def _fill_fix_packs(model: LLM, work: Path, say: Progress, lang: Lang) -> None:
    jobs = []
    for md in sorted((work / "fill").glob("fix-*.md")):
        out = md.with_suffix(".jsonl")
        ids = re.findall(r"^→ (d\d{5})", md.read_text(encoding="utf-8"), flags=re.M)
        if ids:
            jobs.append((md, out, ids))
    _fill(model, work, jobs, "rewrite", say, lang)


def _parallel(model: LLM, items: list, fn, stage: str, say: Progress) -> None:
    total = len(items)
    say(stage, {"done": 0, "total": total})
    errors: list[str] = []
    workers = max(1, min(model.config.concurrency, total))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(fn, it): it for it in items}
        done = 0
        for fut in as_completed(futs):
            try:
                fut.result()
            except Exception as e:  # keep going; report together
                errors.append(str(e))
            done += 1
            say(stage, {"done": done, "total": total})
    if errors and len(errors) == total:
        raise LLMError(f"{stage} 全部失败：{errors[0]}")
    if errors and stage == "understand":
        raise LLMError(f"有 {len(errors)} 个理解包失败（已完成的会保留，重新运行会接着做）：{errors[0]}")


# --------------------------------------------------------------------- memes

def _fresh_is_stale(lang: Lang, days: int = 14) -> bool:
    import datetime as _dt
    fresh = memes_mod.load_fresh(None, lang=lang)
    if not fresh:
        return True
    newest = max(m.get("collected_at", "1970-01-01") for m in fresh)
    try:
        return (_dt.date.today() - _dt.date.fromisoformat(newest)).days > days
    except ValueError:
        return True


def _collect_memes(model: LLM, work: Path, circles: list[str], hot_url: str | None, say: Progress, lang: Lang, warnings: list[str]) -> int:
    say("memes", {"source": hot_url or "llm"})
    titles = _fetch_hot_titles(hot_url) if hot_url else None
    if titles and lang.code != "zh":  # a Chinese hot list says nothing about memes elsewhere
        titles = [t for t in titles if lang.fits(t)]
        if not titles:
            warnings.append(f"热榜里没有{lang.name}标题，这次没用它，只让模型整理{lang.name}梗")
    text = model.complete(prompts.memes_system(lang), prompts.memes_user(circles, titles, lang=lang))
    recs, _ = parse_jsonl_text(text)
    for r in recs:
        r.setdefault("source", "hot-list" if titles else "llm")
    if not recs:
        return 0
    return memes_mod.add_fresh(recs, work, to_cache=True, lang=lang)["added"]


def _fetch_hot_titles(url: str, limit: int = 150) -> list[str]:
    """Pull titles out of any hot-list JSON (e.g. a self-hosted DailyHotApi) or plain text."""
    req = urllib.request.Request(url, headers={"User-Agent": "ai-danmaku-generator"})
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read().decode("utf-8", "replace")
    titles: list[str] = []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return [ln.strip() for ln in raw.splitlines() if 2 <= len(ln.strip()) <= 60][:limit]

    def walk(x):
        if len(titles) >= limit:
            return
        if isinstance(x, dict):
            for k in ("title", "name", "word", "keyword", "query", "desc"):
                v = x.get(k)
                if isinstance(v, str) and 2 <= len(v) <= 60:
                    titles.append(v.strip())
                    break
            for v in x.values():
                if isinstance(v, (dict, list)):
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(data)
    seen = set()
    return [t for t in titles if not (t in seen or seen.add(t))]
