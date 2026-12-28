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
from .util import DanmakuError, clamp, fmt_pos, fmt_time, read_json, write_json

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


def contents(source: str | Path, kind: str | None = None) -> dict:
    """What the work consists of: {"kind", "title", "chapters": [{"title", "size", …}], "total"}; size = characters or pages."""
    src, kind = open_source(source, kind)
    if kind == "text":
        doc = textsrc.load_text(src)
        return {"kind": kind, "title": doc["title"], "chapters": textsrc.chapter_sizes(doc), "total": doc["chars"], "skipped": doc.get("skipped", []), "doc": doc}
    if kind == "comic":
        listing = comic_mod.list_pages(src)
        return {"kind": kind, "title": listing["title"], "chapters": listing["chapters"], "total": len(listing["pages"]), "skipped": [], "doc": listing}
    raise DanmakuError("视频没有章节；--chapters 只用于小说和漫画，--pages 只用于漫画")


def choose(source: str | Path, kind: str | None = None, chapters=None, pages=None) -> dict | None:
    """The wanted part of a long work as numbers: {"tag", "chapters" or "pages", "titles", "contents"}; None = all of it."""
    if not chapters and not pages:
        return None
    if chapters and pages:
        raise DanmakuError("--chapters 和 --pages 只能用一个")
    whole = contents(source, kind)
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
    pack_chars: int = 5000,
    pack_pages: int = 6,
    chapters: str | list | None = None,
    pages: str | list | None = None,
    force: bool = False,
    part: dict | None = None,
) -> dict:
    """`chapters` ("3-5,8", "第12章-第15章") and `pages` ("10-24") take only a part of a novel or comic; `part` is a finished choose() result."""
    src, kind = open_source(source, kind)
    part = part or choose(src, kind, chapters, pages)
    work = Path(out_dir).expanduser().resolve() if out_dir else default_work_dir(src, part["tag"] if part else "")
    _refuse_other_part(work, part, force)
    work.mkdir(parents=True, exist_ok=True)
    for sub in ("frames", "sheets", "understand", "pages"):
        d = work / sub
        if d.exists() and (force or sub in ("understand",)):
            shutil.rmtree(d)
    (work / "scenes").mkdir(exist_ok=True)

    if kind == "video":
        manifest = _prepare_video(src, work, title, interval, frames, cell_width, cols, rows, pack_sheets, subs, asr, asr_model, dedupe_threshold)
    elif kind == "text":
        manifest = _prepare_text(src, work, title, pack_chars, part)
    elif kind == "comic":
        manifest = _prepare_comic(src, work, title, pack_pages, part)
    else:
        raise DanmakuError(f"未知类型：{kind}")
    manifest["created"] = _dt.datetime.now().isoformat(timespec="seconds")
    manifest["work_dir"] = str(work)
    if part:
        manifest["part"] = part["tag"]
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
    return out


# --------------------------------------------------------------------- video

def _prepare_video(src, work, title, interval, n_frames, cell_width, cols, rows, pack_sheets, subs, asr, asr_model, dedupe_threshold) -> dict:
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

    cues, sub_info = _load_video_subs(src, work, info, subs, asr, asr_model)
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
        _write_video_pack(work, manifest, pk, cues, len(packs))
    return manifest


def _load_video_subs(src: Path, work: Path, info: dict, subs, asr: bool, asr_model: str) -> tuple[list[dict], dict]:
    if subs:
        cues = subtitles.load_subtitles(subs)
        return cues, {"source": "user", "file": str(subs), "count": len(cues)}
    side = subtitles.find_sidecar(src)
    if side:
        cues = subtitles.load_subtitles(side)
        if cues:
            return cues, {"source": "sidecar", "file": str(side), "count": len(cues)}
    stream = media.pick_subtitle_stream(info.get("subtitle_streams", []))
    if stream:
        out = media.extract_subtitle(src, stream["order"], work / "subs.embedded.srt")
        if out:
            cues = subtitles.load_subtitles(out)
            if cues:
                return cues, {"source": "embedded", "file": str(out), "count": len(cues), "lang": stream["lang"]}
    if asr and info.get("has_audio"):
        wav = media.extract_audio(src, work / "audio.wav")
        cues = subtitles.transcribe(wav, model_size=asr_model)
        return cues, {"source": "asr", "model": asr_model, "count": len(cues)}
    return [], {"source": "none", "count": 0}


