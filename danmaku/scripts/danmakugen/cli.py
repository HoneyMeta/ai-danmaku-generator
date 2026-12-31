"""Command line. Every command prints one JSON object to stdout, so an AI
assistant can read the result and decide what to do next."""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from pathlib import Path

from . import __version__
from .util import DanmakuError, fmt_time


def _out(obj) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    sys.stdout.flush()


def _density(v: str):
    try:
        return float(v)
    except ValueError:
        return v


def _progress(stage: str, info: dict) -> None:
    labels = {"prepare": "准备素材", "understand": "理解作品", "meta": "整理作品信息", "scenes": "合并片段", "memes": "刷新热梗",
              "plan": "规划弹幕", "fill": "写弹幕", "rewrite": "返工", "export": "导出", "mp4": "压制 mp4", "overlay": "生成 overlay", "done": "完成"}
    extra = ""
    if "percent" in info:
        extra = f" {info['percent']}%（{fmt_time(info['done'])} / {fmt_time(info['total'])}）"
        if info.get("eta"):
            extra += f"，大约还要 {fmt_time(info['eta'])}"
    elif "total" in info:
        extra = f" {info.get('done', 0)}/{info['total']}"
    elif info.get("reused"):
        extra = "（沿用已有工作目录）"
    elif "count" in info:
        extra = f" {info['count']} 条"
    sys.stderr.write(f"[danmaku] {labels.get(stage, stage)}{extra}\n")
    sys.stderr.flush()


# ------------------------------------------------------------------ commands

def cmd_doctor(a) -> dict:
    from . import media
    from .imaging import find_cjk_font
    from .llm import PRESETS
    out: dict = {"version": __version__, "python": platform.python_version(), "platform": platform.platform()}
    try:
        out["ffmpeg"] = media.ffmpeg_exe()
    except DanmakuError as e:
        out["ffmpeg"] = None
        out["ffmpegHint"] = str(e)
    if out["ffmpeg"]:
        from .exporters.video import NEEDS
        for fmt, needs in NEEDS.items():
            try:
                media.ffmpeg_with(*needs)
                out[fmt] = True
            except DanmakuError as e:
                out[fmt] = False
                out[f"{fmt}Hint"] = str(e)
    out["cjkFont"] = find_cjk_font(a.font)
    if not a.font:
        out["japaneseFont"] = find_cjk_font(lang="ja")
    for mod, key in (("PIL", "pillow"), ("imageio_ffmpeg", "imageioFfmpeg"), ("pypdfium2", "pypdfium2"), ("faster_whisper", "fasterWhisper"), ("anthropic", "anthropic")):
        try:
            m = __import__(mod)
            out[key] = getattr(m, "__version__", "ok")
        except ImportError:
            out[key] = None
    keys = []
    for name, p in PRESETS.items():
        if any(os.environ.get(e) for e in p.key_envs):
            keys.append(name)
    out["llmKeysFound"] = keys
    if os.environ.get("DANMAKU_LLM_BASE_URL"):
        out["llmCustomBaseUrl"] = os.environ["DANMAKU_LLM_BASE_URL"]
    out["ok"] = bool(out["ffmpeg"] and out["pillow"])
    if a.llm or a.provider or a.api_key or a.base_url or a.model or a.vision_model:
        from .llm.selftest import check
        out["llm"] = check(_llm_config(a))
        if out["ok"] and not out["llm"]["ok"]:
            out["ok"] = False
            out["next"] = "本机环境没问题，模型服务没通：看 llm 里的 error"
            return out
    out["next"] = ("助手模式：python scripts/danmaku.py prepare <视频/小说/漫画>；"
                   "代码/命令行模式：python scripts/danmaku.py run <输入> --provider <服务商> --api-key <key>")
    return out


