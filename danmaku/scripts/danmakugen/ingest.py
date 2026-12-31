"""Step 1 – prepare: turn a video / novel / comic into a work folder.

Video: probe → evenly spaced frame grabs → drop near-duplicates → 3×3 contact
sheets with "#frame mm:ss" labels → subtitles (user file, sidecar, embedded or
ASR) → understanding packs (markdown) for the assistant or the LLM.
Text: chapters + numbered paragraphs → packs of ~5k characters.
Comic: pages → packs of a few pages.
Long novels and comics: `chapters` lists the contents, prepare(chapters=, pages=) takes only a part.
"""

from __future__ import annotations

import datetime as _dt
import shutil
from pathlib import Path

from . import comic as comic_mod
from . import epub, media, selection, subtitles, textsrc
from .imaging import build_sheet, dhash, hamming
from .lang import Lang, folder_lang, get_lang, store_lang
from .util import DanmakuError, clamp, fmt_time, read_json, write_json

MOODS = ["funny", "touching", "sad", "sweet", "hype", "tense", "scary", "awkward", "absurd", "epic", "daily", "twist", "gross", "cute", "angry"]
BEAT_TYPES = MOODS + ["quote", "climax"]


def detect_kind(src: Path) -> str:
    if src.is_dir():
        if comic_mod.is_comic_input(src):
            return "comic"
        raise DanmakuError(f"文件夹里没有图片，无法当作漫画处理：{src}")
    ext = src.suffix.lower()
    if ext in media.VIDEO_EXTS:
        return "video"
    if ext in textsrc.TEXT_EXTS:
        return "text"
    if ext in comic_mod.IMAGE_EXTS | comic_mod.ARCHIVE_EXTS:
        return "comic"
    if ext in epub.EPUB_EXTS:
        with epub.Book(src) as book:
            return "comic" if book.is_comic() else "text"
    if ext in comic_mod.PDF_EXTS:
        if comic_mod.pdf_is_text(src):
            raise DanmakuError(f"{src.name} 是文字版 PDF，不是漫画。小说请换成 .epub 或 .txt（可以用 Calibre 转换）；确实要按图片一页一页处理，加 --kind comic")
        return "comic"
    hint = ""
    if ext in (".mobi", ".azw", ".azw3", ".fb2", ".docx", ".doc"):
        hint = "。请先转成 .epub 或 .txt，可以用 Calibre 转换"
    elif ext in (".cbr", ".rar", ".cb7", ".7z"):
        hint = "。请先解压成图片文件夹，或重新打包成 .zip/.cbz"
    raise DanmakuError(f"不支持的输入类型：{src.name}（支持视频、.txt/.md/.epub 小说、图片文件夹/.cbz/.pdf/.epub 漫画）{hint}")


def default_work_dir(src: Path, tag: str = "") -> Path:
    """`tag` keeps every part of a long work in a folder of its own: 书名.ch3-5.danmaku"""
    name = src.name if src.is_dir() else src.stem
    return src.parent / f"{name}{'.' + tag if tag else ''}.danmaku"


def open_source(source: str | Path, kind: str | None = None) -> tuple[Path, str]:
    src = Path(source).expanduser().resolve()
    if not src.exists():
        raise DanmakuError(f"找不到输入：{src}")
    return src, kind or detect_kind(src)


def contents(source: str | Path, kind: str | None = None, lang: str | Lang = "zh") -> dict:
    """What the work consists of: {"kind", "title", "chapters": [{"title", "size", …}], "total"}; size = characters or pages."""
    src, kind = open_source(source, kind)
    if kind == "text":
        doc = textsrc.load_text(src, lang)
        return {"kind": kind, "title": doc["title"], "chapters": textsrc.chapter_sizes(doc), "total": doc["chars"], "skipped": doc.get("skipped", []), "doc": doc}
    if kind == "comic":
        listing = comic_mod.list_pages(src)
        return {"kind": kind, "title": listing["title"], "chapters": listing["chapters"], "total": len(listing["pages"]), "skipped": [], "doc": listing}
    raise DanmakuError("视频没有章节；--chapters 只用于小说和漫画，--pages 只用于漫画")


