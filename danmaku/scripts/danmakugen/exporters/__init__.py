"""Step 6 – export: danmaku.jsonl → player formats, screenshots and the HTML report."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from .. import media
from ..imaging import find_cjk_font
from ..lang import Lang, plan_lang
from ..util import DanmakuError, read_json, read_jsonl, write_json, write_jsonl
from . import ass as ass_mod
from . import bili_xml, html_report, shots as shots_mod, video as video_mod, web
from .video import VIDEO_FORMATS, parse_clip

ALL_FORMATS = ("xml", "ass", "artplayer", "dplayer", "json", "shots", "wall", "gif", "html")
DEFAULT_FORMATS = ("xml", "ass", "artplayer", "shots", "wall", "html")


def default_formats(kind: str) -> list[str]:
    return list(DEFAULT_FORMATS) if kind == "video" else ["json", "shots", "wall", "html"]


def parse_formats(value: str | list[str] | None, kind: str) -> list[str]:
    """`xml,html` = exactly these; `+gif` / `+gif,-ass` = the defaults plus / minus some; `all` = everything
    except the finished videos (mp4, overlay), which are slow and big and have to be named."""
    fmts = _asked_formats(value, kind)
    if kind != "video":
        fmts = [f for f in fmts if f not in ("ass", "gif", *VIDEO_FORMATS)]
    return fmts


def _asked_formats(value: str | list[str] | None, kind: str) -> list[str]:
    if not value:
        items: list[str] = []
    elif isinstance(value, str):
        items = [f.strip().lower() for f in value.split(",") if f.strip()]
    else:
        items = [str(f).strip().lower() for f in value]
    if not items:
        fmts = default_formats(kind)
    elif all(f[:1] in "+-" for f in items):
        fmts = default_formats(kind)
        for f in items:
            name = f[1:]
            if f[0] == "+" and name not in fmts:
                fmts.append(name)
            elif f[0] == "-" and name in fmts:
                fmts.remove(name)
    else:
        fmts = [f.lstrip("+") for f in items if not f.startswith("-")]
    if "all" in fmts:
        fmts = list(ALL_FORMATS) + [f for f in fmts if f in VIDEO_FORMATS]
    bad = [f for f in fmts if f not in ALL_FORMATS + VIDEO_FORMATS]
    if bad:
        raise DanmakuError(f"未知导出格式：{', '.join(bad)}（可选 {', '.join(ALL_FORMATS + VIDEO_FORMATS)}, all）")
    return fmts


def video_request(formats: str | list[str] | None, clip, manifest: dict) -> tuple[list[str], tuple[float, float] | None, list[str]]:
    """Which finished videos to make, of which part, and what to tell the user. Raises when nothing sensible can be done."""
    kind = manifest["kind"]
    videos = [f for f in VIDEO_FORMATS if f in _asked_formats(formats, kind)]
    span = parse_clip(clip, manifest.get("duration"))
    if kind != "video" and (videos or span):
        what = "、".join(videos + (["--clip"] if span else []))
        note = f"{what} 只用于视频，这部作品是{'漫画' if kind == 'comic' else '小说'}，没有视频可导"
        if videos and not parse_formats(formats, kind):
            raise DanmakuError(note + "。小说和漫画可以导出 json、shots、wall、html")
        return [], None, [note]
    if span and not videos:
        return [], None, ["--clip 只影响 mp4 和 overlay，这次没有选这两种格式，没有用上。加上 --formats +mp4 再导一次"]
    return videos, span, []


def export(work: str | Path, formats: str | list[str] | None = None, *, out_dir: str | Path | None = None,
           shots: int | None = None, font: str | None = None, gif_seconds: float = 6.0, ass_font: str | None = None,
           ass_scale: float = 1.0, ass_area: float = 1.0, shot_times: list[float] | None = None,
           gif_start: float | None = None, emit: str = "new", clip: str | tuple[float, float] | None = None,
           on_progress: video_mod.Progress | None = None) -> dict:
    """`emit`: "new" = only the generated comments; "merged" = the real comments
    given to `plan --existing` plus the generated ones (written to out/merged/ by default).
    `clip` ("01:20-01:50" or (80, 110)): only this part of the video for mp4 and overlay.
    `ass_font`: family name in the ASS file (default Microsoft YaHei, for English and Japanese danmaku Arial and Yu Gothic).
    `on_progress(stage, info)` is called while a video is encoded; stage is "mp4" or "overlay",
    info has done and total (seconds of video), percent and eta (seconds left)."""
    work = Path(work)
    manifest = read_json(work / "manifest.json")
    scenes = read_json(work / "scenes.json")
    if emit not in ("new", "merged"):
        raise DanmakuError(f"未知的 --emit：{emit}（new = 只导出新弹幕，merged = 真实弹幕加新弹幕）")
    if not (work / "danmaku.jsonl").exists():
        raise DanmakuError("还没有 danmaku.jsonl，先运行 assemble")
    records = read_jsonl(work / "danmaku.jsonl")
    plan_data = read_json(work / "plan.json") if (work / "plan.json").exists() else {}
    lang = plan_lang(work, plan_data)
    real = read_jsonl(work / "existing.jsonl") if plan_data.get("existing") and (work / "existing.jsonl").exists() else []
    if emit == "merged":
        if not plan_data.get("existing"):
            raise DanmakuError("这个工作目录的 plan 没有用 --existing，没有可合并的真实弹幕；去掉 --emit merged，或用 plan --existing 重新规划")
        records = sorted(real + records, key=lambda r: (float(r["t"]), r["id"]))
    if not records:
        if real:
            raise DanmakuError("没有新弹幕（真实弹幕已经达到目标密度）。要导出真实弹幕，用 --emit merged")
        raise DanmakuError("danmaku.jsonl 是空的")
    kind = manifest["kind"]
    fmts = parse_formats(formats, kind)
    videos, span, notes = video_request(formats, clip, manifest)
    out = Path(out_dir) if out_dir else (work / "out" / "merged" if emit == "merged" else work / "out")
    out.mkdir(parents=True, exist_ok=True)
    font_path = font if font and Path(font).exists() else None  # None → pick bold/regular system fonts per use
    seed = int(plan_data.get("seed", 0))
    stem = _safe_stem(manifest.get("title") or "danmaku")
    files: dict[str, str] = {}
    warnings: list[str] = list(notes)
    if font and not font_path:
        warnings.append(f"字体文件不存在：{font}，改用系统字体")
    if find_cjk_font(font_path, lang) is None and any(f in fmts for f in ("shots", "wall", "gif", *VIDEO_FORMATS)):
        warnings.append(f"没找到{lang.name}字体，截图和视频里的{lang.name}可能显示为方框或不显示；可用 --font 或环境变量 DANMAKU_FONT 指定")

    if emit == "merged":
        write_jsonl(out / "danmaku.jsonl", records)
    else:
        shutil.copyfile(work / "danmaku.jsonl", out / "danmaku.jsonl")
    files["jsonl"] = str(out / "danmaku.jsonl")
    if "xml" in fmts:
        ex_info = plan_data.get("existing") or {}
        sent = [int(r["sent"]) for r in real if isinstance(r.get("sent"), (int, float))]
        files["xml"] = str(bili_xml.write_bili_xml(records, out / f"{stem}.xml", seed=seed, chatid=ex_info.get("chatid", 0),
                                                   now=max(sent) if sent else None))
    info = _picture(manifest) if "ass" in fmts or videos else {}
    if "ass" in fmts:
        p, n = ass_mod.write_ass(records, out / f"{stem}.danmaku.ass", width=info["width"], height=info["height"],
                                 font=ass_font, font_scale=ass_scale, area=ass_area, lang=lang)
        files["ass"] = str(p)
        if n < len(records):
            warnings.append(f"ASS 里有 {len(records) - n} 条因为屏幕放不下被丢弃")
    if "artplayer" in fmts:
        files["artplayer"] = str(web.write_artplayer(records, out / "artplayer.json"))
    if "dplayer" in fmts:
        files["dplayer"] = str(web.write_dplayer(records, out / "dplayer.json"))
    if "json" in fmts:
        files["json"] = str(web.write_plain(records, out / "danmaku.json"))

    where = positions(manifest)
    if where:
        write_json(out / "positions.json", where)
        files["positions"] = str(out / "positions.json")

    shot_list: list[dict] = []
    wall_path = gif_path = None
    if "shots" in fmts or "wall" in fmts:
        shot_dir = out / "shots"
        if shot_dir.exists():
            for old in shot_dir.glob("shot-*.jpg"):
                old.unlink()
        try:
            if kind == "video":
                shot_list = shots_mod.video_shots(manifest["source"], records, manifest["duration"], shot_dir,
                                                  k=shots or 9, width=min(1280, int(manifest.get("width") or 1280)),
                                                  font_path=font_path, seed=seed, tmp_dir=work / "tmp" / "shots",
                                                  beats=shots_mod.all_beats(scenes), times=shot_times, lang=lang)
            elif kind == "comic":
                shot_list = shots_mod.comic_shots(work, manifest["pages"], records, shot_dir, k=shots or 6, font_path=font_path, lang=lang)
            else:
                tdoc = read_json(work / "text.json")
                shot_list = shots_mod.text_shots(tdoc["paragraphs"], tdoc["chapters"], records, shot_dir, k=shots or 3, font_path=font_path, seed=seed,
                                                 lang=lang)
            write_json(shot_dir / "shots.json", shot_list)
            files["shots"] = str(shot_dir)
        except Exception as e:  # screenshots are a bonus, never fatal
            warnings.append(f"截图失败：{e}")
    if "wall" in fmts and shot_list:
        cols = 3 if kind != "text" else 3
        wp = shots_mod.wall([out / "shots" / s["file"] for s in shot_list], out / "wall.jpg", cols=cols,
                            cell_w=640 if kind != "text" else 420, title=lang.t("s_wall", title=manifest.get("title"), n=len(records)),
                            font_path=font_path, lang=lang)
        if wp:
            wall_path = "wall.jpg"
            files["wall"] = str(wp)
    if "gif" in fmts and kind == "video":
        try:
            if gif_start is not None:
                start = min(max(0.0, float(gif_start)), max(0.0, manifest["duration"] - gif_seconds))
            else:
                start = shots_mod.best_gif_start(records, manifest["duration"], gif_seconds, beats=shots_mod.all_beats(scenes))
            gp = shots_mod.video_gif(manifest["source"], records, out / "preview.gif", start=start, seconds=gif_seconds,
                                     font_path=font_path, tmp_dir=work / "tmp" / "gif", lang=lang)
            gif_path = "preview.gif"
            files["gif"] = str(gp)
        except Exception as e:
            warnings.append(f"GIF 失败：{e}")
    if "html" in fmts:
        stats = None
        if emit == "new" and (work / "qc.json").exists():  # qc stats describe the generated comments only
            stats = read_json(work / "qc.json").get("stats")
        report_path = _write_html(work, out, manifest, scenes, records, shot_list, wall_path, gif_path, stats, lang)
        files["html"] = str(report_path)
    result = {"outDir": str(out), "count": len(records), "files": files, "warnings": warnings, "emit": emit}
    if real:
        n_real = sum(1 for r in records if r.get("source") == "existing")
        result["existing"] = n_real
        result["new"] = len(records) - n_real
    write_json(out / "export.json", result)
    tmp = work / "tmp"
    try:
        for fmt in videos:  # last, because they take long: everything else is already there if this is interrupted
            try:
                if "stored" not in info:
                    raise DanmakuError(f"找不到或打不开原视频 {manifest['source']}")
                p, notes = video_mod.export_video(fmt, records, out, stem, source=manifest["source"], info=info, tmp_dir=tmp / "video",
                                                  clip=span, font_path=font_path, font=ass_font, font_scale=ass_scale, area=ass_area,
                                                  on_progress=on_progress, lang=lang)
                files[fmt] = str(p)
                warnings += notes
            except Exception as e:  # like the screenshots: never at the cost of the other files
                warnings.append(f"{fmt} 导出失败：{e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if videos:
        write_json(out / "export.json", result)
    return result


def _picture(manifest: dict) -> dict:
    """Size, frame rate and sound of the source video. Measured again because folders prepared before 0.5.0
    have the size of a phone video lying on its side."""
    try:
        return media.probe(manifest["source"])
    except DanmakuError:  # moved away since: the ASS file only needs the size
        return {"width": int(manifest.get("width") or 1920), "height": int(manifest.get("height") or 1080)}


def positions(manifest: dict) -> dict | None:
    """Where the numbers in `t` are in the original: chapters, and for a comic the page files. None when there is nothing to tell."""
    chapters = [{"no": c.get("no", n), "title": c["title"], "start": c["start"], "end": c["end"], "source_start": c.get("source_start", c["start"])}
                for n, c in enumerate(manifest.get("chapters") or [], 1)]
    if manifest["kind"] == "video" or not (manifest.get("part") or len(chapters) > 1):
        return None
    out = {"unit": manifest["unit"], "chapters": chapters}
    if manifest["kind"] == "comic":
        out["pages"] = [{"page": p["page"], "source_page": p.get("source_page", p["page"]), "source": p["source"]} for p in manifest["pages"]]
    return out


def _write_html(work: Path, out: Path, manifest: dict, scenes: dict, records: list[dict], shot_list, wall_path, gif_path, stats, lang: Lang) -> Path:
    """The report lives in out/; frames and comic pages are referenced relative to it."""
    m = dict(manifest)
    if m["kind"] == "video":
        m["frames"] = [dict(f, file=_relpath(work / f["file"], out)) for f in manifest["frames"]]
    elif m["kind"] == "comic":
        m["pages"] = [dict(p, file=_relpath(work / p["file"], out)) for p in manifest["pages"]]
    report = out / "report.html"
    html_report.write_report(work, m, scenes, records, report, shots=shot_list,
                             wall=wall_path, gif=gif_path, stats=_report_stats(stats), lang=lang)
    return report


def _report_stats(stats: dict | None) -> dict | None:
    if not stats:
        return None
    return {"users": stats.get("users"), "avgLen": stats.get("avgLen"), "memes": stats.get("memes")}


def _relpath(target: Path, base: Path) -> str:
    import os
    try:
        return Path(os.path.relpath(target, base)).as_posix()
    except ValueError:
        return target.resolve().as_uri()


def _safe_stem(title: str) -> str:
    bad = '<>:"/\\|?*\n\r\t'
    s = "".join("_" if c in bad else c for c in str(title)).strip(" .")
    return s[:60] or "danmaku"