def cmd_chapters(a) -> dict:
    from .ingest import contents
    whole = contents(a.input, a.kind, a.lang or "zh")
    unit = "字" if whole["kind"] == "text" else "页"
    rows = [f"{n} {c['title']}（{c['size']} {unit}）" for n, c in enumerate(whole["chapters"], 1)]
    out = {"kind": whole["kind"], "title": whole["title"], "total": f"{whole['total']} {unit}", "count": len(rows)}
    if a.find:
        from .selection import normalize
        rows = [r for r in rows if normalize(a.find) in normalize(r)]
        out["found"] = len(rows)
    if a.limit and len(rows) > a.limit:
        out["chapters"] = rows[: a.limit]
        out["more"] = f"还有 {len(rows) - a.limit} 章没列出：加 --limit 0 全部列出，或用 --find 关键词 查找"
    else:
        out["chapters"] = rows
    if whole["skipped"]:
        out["skipped"] = whole["skipped"]
    out["next"] = ("没有分章的信息，用 prepare --pages 10-24 按页选" if whole["kind"] == "comic" and not whole["chapters"] else
                   "只做一部分：prepare --chapters 3-5,8（编号就是上面每行开头的数字），也可以写标题：--chapters 第12章-第15章")
    return out


def cmd_prepare(a) -> dict:
    from .ingest import prepare
    return prepare(a.input, a.out, kind=a.kind, title=a.title, interval=a.interval, frames=a.frames, subs=a.subs,
                   asr=a.asr, asr_model=a.asr_model, pack_sheets=a.pack_sheets, pack_chars=a.pack_chars,
                   pack_pages=a.pack_pages, chapters=a.chapters, pages=a.pages, force=a.force, lang=a.lang)


def cmd_scenes(a) -> dict:
    from .scenes import merge
    return merge(a.work, allow_partial=a.allow_partial)


def cmd_memes(a) -> dict:
    from . import memes
    from .lang import folder_lang, get_lang, store_lang
    work = getattr(a, "work", None)
    lang = get_lang(a.lang) if a.lang else folder_lang(work)
    if a.action == "stats":
        lib = memes.load_library(work, lang=lang)
        fresh = memes.load_fresh(work, lang=lang)
        out = memes.stats(lib)
        out["circles"] = dict(zip(lang.circle_names(out["circles"]), out["circles"].values()))
        out["freshNewest"] = max((m.get("collected_at", "") for m in fresh), default=None)
        out["cache"] = str(memes.cache_file(lang))
        return store_lang(out, lang)
    if a.action == "search":
        return {"hits": memes.search(memes.load_library(work, lang=lang), a.query, a.limit)}
    if a.action == "list":
        lib = memes.load_fresh(work, lang=lang) if a.fresh else memes.load_library(work, lang=lang)
        return {"total": len(lib), "memes": [{"text": m["text"], "meaning": m["meaning"], "freshness": m["freshness"], "circles": lang.circle_names(m["circles"])}
                                             for m in lib[: a.limit]]}
    if a.action == "add":
        from .util import parse_jsonl_text
        raw = Path(a.file).read_text(encoding="utf-8-sig") if a.file else sys.stdin.read()
        recs, errs = parse_jsonl_text(raw)
        res = memes.add_fresh(recs, work, to_cache=not a.no_cache, lang=lang)
        res["parseErrors"] = errs[:10]
        return res
    raise DanmakuError(f"未知操作：{a.action}")


def cmd_plan(a) -> dict:
    from .planner import plan
    share = 0.0 if a.rules_only else a.llm_share
    style = None
    if a.style_from:
        from .lang import folder_lang
        from .stats import style_from
        style = style_from(a.style_from, a.lang or folder_lang(a.work))
    return plan(a.work, density=_density(a.density), seed=a.seed, llm_share=share, fresh_ratio=a.fresh_ratio, pack_size=a.pack_size,
                existing=a.existing or None, style=style, lang=a.lang)


def cmd_check(a) -> dict:
    from .stats import check
    return check(a.work, reference=a.reference, which=a.set, input_file=a.input)


def cmd_assemble(a) -> dict:
    from .assembler import assemble
    return assemble(a.work, allow_partial=a.allow_partial, rule_fallback=not a.no_rule_fallback)