def choose(source: str | Path, kind: str | None = None, chapters=None, pages=None, lang: str | Lang = "zh") -> dict | None:
    """The wanted part of a long work as numbers: {"tag", "chapters" or "pages", "titles", "contents"}; None = all of it."""
    if not chapters and not pages:
        return None
    if chapters and pages:
        raise DanmakuError("--chapters 和 --pages 只能用一个")
    whole = contents(source, kind, lang)
    if pages:
        if whole["kind"] != "comic":
            raise DanmakuError("--pages 只用于漫画；小说用 --chapters")
        numbers = selection.pick_pages(pages, whole["total"])
        return {"tag": f"p{selection.compact(numbers)}", "pages": numbers, "titles": [], "contents": whole}
    if not whole["chapters"]:
        raise DanmakuError("这部漫画没有分章的信息，请用 --pages 按页选（例子：--pages 10-24）")
    numbers = selection.pick_chapters(chapters, whole["chapters"])
    if not any(whole["chapters"][n - 1]["size"] for n in numbers):
        raise DanmakuError("选中的章节里没有正文")
    return {"tag": f"ch{selection.compact(numbers)}", "chapters": numbers, "titles": [whole["chapters"][n - 1]["title"] for n in numbers], "contents": whole}


def prepare(
    source: str | Path,
    out_dir: str | Path | None = None,
    *,
    kind: str | None = None,
    title: str | None = None,
    interval: float | None = None,
    frames: int | None = None,
    cell_width: int = 512,
    cols: int = 3,
    rows: int = 3,
    pack_sheets: int = 4,
    subs: str | Path | None = None,
    asr: bool = False,
    asr_model: str = "small",
    dedupe_threshold: int = 3,
    pack_chars: int | None = None,
    pack_pages: int = 6,
    chapters: str | list | None = None,
    pages: str | list | None = None,
    force: bool = False,
    part: dict | None = None,
    lang: str | Lang | None = None,
) -> dict:
    """`chapters` ("3-5,8", "第12章-第15章") and `pages` ("10-24") take only a part of a novel or comic; `part` is a finished choose() result.
    `lang`: what the danmaku are written in, zh, en or ja (default: what the work folder already has, else zh). The later steps read it from the folder."""
    src, kind = open_source(source, kind)
    asked = get_lang(lang) if lang else None
    guess = asked or folder_lang(out_dir)
    given, part = part, part or choose(src, kind, chapters, pages, guess)
    work = Path(out_dir).expanduser().resolve() if out_dir else default_work_dir(src, part["tag"] if part else "")
    lang = asked or folder_lang(work)
    if lang is not guess and not given:  # chapter headings are found by the rules of the language
        part = choose(src, kind, chapters, pages, lang)
    _refuse_other_part(work, part, force)
    work.mkdir(parents=True, exist_ok=True)
    for sub in ("frames", "sheets", "understand", "pages"):
        d = work / sub
        if d.exists() and (force or sub in ("understand",)):
            shutil.rmtree(d)
    (work / "scenes").mkdir(exist_ok=True)

    if kind == "video":
        manifest = _prepare_video(src, work, title, interval, frames, cell_width, cols, rows, pack_sheets, subs, asr, asr_model, dedupe_threshold, lang)
    elif kind == "text":
        manifest = _prepare_text(src, work, title, pack_chars or lang.pack_chars, part, lang)
    elif kind == "comic":
        manifest = _prepare_comic(src, work, title, pack_pages, part, lang)
    else:
        raise DanmakuError(f"未知类型：{kind}")
    manifest["created"] = _dt.datetime.now().isoformat(timespec="seconds")
    manifest["work_dir"] = str(work)
    if part:
        manifest["part"] = part["tag"]
    store_lang(manifest, lang)
    write_json(work / "manifest.json", manifest)
    return summary(manifest)