def _write_video_pack(work: Path, manifest: dict, pack: dict, cues: list[dict], total: int) -> None:
    sheets = {s["id"]: s for s in manifest["sheets"]}
    frames = {f["idx"]: f for f in manifest["frames"]}
    lines = [
        f"# 理解包 {pack['id']} / {total:02d} · 视频 {fmt_time(pack['t0'])} – {fmt_time(pack['t1'])}",
        "",
        f"作品：{manifest['title']}（总时长 {fmt_time(manifest['duration'])}）",
        "",
        "逐张查看下面的联系表（每张是按时间顺序排列的帧，格子下方标注 `#帧号  时间`），结合字幕，",
        f"把 {fmt_time(pack['t0'])} – {fmt_time(pack['t1'])} 切成若干「片段」，记录发生了什么、情绪，以及观众会刷弹幕的「爆点」。",
        "",
        "## 联系表",
    ]
    for sid in pack["sheets"]:
        s = sheets[sid]
        lines += ["", f"### {sid} · {fmt_time(s['t0'])} – {fmt_time(s['t1'])}", f"图片：{(work / s['file']).as_posix()}"]
        lines.append("帧：" + " · ".join(f"#{i} {fmt_time(frames[i]['t'])}" for i in s["frames"]))
        n_dup = sum(1 for f in manifest["frames"] if f.get("dup_of") and f.get("sheet") == sid)
        if n_dup:
            lines.append(f"（另有 {n_dup} 帧和前一帧几乎一样，已省略：帧号不连续的地方是同一个画面持续了一段时间）")
        sc = subtitles.cues_between(cues, s["t0"], s["t1"])
        if sc:
            lines.append("字幕：")
            lines += [f"[{fmt_time(c['start'])}] {c['text']}" for c in sc]
        else:
            lines.append("字幕：（无）")
    lines += ["", _part_format("video", pack, manifest), ""]
    if int(pack["id"]) == total:
        lines += [_meta_format(manifest), ""]
    (work / pack["file"]).parent.mkdir(parents=True, exist_ok=True)
    (work / pack["file"]).write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------------- text

def _prepare_text(src: Path, work: Path, title, pack_chars: int, part: dict | None = None) -> dict:
    doc = part["contents"]["doc"] if part else textsrc.load_text(src)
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
    only = f"，这里只做其中 {len(part['chapters'])} 章" if part else ""
    total = len(packs)
    for i, pk in enumerate(packs, 1):
        pid = f"{i:02d}"
        t0, t1 = pk["paras"][0]["idx"], pk["paras"][-1]["idx"]
        meta = {"id": pid, "file": f"understand/pack-{pid}.md", "part": f"scenes/part-{pid}.json", "t0": t0, "t1": t1, "images": []}
        manifest["packs"].append(meta)
        lines = [
            f"# 理解包 {pid} / {total:02d} · 正文 P{t0} – P{t1}",
            "",
            f"作品：{manifest['title']}（共 {len(paras)} 段，约 {doc['chars']} 字{only}）",
            "",
            "阅读下面编号的段落，把它们分成若干「片段」（几段到十几段一组），记录剧情、情绪和读者会发段评的「爆点」。",
            "",
            "## 正文",
            "",
        ]
        chap_titles = {c["start"]: c["title"] for c in doc["chapters"]}
        for p in pk["paras"]:
            if p["idx"] in chap_titles:
                lines += [f"## 【{chap_titles[p['idx']]}】", ""]
            lines.append(f"[P{p['idx']}] {p['text']}")
        lines += ["", _part_format("text", meta, manifest), ""]
        if i == total:
            lines += [_meta_format(manifest), ""]
        (work / meta["file"]).parent.mkdir(parents=True, exist_ok=True)
        (work / meta["file"]).write_text("\n".join(lines), encoding="utf-8")
    return manifest


# --------------------------------------------------------------------- comic

