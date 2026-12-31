"""Screenshots with danmaku drawn in: video frames with a player bar, comic
pages, novel reading pages with an open 段评 panel; plus a wall image and an
animated GIF preview of a video clip."""

from __future__ import annotations

import random
import zlib
from pathlib import Path

from PIL import Image, ImageDraw

from .. import media
from ..imaging import hex_color, load_font
from ..lang import Lang, get_lang
from ..layout import Placed, layout
from ..util import fmt_time, is_dark

ACCENT = (255, 102, 153)


# ------------------------------------------------------------------ drawing

class _Draw(ImageDraw.ImageDraw):
    """Everything here is placed for fonts that leave room above their letters. Yu Gothic and Hiragino hardly do,
    so their text goes down by the difference."""

    def text(self, xy, text, *args, font=None, **kw):
        low = max(0, round(font.size * 1.07) - font.getmetrics()[0])
        super().text((xy[0], xy[1] + low), text, *args, font=font, **kw)


def _pen(img: Image.Image, lang: str | Lang) -> ImageDraw.ImageDraw:
    return ImageDraw.Draw(img) if get_lang(lang).code == "zh" else _Draw(img)


def draw_danmaku(img: Image.Image, placed: list[Placed], records: list[dict], t: float, font_path: str | None = None, opacity: int = 235,
                 lang: str | Lang = "zh") -> Image.Image:
    W = img.width
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = _pen(layer, lang)
    for p in placed:
        if not p.active(t):
            continue
        r = records[p.idx]
        x = p.x_at(t, W)
        if x > W or x + p.width < 0:
            continue
        font = load_font(int(round(p.font_px)), font_path, lang=lang)
        c = int(r.get("color", 0xFFFFFF))
        color = hex_color(c)
        stroke = (255, 255, 255, 210) if is_dark(c) else (0, 0, 0, 200)
        d.text((x, p.y), r["text"], font=font, fill=color + (opacity,), stroke_width=max(1, int(p.font_px / 16)), stroke_fill=stroke)
    base = img.convert("RGBA")
    base.alpha_composite(layer)
    return base.convert("RGB")