def _refuse_other_part(work: Path, part: dict | None, force: bool) -> None:
    """A folder given with --out may hold notes and comments for other chapters; paragraph numbers would no longer match."""
    old = work / "manifest.json"
    if not old.exists():
        return
    before, now = read_json(old).get("part", ""), part["tag"] if part else ""
    if before == now:
        return
    if not force:
        raise DanmakuError(f"这个工作目录里是另一部分内容（{before or '整部作品'}），现在要做的是 {now or '整部作品'}。请换一个 --out；确定要覆盖就加 --force")
    for name in ("scenes", "fill"):
        shutil.rmtree(work / name, ignore_errors=True)
    for name in ("scenes.json", "plan.json", "danmaku.jsonl", "qc.json", "existing.jsonl"):
        (work / name).unlink(missing_ok=True)


BIG_JOB = 20  # understanding packs


def summary(manifest: dict) -> dict:
    work = Path(manifest["work_dir"])
    out = {
        "kind": manifest["kind"],
        "title": manifest["title"],
        "workDir": str(work),
        "manifest": str(work / "manifest.json"),
        "span": manifest["span"],
        "unit": manifest["unit"],
        "packs": [str(work / p["file"]) for p in manifest["packs"]],
        "next": f"逐个阅读 understand/pack-XX.md，写出对应的 scenes/part-XX.json 和 scenes/meta.json，然后运行 scenes 命令。",
    }
    if manifest["kind"] == "video":
        out.update({
            "duration": round(manifest["duration"], 2),
            "resolution": f"{manifest['width']}x{manifest['height']}",
            "frames": len(manifest["frames"]),
            "uniqueFrames": sum(1 for f in manifest["frames"] if not f.get("dup_of")),
            "sheets": len(manifest["sheets"]),
            "subtitles": manifest["subtitles"],
        })
    elif manifest["kind"] == "text":
        out.update({"paragraphs": manifest["span"][1], "chapters": len(manifest["chapters"]), "chars": manifest["chars"]})
    else:
        out.update({"pages": manifest["span"][1]})
        if manifest.get("chapters"):
            out["chapters"] = len(manifest["chapters"])
    if manifest.get("part"):
        out["selected"] = [f"{c['no']} {c['title']}" for c in manifest.get("chapters", [])] or [f"原第 {p.get('source_page', p['page'])} 页" for p in manifest["pages"]]
        if len(out["selected"]) > 12:
            out["selected"] = out["selected"][:6] + ["……"] + out["selected"][-3:]
    if manifest.get("skipped"):
        out["skipped"] = manifest["skipped"]
    if manifest["kind"] != "video" and len(manifest["packs"]) > BIG_JOB:
        how = "chapters 命令看目录，再用 --chapters 3-5" if manifest.get("chapters") else "--pages 10-24"
        out["hint"] = f"内容很长，一共 {len(manifest['packs'])} 个理解包。只想先做一部分，可以用 {how} 选取"
    return store_lang(out, get_lang(manifest.get("lang")))


# --------------------------------------------------------------------- video