def _prepare_comic(src: Path, work: Path, title, pack_pages: int, part: dict | None = None) -> dict:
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
    only = f"，原作共 {len(listing['pages'])} 页，这里只做其中一部分" if part else ""
    opens = {c["start"]: c["title"] for c in manifest.get("chapters", [])}
    groups = [pages[i : i + pack_pages] for i in range(0, len(pages), pack_pages)]
    for i, g in enumerate(groups, 1):
        pid = f"{i:02d}"
        meta = {"id": pid, "file": f"understand/pack-{pid}.md", "part": f"scenes/part-{pid}.json", "t0": g[0]["page"], "t1": g[-1]["page"], "images": [p["file"] for p in g]}
        manifest["packs"].append(meta)
        lines = [
            f"# 理解包 {pid} / {len(groups):02d} · 第 {meta['t0']} – {meta['t1']} 页",
            "",
            f"作品：{manifest['title']}（共 {len(pages)} 页{only}）",
            "",
            "逐页查看下面的漫画页面，按阅读顺序理解剧情，把页面分成若干「片段」，记录剧情、情绪和读者会刷弹幕的「爆点」。",
            "",
            "## 页面",
        ]
        for p in g:
            if p["page"] in opens:
                lines += ["", f"## 【{opens[p['page']]}】"]
            lines += ["", f"### 第 {p['page']} 页", f"图片：{(work / p['file']).as_posix()}"]
        lines += ["", _part_format("comic", meta, manifest), ""]
        if i == len(groups):
            lines += [_meta_format(manifest), ""]
        (work / meta["file"]).parent.mkdir(parents=True, exist_ok=True)
        (work / meta["file"]).write_text("\n".join(lines), encoding="utf-8")
    return manifest


# ------------------------------------------------------------------- formats

def _part_format(kind: str, pack: dict, manifest: dict) -> str:
    unit = manifest["unit"]
    a, b = fmt_pos(pack["t0"], unit), fmt_pos(pack["t1"], unit)
    if kind == "video":
        pos_hint = '"start"/"end"/"t" 用 "mm:ss" 字符串或秒数'
        example_pos = ('"00:00"', '"00:41"', '"00:12"')
        length_hint = "每个片段 15~60 秒"
    elif kind == "text":
        pos_hint = '"start"/"end"/"t" 填段落编号（整数，如 12 表示 P12）'
        example_pos = ("1", "8", "5")
        length_hint = "每个片段 3~15 段"
    else:
        pos_hint = '"start"/"end"/"t" 填页码（整数）'
        example_pos = ("1", "2", "2")
        length_hint = "每个片段 1~3 页"
    moods = " / ".join(MOODS)
    beats = " / ".join(BEAT_TYPES)
    return f"""## 输出：{pack['part']}

写一个 JSON 文件（只写 JSON，不要注释），覆盖 {a} – {b}，片段按顺序首尾相接，{length_hint}：

```json
{{"segments": [
  {{"start": {example_pos[0]}, "end": {example_pos[1]}, "summary": "一两句话：发生了什么（给弹幕作者看的剧情笔记）",
    "mood": "funny", "characters": ["角色名或外号"], "quotes": ["值得被复读的原台词"],
    "beats": [{{"t": {example_pos[2]}, "type": "funny", "note": "爆点是什么，观众会怎么反应", "intensity": 2}}]}}
]}}
```

- {pos_hint}
- `mood` 可选：{moods}
- `beats[].type` 可选：{beats}；`intensity` 1=小 2=中 3=名场面
- 爆点要具体（谁做了什么、哪句台词），这是弹幕密度和反应类型的依据；平淡的片段可以没有爆点
- `quotes` 只放原文里真的出现的台词/文字，没有就留空
- 没有字幕时，凭画面推断人物关系和剧情，不确定就写“疑似”"""


def _meta_format(manifest: dict) -> str:
    return """## 全部理解包读完后：scenes/meta.json

```json
{"title": "作品名", "genre": "题材，如 动画/喜剧、悬疑电影、都市小说", "synopsis": "三五句话的剧情概要",
 "characters": [{"name": "角色名", "nicks": ["观众会叫的外号"], "desc": "一句话人设"}],
 "circles": ["通用", "二次元"], "audience": "主要观众是谁，他们的笑点和梗", "tone": "整体基调",
 "source_material": "", "romance": false}
```

- `circles` 从这些里选 1~3 个：通用 / 二次元 / 游戏 / 影视 / 鬼畜 / 体育 / 科技 / 生活 / 音乐 / 小说 / 美食
- `source_material`：改编自哪部原著就写它的名字（如「原著小说《xxx》」），原创作品写空字符串 `""`。原著党弹幕看它
- `romance`：有感情线/CP 向内容写 `true`，没有写 `false`。嗑 CP 的弹幕看它
- 然后运行：`python scripts/danmaku.py scenes <工作目录>`"""