def player_bar(img: Image.Image, t: float, duration: float, total: int, viewers: int, font_path: str | None = None,
               lang: str | Lang = "zh") -> Image.Image:
    lang = get_lang(lang)
    W, H = img.size
    bar_h = max(44, int(W * 0.045))
    out = Image.new("RGB", (W, H + bar_h), (20, 20, 22))
    out.paste(img, (0, 0))
    d = _pen(out, lang)
    prog_y = H + 2
    d.rectangle([0, prog_y, W, prog_y + 3], fill=(70, 70, 74))
    played = int(W * (t / max(1e-6, duration)))
    d.rectangle([0, prog_y, played, prog_y + 3], fill=ACCENT)
    d.ellipse([played - 6, prog_y - 4, played + 6, prog_y + 8], fill=(255, 255, 255))
    fs = max(14, int(bar_h * 0.36))
    font = load_font(fs, font_path, lang=lang)
    cy = H + (bar_h - fs) // 2 + 3
    # play icon
    px = 16
    d.polygon([(px, cy + 2), (px, cy + fs - 2), (px + fs - 4, cy + fs // 2)], fill=(235, 235, 235))
    d.text((px + fs + 12, cy - 2), f"{fmt_time(t)} / {fmt_time(duration)}", font=font, fill=(230, 230, 230))
    # danmaku toggle
    tx = int(W * 0.36)
    toggle = lang.t("s_toggle")
    tw = max(fs, int(d.textlength(toggle, font=font)))
    d.rounded_rectangle([tx, cy - 3, tx + tw + 10, cy + fs + 3], radius=5, fill=ACCENT)
    d.text((tx + 5, cy - 2), toggle, font=font, fill=(255, 255, 255))
    info_x = tx + tw + 22
    infos = [s.format(viewers=_short(viewers, lang), n=total) for s in lang.t("s_info")] + [""]
    rights = [*lang.t("s_controls"), ""]
    # drop pieces from the right side first, then shorten the info text, until nothing overlaps
    for info in infos:
        iw = d.textlength(info, font=font) if info else 0
        fitted = next((r for r in rights if info_x + iw + 24 <= W - 16 - (d.textlength(r, font=font) if r else 0)), None)
        if fitted is not None:
            break
    if info:
        d.text((info_x, cy - 2), info, font=font, fill=(170, 170, 175))
    if fitted:
        rw = d.textlength(fitted, font=font)
        d.text((W - rw - 16, cy - 2), fitted, font=font, fill=(200, 200, 200))
    return out


def _short(n: int, lang: Lang) -> str:
    """12345 → 1.2万 / 12.3K"""
    unit, name = lang.t("s_big")
    return f"{n / unit:.1f}{name}" if n >= unit else str(n)


# ------------------------------------------------------------------ moments

def pick_moments(records: list[dict], placed: list[Placed], duration: float, k: int, min_gap: float | None = None,
                 beats: list[dict] | None = None) -> list[float]:
    """Screenshot times: a full screen of danmaku *and* something worth looking at.

    With beats, the best frames are 0.8–3 s after a beat (the punchline is still
    on screen and the reactions are arriving); the closing credits score low."""
    if not placed:
        return []
    min_gap = min_gap if min_gap is not None else max(6.0, duration / (k * 1.6))
    step = 0.5
    scored = []
    n = int(duration / step)
    starts = sorted((p.start, p.end) for p in placed)
    import bisect
    s_list = [s for s, _ in starts]
    tail = duration - min(25.0, duration * 0.06)
    beats = sorted(beats or [], key=lambda b: b["t"])
    for i in range(n):
        t = i * step
        lo = bisect.bisect_left(s_list, t - 9)
        hi = bisect.bisect_right(s_list, t)
        c = sum(1 for s, e in starts[lo:hi] if e >= t)
        if not c:
            continue
        score = float(c)
        if beats:
            near = [b for b in beats if 0.8 <= t - b["t"] <= 3.0]
            if near:
                score *= 1.6 + 0.4 * max(int(b.get("intensity", 1)) for b in near)
            elif t > tail:
                score *= 0.35
        elif t > tail:
            score *= 0.6
        scored.append((score, t))
    scored.sort(reverse=True)
    chosen: list[float] = []
    for _, t in scored:
        if all(abs(t - x) >= min_gap for x in chosen):
            chosen.append(t)
        if len(chosen) >= k:
            break
    return sorted(chosen)


# ------------------------------------------------------------------- video

def video_shots(video: str, records: list[dict], duration: float, out_dir: Path, *, k: int = 9, width: int = 1280,
                font_path: str | None = None, seed: int = 0, tmp_dir: Path | None = None, beats: list[dict] | None = None,
                times: list[float] | None = None, lang: str | Lang = "zh") -> list[dict]:
    lang = get_lang(lang)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir or out_dir / "_frames"
    tmp.mkdir(parents=True, exist_ok=True)
    probe_frame = media.extract_frame(video, min(duration / 2, 5.0), tmp / "probe.jpg", width=width)
    with Image.open(probe_frame) as im:
        W, H = im.size
    font_px = max(16, round(H / 18))
    placed = layout(records, W, H, font_px, overlap="drop", width=lang.width)  # what a player with 防遮挡 shows
    rng = random.Random(seed + 33)
    # one audience size per video, scaled by how many danmaku there are; each shot wobbles a little around it
    base_viewers = int(rng.uniform(600, 1800) * (1 + len(records) / 400))
    moments = sorted(min(max(0.0, float(t)), duration - 0.1) for t in times) if times else pick_moments(records, placed, duration, k, beats=beats)
    shots = []
    for i, t in enumerate(moments, 1):
        raw = media.extract_frame(video, t, tmp / f"m{i:02d}.jpg", width=width, quality=2)
        with Image.open(raw) as im:
            frame = im.convert("RGB")
        if frame.size != (W, H):
            frame = frame.resize((W, H))
        img = draw_danmaku(frame, placed, records, t, font_path, lang=lang)
        active = [records[p.idx] for p in placed if p.active(t)]
        viewers = int(base_viewers * rng.uniform(0.92, 1.08))
        img = player_bar(img, t, duration, len(records), viewers, font_path, lang)
        path = out_dir / f"shot-{i:02d}.jpg"
        img.save(path, quality=90)
        shots.append({"file": path.name, "t": round(t, 2), "visible": [r["id"] for r in active]})
    return shots


def video_gif(video: str, records: list[dict], out: Path, *, start: float, seconds: float = 6.0, fps: int = 10, width: int = 640,
              font_path: str | None = None, tmp_dir: Path | None = None, lang: str | Lang = "zh") -> Path:
    tmp = tmp_dir or out.parent / "_gif"
    frames = media.extract_clip_frames(video, start, seconds, fps, width, tmp)
    if not frames:
        raise RuntimeError("GIF 片段抽帧为空")
    with Image.open(frames[0]) as im:
        W, H = im.size
    placed = layout(records, W, H, max(14, round(H / 16)), overlap="drop", width=get_lang(lang).width)
    images = []
    for i, f in enumerate(frames):
        t = start + i / fps
        with Image.open(f) as im:
            images.append(draw_danmaku(im.convert("RGB"), placed, records, t, font_path, lang=lang)
                          .quantize(colors=200, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE))
    out.parent.mkdir(parents=True, exist_ok=True)
    images[0].save(out, save_all=True, append_images=images[1:], duration=int(1000 / fps), loop=0, optimize=True)
    return out


def best_gif_start(records: list[dict], duration: float, seconds: float, beats: list[dict] | None = None) -> float:
    """The busiest window, preferring one that opens just before a strong beat
    and staying out of the closing credits."""
    if not records:
        return 0.0
    ts = sorted(float(r["t"]) for r in records)
    import bisect
    tail = duration - min(25.0, duration * 0.06)
    best, best_t = -1.0, 0.0
    t = 0.0
    while t + seconds <= duration:
        c = float(bisect.bisect_right(ts, t + seconds) - bisect.bisect_left(ts, t - 6))
        if beats:
            inside = [b for b in beats if t + 0.5 <= b["t"] <= t + seconds * 0.6]
            if inside:
                c *= 1.3 + 0.3 * max(int(b.get("intensity", 1)) for b in inside)
        if t + seconds > tail:
            c *= 0.5
        if c > best:
            best, best_t = c, t
        t += 1.0
    return best_t


def all_beats(scenes: dict) -> list[dict]:
    return [b for s in scenes.get("segments", []) for b in s.get("beats", [])]


# ------------------------------------------------------------------- comic

def comic_shots(work: Path, pages: list[dict], records: list[dict], out_dir: Path, *, k: int = 6, font_path: str | None = None,
                lang: str | Lang = "zh") -> list[dict]:
    lang = get_lang(lang)
    out_dir.mkdir(parents=True, exist_ok=True)
    by_page: dict[int, list[dict]] = {}
    for r in records:
        by_page.setdefault(int(r["t"]), []).append(r)
    ranked = sorted(by_page, key=lambda p: -len(by_page[p]))[:k]
    shots = []
    for i, page in enumerate(sorted(ranked), 1):
        pinfo = next((p for p in pages if p["page"] == page), None)
        if not pinfo:
            continue
        with Image.open(work / pinfo["file"]) as im:
            img = im.convert("RGB")
        recs = [dict(r, t=(float(r["t"]) - page) * 10.0) for r in by_page[page]]
        view_h = min(img.height, int(img.width * 1.4))
        img = img.crop((0, 0, img.width, view_h))
        placed = layout(recs, img.width, img.height, max(18, round(img.width / 26)), scroll_dur=8.0, area=0.85, width=lang.width)
        img = draw_danmaku(img, placed, recs, 7.0, font_path, lang=lang)
        bar = Image.new("RGB", (img.width, 48), (22, 22, 24))
        d = _pen(bar, lang)
        font = load_font(20, font_path, lang=lang)
        origin = lang.t("s_origin", n=pinfo["source_page"]) if pinfo.get("source_page") else ""
        d.text((16, 12), lang.t("s_comic", page=page, pages=len(pages), origin=origin, n=len(recs), total=len(records)), font=font, fill=(210, 210, 210))
        canvas = Image.new("RGB", (img.width, img.height + 48))
        canvas.paste(img, (0, 0))
        canvas.paste(bar, (0, img.height))
        path = out_dir / f"shot-{i:02d}.jpg"
        canvas.save(path, quality=90)
        shots.append({"file": path.name, "t": page, "visible": [r["id"] for r in by_page[page]]})
    return shots


# -------------------------------------------------------------------- text

_NO_LINE_START = set("，。、：；！？）》」』”’…—,.;:!?)]}～~〜ーぁぃぅぇぉっゃゅょァィゥェォッャュョ")


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int, keep_words: bool = False) -> list[str]:
    lines, cur = [], ""
    for ch in text:
        if draw.textlength(cur + ch, font=font) <= max_w or not cur:
            cur += ch
            continue
        if keep_words and ch.isascii() and (ch == " " or (cur[-1].isascii() and " " in cur.strip())):
            head, _, tail = (cur + ch).rpartition(" ")  # a Latin word moves down as a whole
            lines.append(head)
            cur = tail
            continue
        if ch in _NO_LINE_START:
            # closing punctuation may not start a line: carry the last character(s) down with it
            k = 1
            while k < len(cur) and cur[-k] in _NO_LINE_START:
                k += 1
            if k < len(cur):
                lines.append(cur[:-k])
                cur = cur[-k:] + ch
            else:
                cur += ch
        else:
            lines.append(cur)
            cur = ch
    if cur:
        lines.append(cur)
    return lines


def text_shots(paragraphs: list[dict], chapters: list[dict], records: list[dict], out_dir: Path, *, k: int = 3,
               font_path: str | None = None, seed: int = 0, lang: str | Lang = "zh") -> list[dict]:
    lang = get_lang(lang)
    words = lang.code != "zh"
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed + 77)
    by_para: dict[int, list[dict]] = {}
    for r in records:
        by_para.setdefault(int(r["t"]), []).append(r)
    ranked = sorted(by_para, key=lambda p: -len(by_para[p]))[:k]
    W, Hmax = 1080, 2160
    body_font = load_font(40, font_path, regular=True, lang=lang)
    small = load_font(28, font_path, regular=True, lang=lang)
    tiny = load_font(24, font_path, regular=True, lang=lang)
    name_font = load_font(30, font_path, lang=lang)
    shots = []
    for si, focus in enumerate(sorted(ranked), 1):
        img = Image.new("RGB", (W, Hmax), (246, 241, 231))
        d = _pen(img, lang)
        chap = next((c for c in chapters if c["start"] <= focus <= c["end"]), chapters[0] if chapters else {"title": ""})
        d.text((60, 40), chap.get("title", ""), font=small, fill=(150, 140, 125))
        y = 110
        panel_top = int(Hmax * 0.56)
        start = max(1, focus - 3)
        idx = start
        focus_box = None
        while idx <= len(paragraphs) and y < panel_top - 60:
            p = paragraphs[idx - 1]
            lines = _wrap(d, lang.t("s_indent") + p["text"], body_font, W - 120, words)
            if idx == focus:
                top = y - 8
            cut = False
            for ln in lines:
                if y > panel_top - 60:
                    cut = words  # the count would land on the text. Chinese pictures stay as they were
                    break
                d.text((60, y), ln, font=body_font, fill=(43, 43, 43))
                y += 68
            n = len(by_para.get(idx, []))
            if n and not cut:
                label = str(n if n < 1000 else "999+")
                lw = d.textlength(label, font=tiny) + 26
                bx = 60 + d.textlength(lines[-1] if lines else "", font=body_font) + 12
                by = y - 62
                if bx + lw > W - 40:  # no room after the last line: the badge wraps
                    bx, by = 60 + 80, y + 6
                    y += 68
                d.rounded_rectangle([bx, by, bx + lw, by + 36], radius=18, outline=(190, 170, 140), width=2, fill=(250, 246, 238) if idx != focus else (255, 236, 214))
                d.text((bx + 13, by + 4), label, font=tiny, fill=(170, 130, 90))
            if idx == focus:
                focus_box = (top, y)
            y += 26
            idx += 1
        if focus_box:
            overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
            od = ImageDraw.Draw(overlay)
            od.rectangle([40, focus_box[0], W - 40, focus_box[1]], fill=(255, 200, 120, 40))
            img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
            d = _pen(img, lang)
        # 段评 panel
        dim = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(dim).rectangle([0, panel_top - 40, W, Hmax], fill=(0, 0, 0, 70))
        img = Image.alpha_composite(img.convert("RGBA"), dim).convert("RGB")
        d = _pen(img, lang)
        d.rounded_rectangle([0, panel_top, W, Hmax + 40], radius=36, fill=(255, 255, 255))
        comments = sorted(by_para[focus], key=lambda r: -r.get("likes", 0))
        d.text((60, panel_top + 36), lang.t("s_panel", n=len(comments)), font=name_font, fill=(30, 30, 30))
        sort, right = lang.t("s_sort")
        d.text((W - right, panel_top + 40), sort, font=small, fill=(160, 160, 160))
        cy = panel_top + 110
        palette = [(255, 167, 112), (120, 180, 255), (140, 210, 160), (230, 140, 200), (250, 200, 90), (160, 150, 240)]
        for r in comments:
            if cy > Hmax - 140:
                break
            u = dict(r.get("user") or {})
            u["name"] = str(u.get("name") or u.get("mid_hash") or lang.t("s_viewer"))
            col = palette[int(u.get("uid") or zlib.crc32(u["name"].encode())) % len(palette)]
            d.ellipse([60, cy, 124, cy + 64], fill=col)
            initial = u["name"][:1]
            d.text((92 - d.textlength(initial, font=name_font) / 2 if words else 80, cy + 12), initial, font=name_font, fill=(255, 255, 255))
            d.text((144, cy), u["name"], font=small, fill=(130, 130, 135))
            nx = 144 + d.textlength(u["name"], font=small) + 12
            d.rounded_rectangle([nx, cy + 4, nx + 62, cy + 34], radius=6, fill=(255, 236, 214))
            lv = u.get("level")
            d.text((nx + 8, cy + 4), f"Lv{3 if lv is None else lv}", font=tiny, fill=(220, 120, 40))
            lines = _wrap(d, r["text"], body_font, W - 144 - 60, words)
            ty = cy + 44
            for ln in lines[:3]:
                d.text((144, ty), ln, font=body_font, fill=(35, 35, 35))
                ty += 56
            ago = rng.choice(lang.t("s_ago"))
            d.text((144, ty + 4), ago, font=tiny, fill=(175, 175, 175))
            likes = r.get("likes", 0)
            lt = lang.t("s_likes", n=likes) if likes else lang.t("s_like")
            d.text((W - 60 - d.textlength(lt, font=tiny), ty + 4), lt, font=tiny, fill=(160, 160, 160))
            cy = ty + 56
        bottom = min(Hmax, max(cy + 30, panel_top + 640))
        img = img.crop((0, 0, W, bottom))
        path = out_dir / f"shot-{si:02d}.jpg"
        img.save(path, quality=90)
        shots.append({"file": path.name, "t": focus, "visible": [r["id"] for r in comments]})
    return shots


# -------------------------------------------------------------------- wall

def wall(shot_paths: list[Path], out: Path, cols: int = 3, cell_w: int = 640, title: str | None = None, font_path: str | None = None,
         lang: str | Lang = "zh") -> Path | None:
    if not shot_paths:
        return None
    imgs = []
    for p in shot_paths:
        with Image.open(p) as im:
            im = im.convert("RGB")
            ratio = im.height / im.width
            imgs.append(im.resize((cell_w, int(cell_w * ratio)), Image.Resampling.LANCZOS))
    cols = min(cols, len(imgs))
    rows = (len(imgs) + cols - 1) // cols
    cell_h = max(i.height for i in imgs)
    gap = 10
    head = 70 if title else 0
    W = cols * cell_w + (cols + 1) * gap
    H = head + rows * cell_h + (rows + 1) * gap
    canvas = Image.new("RGB", (W, H), (16, 16, 18))
    d = _pen(canvas, lang)
    if title:
        d.text((gap + 8, 18), title, font=load_font(32, font_path, lang=lang), fill=(240, 240, 240))
    for i, im in enumerate(imgs):
        r, c = divmod(i, cols)
        canvas.paste(im, (gap + c * (cell_w + gap), head + gap + r * (cell_h + gap)))
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, quality=88)
    return out