def _prepare_video(src, work, title, interval, n_frames, cell_width, cols, rows, pack_sheets, subs, asr, asr_model, dedupe_threshold, lang: Lang) -> dict:
    info = media.probe(src)
    duration = info["duration"]
    if n_frames:
        interval = duration / max(1, int(n_frames))
    if not interval:
        interval = clamp(duration / 120.0, 2.0, 20.0)
    times: list[float] = []
    t = min(interval / 2, max(0.0, duration - 0.5))
    while t < duration - 0.2:
        times.append(round(t, 3))
        t += interval
    if not times:
        times = [round(duration / 2, 3)]
    paths = [work / "frames" / f"f{i:04d}.jpg" for i in range(1, len(times) + 1)]
    media.extract_frames(src, times, paths, width=cell_width)

    frames: list[dict] = []
    kept_hash: int | None = None
    kept_idx: int | None = None
    kept_t = 0.0
    max_gap = max(20.0, 4 * interval)  # static shots still get a frame every so often
    for i, (t, p) in enumerate(zip(times, paths), 1):
        h = dhash(p)
        dup_of = None
        if kept_hash is not None and hamming(kept_hash, h) <= dedupe_threshold and t - kept_t < max_gap:
            dup_of = kept_idx
        else:
            kept_hash, kept_idx, kept_t = h, i, t
        frames.append({"idx": i, "t": t, "file": f"frames/{p.name}", "dup_of": dup_of})

    unique = [f for f in frames if not f["dup_of"]]
    per_sheet = cols * rows
    sheets: list[dict] = []
    for s_i in range(0, len(unique), per_sheet):
        chunk = unique[s_i : s_i + per_sheet]
        sid = f"S{len(sheets) + 1:03d}"
        out = work / "sheets" / f"{sid.lower()}.jpg"
        build_sheet([(work / f["file"], f"#{f['idx']}  {fmt_time(f['t'])}") for f in chunk], out, cols=cols, cell_width=min(cell_width, 512))
        # a sheet covers from its first frame to the next sheet's first frame
        t0 = 0.0 if not sheets else chunk[0]["t"] - interval / 2
        sheets.append({"id": sid, "file": f"sheets/{out.name}", "t0": round(max(0.0, t0), 3), "t1": 0.0, "frames": [f["idx"] for f in chunk]})
        for f in chunk:
            f["sheet"] = sid
    for i, s in enumerate(sheets):
        s["t1"] = round(sheets[i + 1]["t0"] if i + 1 < len(sheets) else duration, 3)
    # duplicates inherit the sheet of their original
    by_idx = {f["idx"]: f for f in frames}
    for f in frames:
        if f["dup_of"]:
            f["sheet"] = by_idx[f["dup_of"]].get("sheet")

    cues, sub_info = _load_video_subs(src, work, info, subs, asr, asr_model, lang)
    write_json(work / "subs.json", cues)

    packs: list[dict] = []
    for p_i in range(0, len(sheets), pack_sheets):
        group = sheets[p_i : p_i + pack_sheets]
        pid = f"{len(packs) + 1:02d}"
        packs.append({
            "id": pid, "file": f"understand/pack-{pid}.md", "part": f"scenes/part-{pid}.json",
            "t0": group[0]["t0"], "t1": group[-1]["t1"], "sheets": [s["id"] for s in group],
            "images": [s["file"] for s in group],
        })
    manifest = {
        "version": 1, "kind": "video", "unit": "s", "source": str(src),
        "title": title or info.get("title") or src.stem,
        "duration": duration, "width": info["width"], "height": info["height"], "fps": info["fps"],
        "span": [0.0, round(duration, 3)], "interval": interval,
        "frames": frames, "sheets": sheets, "subtitles": sub_info, "packs": packs,
    }
    for pk in packs:
        _write_video_pack(work, manifest, pk, cues, len(packs), lang)
    return manifest


def _load_video_subs(src: Path, work: Path, info: dict, subs, asr: bool, asr_model: str, lang: Lang) -> tuple[list[dict], dict]:
    if subs:
        cues = subtitles.load_subtitles(subs, lang)
        return cues, {"source": "user", "file": str(subs), "count": len(cues)}
    side = subtitles.find_sidecar(src, lang)
    if side:
        cues = subtitles.load_subtitles(side, lang)
        if cues:
            return cues, {"source": "sidecar", "file": str(side), "count": len(cues)}
    stream = media.pick_subtitle_stream(info.get("subtitle_streams", []), lang.sub_tracks)
    if stream:
        out = media.extract_subtitle(src, stream["order"], work / "subs.embedded.srt")
        if out:
            cues = subtitles.load_subtitles(out)
            if cues:
                return cues, {"source": "embedded", "file": str(out), "count": len(cues), "lang": stream["lang"]}
    if asr and info.get("has_audio"):
        wav = media.extract_audio(src, work / "audio.wav")
        cues = subtitles.transcribe(wav, model_size=asr_model, language=lang.asr)
        return cues, {"source": "asr", "model": asr_model, "count": len(cues)}
    return [], {"source": "none", "count": 0}