def cmd_export(a) -> dict:
    from .exporters import export
    from .util import parse_time
    shot_times = [parse_time(x) for x in a.shot_times.split(",") if x.strip()] if a.shot_times else None
    gif_start = parse_time(a.gif_start) if a.gif_start else None
    return export(a.work, a.formats, out_dir=a.out, shots=a.shots, font=a.font, gif_seconds=a.gif_seconds,
                  shot_times=shot_times, gif_start=gif_start, emit=a.emit, clip=a.clip, on_progress=_progress)


def cmd_status(a) -> dict:
    work = Path(a.work)
    if not (work / "manifest.json").exists():
        return {"stage": "none", "next": "运行 prepare"}
    from .util import read_json
    man = read_json(work / "manifest.json")
    parts = [p["part"] for p in man["packs"]]
    done_parts = [p for p in parts if (work / p).exists()]
    st: dict = {"kind": man["kind"], "title": man["title"], "understandPacks": len(parts), "partsWritten": len(done_parts),
                "meta": (work / "scenes" / "meta.json").exists(), "scenes": (work / "scenes.json").exists(),
                "plan": (work / "plan.json").exists(), "danmaku": (work / "danmaku.jsonl").exists(),
                "exported": (work / "out" / "export.json").exists()}
    if man.get("lang"):
        st["lang"] = man["lang"]
    if st["plan"]:
        pl = read_json(work / "plan.json")
        if pl.get("existing"):
            st["existing"] = pl["existing"].get("kept")
        fills = [p for p in pl["packs"] if (work / p["out"]).exists()]
        st["fillPacks"] = len(pl["packs"])
        st["fillWritten"] = len(fills)
        st["fillMissing"] = [str(work / p["file"]) for p in pl["packs"] if not (work / p["out"]).exists()]
    if len(done_parts) < len(parts):
        st["next"] = "继续写理解结果：" + "、".join(str(work / p["file"]) for p in man["packs"] if not (work / p["part"]).exists())
    elif not st["meta"]:
        st["next"] = "写 scenes/meta.json，然后运行 scenes"
    elif not st["scenes"]:
        st["next"] = "运行 scenes"
    elif not st["plan"]:
        st["next"] = "运行 plan"
    elif st.get("fillMissing"):
        st["next"] = "继续写填写包：" + "、".join(st["fillMissing"][:5])
    elif not st["danmaku"]:
        st["next"] = "运行 assemble"
    elif not st["exported"]:
        st["next"] = "运行 export"
    else:
        st["next"] = "已完成，结果在 out/"
    return st


def _llm_config(a):
    from .llm import LLMConfig
    cfg = LLMConfig.from_env(provider=a.provider, api_key=a.api_key, base_url=a.base_url, model=a.model, vision_model=a.vision_model,
                             concurrency=getattr(a, "concurrency", None), temperature=getattr(a, "temperature", None))
    if a.no_vision:
        cfg.vision = False
    return cfg


def cmd_run(a) -> dict:
    from .auto import generate
    cfg = _llm_config(a)
    res = generate(a.input, llm=cfg, work_dir=a.out, density=_density(a.density), formats=a.formats, seed=a.seed, title=a.title,
                   subs=a.subs, asr=a.asr, refresh_memes=(False if a.no_memes else (True if a.refresh_memes else "auto")),
                   hot_url=a.hot_url, chapters=a.chapters, pages=a.pages, fresh_memes=a.memes_file, fresh_ratio=a.fresh_ratio, reuse=not a.fresh_run,
                   existing=a.existing or None, export_options={"emit": a.emit, "clip": a.clip}, lang=a.lang, on_progress=_progress)
    return res.to_dict()


# ---------------------------------------------------------------------- main