def _write_video_pack(work: Path, manifest: dict, pack: dict, cues: list[dict], total: int, lang: Lang) -> None:
    sheets = {s["id"]: s for s in manifest["sheets"]}
    frames = {f["idx"]: f for f in manifest["frames"]}
    t = lang.t
    a, b = fmt_time(pack["t0"]), fmt_time(pack["t1"])
    lines = [
        t("u_title_video", id=pack["id"], total=total, a=a, b=b),
        "",
        t("u_work_video", title=manifest["title"], duration=fmt_time(manifest["duration"])),
        "",
        t("u_intro_video", a=a, b=b),
        "",
        t("u_sheets"),
    ]
    for sid in pack["sheets"]:
        s = sheets[sid]
        lines += ["", f"### {sid} · {fmt_time(s['t0'])} – {fmt_time(s['t1'])}", t("u_image", path=(work / s["file"]).as_posix())]
        lines.append(t("u_frames") + " · ".join(f"#{i} {fmt_time(frames[i]['t'])}" for i in s["frames"]))
        n_dup = sum(1 for f in manifest["frames"] if f.get("dup_of") and f.get("sheet") == sid)
        if n_dup:
            lines.append(t("u_same_frames", n=n_dup))
        sc = subtitles.cues_between(cues, s["t0"], s["t1"])
        if sc:
            lines.append(t("u_subs"))
            lines += [f"[{fmt_time(c['start'])}] {c['text']}" for c in sc]
        else:
            lines.append(t("u_no_subs"))
    lines += ["", _part_format("video", pack, manifest, lang), ""]
    if int(pack["id"]) == total:
        lines += [t("u_meta"), ""]
    (work / pack["file"]).parent.mkdir(parents=True, exist_ok=True)
    (work / pack["file"]).write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------- text

def _prepare_text(src: Path, work: Path, title, pack_chars: int, part: dict | None, lang: Lang) -> dict:
    doc = part["contents"]["doc"] if part else textsrc.load_text(src, lang)
    if not doc["paragraphs"]:
        raise DanmakuError("文本里没有可用的段落")
    if part:
        doc = textsrc.select_chapters(doc, part["chapters"])
    write_json(work / "text.json", doc)
    paras = doc["paragraphs"]
    packs: list[dict] = []
    cur: list[dict] = []
    size = 0
    for p in paras:
        if cur and size + len(p["text"]) > pack_chars:
            packs.append({"paras": cur})
            cur, size = [], 0
        cur.append(p)
        size += len(p["text"])
    if cur:
        packs.append({"paras": cur})
    manifest = {
        "version": 1, "kind": "text", "unit": "para", "source": str(src), "title": title or doc["title"],
        "span": [1, len(paras)], "chapters": doc["chapters"], "chars": doc["chars"], "packs": [],
    }
    if doc.get("skipped") and not part:
        manifest["skipped"] = doc["skipped"]
    t = lang.t
    only = t("u_only_text", n=len(part["chapters"])) if part else ""
    total = len(packs)
    for i, pk in enumerate(packs, 1):
        pid = f"{i:02d}"
        t0, t1 = pk["paras"][0]["idx"], pk["paras"][-1]["idx"]
        meta = {"id": pid, "file": f"understand/pack-{pid}.md", "part": f"scenes/part-{pid}.json", "t0": t0, "t1": t1, "images": []}
        manifest["packs"].append(meta)
        lines = [
            t("u_title_text", id=pid, total=total, a=t0, b=t1),
            "",
            t("u_work_text", title=manifest["title"], paras=len(paras), chars=doc["chars"], only=only),
            "",
            t("u_intro_text"),
            "",
            t("u_text"),
            "",
        ]
        chap_titles = {c["start"]: c["title"] for c in doc["chapters"]}
        for p in pk["paras"]:
            if p["idx"] in chap_titles:
                lines += [t("u_chapter", title=chap_titles[p["idx"]]), ""]
            lines.append(f"[P{p['idx']}] {p['text']}")
        lines += ["", _part_format("text", meta, manifest, lang), ""]
        if i == total:
            lines += [t("u_meta"), ""]
        (work / meta["file"]).parent.mkdir(parents=True, exist_ok=True)
        (work / meta["file"]).write_text("\n".join(lines), encoding="utf-8")
    return manifest


# --------------------------------------------------------------------- comic

def _prepare_comic(src: Path, work: Path, title, pack_pages: int, part: dict | None, lang: Lang) -> dict:
    listing = part["contents"]["doc"] if part else comic_mod.list_pages(src)
    chapters = [dict(c, no=n) for n, c in enumerate(listing["chapters"], 1)]
    numbers = None
    if part and "chapters" in part:
        chapters = [c for c in chapters if c["no"] in part["chapters"]]
        numbers = [n for c in chapters for n in range(c["start"], c["end"] + 1)]
    elif part:
        numbers = part["pages"]
        chapters = [c for c in chapters if any(c["start"] <= n <= c["end"] for n in numbers)]
    pages = comic_mod.load_pages(src, work, listing=listing, numbers=numbers)
    manifest = {
        "version": 1, "kind": "comic", "unit": "page", "source": str(src), "title": title or listing["title"],
        "span": [1, len(pages)], "pages": pages, "packs": [],
    }
    if chapters:
        manifest["chapters"] = []
        for c in chapters:
            here = [p["page"] for p in pages if c["start"] <= p.get("source_page", p["page"]) <= c["end"]]
            manifest["chapters"].append({"title": c["title"], "start": here[0], "end": here[-1], "no": c["no"], "source_start": c["start"]})
    t = lang.t
    only = t("u_only_comic", n=len(listing["pages"])) if part else ""
    opens = {c["start"]: c["title"] for c in manifest.get("chapters", [])}
    groups = [pages[i : i + pack_pages] for i in range(0, len(pages), pack_pages)]
    for i, g in enumerate(groups, 1):
        pid = f"{i:02d}"
        meta = {"id": pid, "file": f"understand/pack-{pid}.md", "part": f"scenes/part-{pid}.json", "t0": g[0]["page"], "t1": g[-1]["page"], "images": [p["file"] for p in g]}
        manifest["packs"].append(meta)
        lines = [
            t("u_title_comic", id=pid, total=len(groups), a=meta["t0"], b=meta["t1"]),
            "",
            t("u_work_comic", title=manifest["title"], pages=len(pages), only=only),
            "",
            t("u_intro_comic"),
            "",
            t("u_pages"),
        ]
        for p in g:
            if p["page"] in opens:
                lines += ["", t("u_chapter", title=opens[p["page"]])]
            lines += ["", t("u_page", n=p["page"]), t("u_image", path=(work / p["file"]).as_posix())]
        lines += ["", _part_format("comic", meta, manifest, lang), ""]
        if i == len(groups):
            lines += [t("u_meta"), ""]
        (work / meta["file"]).parent.mkdir(parents=True, exist_ok=True)
        (work / meta["file"]).write_text("\n".join(lines), encoding="utf-8")
    return manifest


# ------------------------------------------------------------------- formats

_EXAMPLE = {"video": ('"00:00"', '"00:41"', '"00:12"'), "text": ("1", "8", "5"), "comic": ("1", "2", "2")}


def _part_format(kind: str, pack: dict, manifest: dict, lang: Lang) -> str:
    unit = manifest["unit"]
    start, end, t = _EXAMPLE[kind]
    return lang.t("u_part", part=pack["part"], a=lang.pos(pack["t0"], unit), b=lang.pos(pack["t1"], unit), length=lang.t("u_len_" + kind),
                  start=start, end=end, t=t, pos=lang.t("u_pos_" + kind), moods=" / ".join(MOODS), beats=" / ".join(BEAT_TYPES))