def _add_llm_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--provider", help="claude / deepseek / qwen / doubao / glm / gemini / kimi / openai / openrouter / siliconflow / ollama / custom")
    p.add_argument("--api-key", help="也可用环境变量 DANMAKU_LLM_API_KEY 或各家的 *_API_KEY")
    p.add_argument("--base-url", help="OpenAI 兼容接口地址（custom / 自建代理时用）")
    p.add_argument("--model", help="文本模型（默认用该厂商的推荐模型）")
    p.add_argument("--vision-model", help="看图模型（默认用该厂商的推荐模型）")
    p.add_argument("--no-vision", action="store_true", help="不看画面，只用字幕理解视频")


def _add_part_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--chapters", help="小说或分章的漫画：只做这几章，如 3-5,8 或 第12章-第15章（编号见 chapters 命令）")
    p.add_argument("--pages", help="漫画：只做这几页，如 10-24")


def _add_lang(p: argparse.ArgumentParser, more: str) -> None:
    p.add_argument("--lang", help="弹幕用什么语言写：zh 中文 / en 英文 / ja 日文。" + more)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="danmaku", description="给视频、小说、漫画生成弹幕")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("doctor", help="检查环境；加 --llm 再测一下模型服务通不通")
    d.add_argument("--font", help="检查指定的字体文件能否用于截图")
    d.add_argument("--llm", action="store_true", help="给模型服务发一次文字请求和一次看图请求（用量很小），确认 Key、模型名和看图都可用")
    _add_llm_args(d)
    d.set_defaults(fn=cmd_doctor)

    ch = sub.add_parser("chapters", help="列出小说或漫画的目录和编号，配合 --chapters 只做一部分")
    ch.add_argument("input", help="小说 .txt/.md/.epub，或漫画文件夹/.cbz/.zip/.pdf/.epub")
    ch.add_argument("--kind", choices=["text", "comic"])
    ch.add_argument("--find", help="只列标题里有这些字的章节")
    ch.add_argument("--limit", type=int, default=300, help="最多列多少章（默认 300，0 = 全部）")
    _add_lang(ch, "和 prepare 用同一个，英文、日文小说的章节标题才认得全")
    ch.set_defaults(fn=cmd_chapters)

    pr = sub.add_parser("prepare", help="抽帧/切分，生成理解包")
    pr.add_argument("input", help="视频文件，小说 .txt/.md/.epub，或漫画图片文件夹/.cbz/.zip/.pdf/.epub")
    _add_part_args(pr)
    _add_lang(pr, "默认 zh；工作目录会记住，后面的命令不用再写")
    pr.add_argument("--out", help="工作目录（默认放在输入旁边：<名字>.danmaku）")
    pr.add_argument("--kind", choices=["video", "text", "comic"])
    pr.add_argument("--title", help="作品名（默认取文件名；文件名是乱码或编号时建议给）")
    pr.add_argument("--interval", type=float, help="抽帧间隔秒数（默认按时长自动）")
    pr.add_argument("--frames", type=int, help="总抽帧数（覆盖 --interval）")
    pr.add_argument("--subs", help="字幕文件 .srt/.vtt/.ass")
    pr.add_argument("--asr", action="store_true", help="没有字幕时用 faster-whisper 识别语音")
    pr.add_argument("--asr-model", default="small", help="faster-whisper 模型（默认 small）")
    pr.add_argument("--pack-sheets", type=int, default=4, help="视频：每个理解包几张联系表（默认 4）")
    pr.add_argument("--pack-chars", type=int, help="小说：每个理解包多少字（默认 5000，--lang en 时 14000 个字母）")
    pr.add_argument("--pack-pages", type=int, default=6, help="漫画：每个理解包几页（默认 6）")
    pr.add_argument("--force", action="store_true", help="重新抽帧")
    pr.set_defaults(fn=cmd_prepare)

    sc = sub.add_parser("scenes", help="合并理解结果为 scenes.json")
    sc.add_argument("work", help="工作目录（prepare 输出的 <名字>.danmaku）")
    sc.add_argument("--allow-partial", action="store_true", help="有理解包没写也继续")
    sc.set_defaults(fn=cmd_scenes)

    me = sub.add_parser("memes", help="梗库：stats / list / search / add")
    me_sub = me.add_subparsers(dest="action", required=True)
    m1 = me_sub.add_parser("stats", help="梗库统计：内置 + 全局缓存 + 工作目录里的新梗")
    m1.add_argument("work", nargs="?")
    m2 = me_sub.add_parser("list", help="列出梗")
    m2.add_argument("work", nargs="?")
    m2.add_argument("--fresh", action="store_true")
    m2.add_argument("--limit", type=int, default=50)
    m3 = me_sub.add_parser("search", help="按文字搜梗")
    m3.add_argument("query")
    m3.add_argument("--work")
    m3.add_argument("--limit", type=int, default=20)
    m4 = me_sub.add_parser("add", help="加入新采集的热梗（JSONL）")
    m4.add_argument("work", nargs="?")
    m4.add_argument("--file", help="JSONL 文件；不给则从标准输入读")
    m4.add_argument("--no-cache", action="store_true", help="只写进工作目录，不写全局缓存")
    for m in (m1, m2, m3, m4):
        _add_lang(m, "默认跟工作目录，没给工作目录就是 zh")
    me.set_defaults(fn=cmd_memes)

    pl = sub.add_parser("plan", help="规划弹幕（时间、人、意图），生成填写包")
    pl.add_argument("work")
    pl.add_argument("--density", default="normal", help="sparse / normal / dense / flood，或数字（视频=每分钟条数，小说=每段，漫画=每页）")
    pl.add_argument("--seed", type=int, help="随机种子（同一种子 = 同样的时间轴和网友）")
    pl.add_argument("--fresh-ratio", type=float, default=0.12, help="新梗最多占内容弹幕的比例（默认 0.12）")
    pl.add_argument("--pack-size", type=int, default=40, help="每个填写包多少条（默认 40）")
    pl.add_argument("--llm-share", type=float, default=1.0, help="0=全部规则生成，1=默认，2=尽量都交给模型/助手写")
    pl.add_argument("--rules-only", action="store_true", help="不写任何内容弹幕，只用规则（最快，质量一般）")
    pl.add_argument("--existing", action="append", metavar="FILE",
                    help="补弹幕：作品已有的真实弹幕（B 站 XML / 本工具的 JSONL / ArtPlayer、DPlayer 的 JSON），可以给多次。"
                         "真实弹幕算进密度，只补和目标曲线的差额")
    pl.add_argument("--style-from", metavar="FILE", help="从一份真实弹幕里量出长度、彩色、顶部/底部、小字号的比例，按它来规划")
    _add_lang(pl, "默认用 prepare 时选的；在这里给就是换一种语言重新规划，理解结果不用重写")
    pl.set_defaults(fn=cmd_plan)

    asm = sub.add_parser("assemble", help="合并、质检，输出 danmaku.jsonl")
    asm.add_argument("work")
    asm.add_argument("--allow-partial", action="store_true", help="有填写包没写也先合并")
    asm.add_argument("--no-rule-fallback", action="store_true", help="没写的编号不要用规则补")
    asm.set_defaults(fn=cmd_assemble)

    ex = sub.add_parser("export", help="导出 XML / ASS / 截图 / HTML 报告")
    ex.add_argument("work")
    ex.add_argument("--formats", help="默认 视频=xml,ass,artplayer,shots,wall,html；小说/漫画=json,shots,wall,html。"
                                      "写 xml,html 只导这几种；写 +gif 或 +gif,-ass 在默认基础上增减；写 all 全部导出"
                                      "（可选 xml,ass,artplayer,dplayer,json,shots,wall,gif,html）。"
                                      "视频还可以加 +mp4（压好弹幕的成品视频）和 +overlay（透明背景、只有弹幕的 .mov，给剪辑软件用），"
                                      "这两种慢、文件大，不在默认和 all 里")
    ex.add_argument("--out", help="输出目录（默认 <工作目录>/out）")
    ex.add_argument("--shots", type=int, help="截图张数（默认 视频 9、漫画 6、小说 3）")
    ex.add_argument("--shot-times", help="视频截图时间点，逗号分隔，如 01:23,02:45,130（不给就自动挑爆点后的热闹时刻）")
    ex.add_argument("--clip", metavar="开始-结束", help="mp4 和 overlay 只做这一段，如 01:20-01:50；01:20- 表示一直到结尾")
    ex.add_argument("--font", help="截图、mp4 和 overlay 用的字体文件（默认自动找系统中文字体，也可设环境变量 DANMAKU_FONT）")
    ex.add_argument("--gif-seconds", type=float, default=6.0, help="GIF 预览时长，秒（默认 6）")
    ex.add_argument("--gif-start", help="GIF 起点，如 03:58（不给就自动挑最热闹的一段）")
    ex.add_argument("--emit", choices=["new", "merged"], default="new",
                    help="new = 只导出新弹幕（默认）；merged = plan --existing 的真实弹幕加新弹幕，默认放在 out/merged/")
    ex.set_defaults(fn=cmd_export)

    ck = sub.add_parser("check", help="对照真实弹幕或计划，逐项比较密度、长度、颜色、位置、重复率")
    ck.add_argument("work")
    ck.add_argument("--reference", metavar="FILE", help="参考用的真实弹幕（B 站 XML / JSONL / ArtPlayer、DPlayer 的 JSON）；不给就和计划比")
    ck.add_argument("--set", choices=["new", "merged"], default="new", help="new = 检查新弹幕（默认）；merged = 检查真实弹幕加新弹幕")
    ck.add_argument("--input", metavar="FILE", help="改为检查这个弹幕文件（比如导出的 XML）")
    ck.set_defaults(fn=cmd_check)

    stt = sub.add_parser("status", help="看工作目录进行到哪一步")
    stt.add_argument("work")
    stt.set_defaults(fn=cmd_status)

    r = sub.add_parser("run", help="用 LLM API 一键生成（代码/命令行模式）")
    r.add_argument("input", help="视频、小说或漫画")
    _add_part_args(r)
    _add_lang(r, "默认 zh")
    _add_llm_args(r)
    r.add_argument("--concurrency", type=int, help="并发请求数（默认 4）")
    r.add_argument("--temperature", type=float, help="写弹幕的温度（默认 0.9）")
    r.add_argument("--out", help="工作目录")
    r.add_argument("--title", help="作品名")
    r.add_argument("--subs", help="字幕文件")
    r.add_argument("--asr", action="store_true", help="没有字幕时用 faster-whisper 识别语音")
    r.add_argument("--density", default="normal", help="sparse / normal / dense / flood 或数字")
    r.add_argument("--formats", help="同 export --formats，如 +gif、+mp4 或 all")
    r.add_argument("--clip", metavar="开始-结束", help="同 export --clip")
    r.add_argument("--seed", type=int, help="随机种子")
    r.add_argument("--fresh-ratio", type=float, default=0.12, help="新梗最多占内容弹幕的比例")
    r.add_argument("--refresh-memes", action="store_true", help="强制先让模型整理一轮新梗")
    r.add_argument("--no-memes", action="store_true", help="不刷新热梗，只用内置梗库")
    r.add_argument("--hot-url", help="热榜接口地址（如自建 DailyHotApi），用来提炼新梗")
    r.add_argument("--memes-file", help="自己准备的热梗 JSONL")
    r.add_argument("--fresh-run", action="store_true", help="不复用已有的理解结果")
    r.add_argument("--existing", action="append", metavar="FILE", help="补弹幕：作品已有的真实弹幕文件，可以给多次（同 plan --existing）")
    r.add_argument("--emit", choices=["new", "merged"], default="new", help="同 export --emit")
    r.set_defaults(fn=cmd_run)
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        _out(args.fn(args))
        return 0
    except DanmakuError as e:
        _out({"error": str(e)})
        return 1
    except KeyboardInterrupt:
        _out({"error": "已中断"})
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
