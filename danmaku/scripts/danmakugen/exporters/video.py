"""Finished videos: danmaku burned into the picture (mp4), or danmaku alone on a
transparent background for a video editor (overlay). Both draw the ASS file from
ass.py, so the comments sit exactly where a player with that file shows them."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from fractions import Fraction
from pathlib import Path
from typing import Callable

from .. import media
from ..imaging import find_cjk_font, font_family
from ..lang import Lang, get_lang
from ..util import DanmakuError, fmt_time, parse_time
from .ass import write_ass

VIDEO_FORMATS = ("mp4", "overlay")
NEEDS = {"mp4": ("ass", "libx264"), "overlay": ("ass", "prores_ks")}
KEEP_AUDIO = {"aac", "mp3", "ac3", "eac3", "alac"}  # goes into an .mp4 as it is; Opus and FLAC would too, but many players then stay silent
OPACITY = 0.85  # what write_ass uses

Progress = Callable[[str, dict], None]


# -------------------------------------------------------------------- clip

def parse_clip(value: str | list | tuple | None, duration: float | None = None) -> tuple[float, float] | None:
    """"01:20-01:50", "80-110", "01:20-" (to the end) or (80, 110) → start and end in seconds."""
    if not value:
        return None
    try:
        start, end = re.split(r"\s*[-–—~～到至]\s*", value.strip(), maxsplit=1) if isinstance(value, str) else value
        a = parse_time(start)
        b = parse_time(end) if end not in ("", None) else duration if duration else float("inf")
    except (ValueError, TypeError):
        raise DanmakuError(f"看不懂片段 {value}，写成 开始-结束，如 01:20-01:50") from None
    if duration and a >= duration:
        raise DanmakuError(f"片段从 {fmt_time(a)} 开始，但视频只有 {fmt_time(duration)}")
    if duration:
        b = min(b, duration)
    if a < 0 or b - a < 0.1:
        raise DanmakuError(f"片段 {value} 的结束时间要比开始时间晚")
    return a, b


def _clip_tag(clip: tuple[float, float]) -> str:
    def one(t: float) -> str:
        cs = round(t * 100)
        h, m, s, frac = cs // 360000, cs // 6000 % 60, cs // 100 % 60, cs % 100
        return (f"{h}h" if h else "") + f"{m:02d}m{s:02d}" + f".{frac:02d}".rstrip("0").rstrip(".") + "s"
    return "-".join(one(t) for t in clip)


# ------------------------------------------------------------------ export

def export_video(fmt: str, records: list[dict], out_dir: Path, stem: str, *, source: str, info: dict, tmp_dir: Path,
                 clip: tuple[float, float] | None = None, font_path: str | None = None, font: str | None = None,
                 font_scale: float = 1.0, area: float = 1.0, on_progress: Progress | None = None, lang: str | Lang = "zh") -> tuple[Path, list[str]]:
    """Write one of VIDEO_FORMATS and return its path and warnings. `info` is what media.probe() says about the source."""
    exe = media.ffmpeg_with(*NEEDS[fmt])
    warnings: list[str] = []
    if tmp_dir.exists():
        shutil.rmtree(tmp_dir)
    tmp_dir.mkdir(parents=True)
    # ffmpeg runs inside tmp_dir, so the filter only ever sees these plain names: no escaping of C:\, quotes or spaces
    family, fonts = _bring_font(tmp_dir, font_path, font, get_lang(lang))
    # matrix None = take the colours as they are; from ffmpeg 9 on, TV.709 darkens white to 235 on the transparent picture
    write_ass(records, tmp_dir / "d.ass", width=info["width"], height=info["height"], font=family, font_scale=font_scale, area=area,
              opacity=OPACITY if fmt == "mp4" else 1.0, matrix="None", lang=lang)
    a, b = clip or (0.0, info["duration"])
    if fmt == "mp4":
        args = _burn_args(source, info, clip, fonts)
        if info["hdr"]:
            warnings.append("原视频是 HDR，mp4 是 8 位 H.264，没有做色调映射，颜色可能和原视频不一样")
    else:
        args = _overlay_args(info, a, b, fonts)
    name = {"mp4": "with-danmaku", "overlay": "overlay"}[fmt] + (f".{_clip_tag(clip)}" if clip else "")
    target = out_dir / f"{stem}.{name}{'.mp4' if fmt == 'mp4' else '.mov'}"
    part = target.with_name(target.name + ".part")
    finished = False
    try:
        got = _run(exe, [*args, os.path.abspath(part)], tmp_dir, b - a, lambda x: on_progress and on_progress(fmt, x))
        final = _publish(part, target, source)
        finished = True
    finally:
        if not finished:
            part.unlink(missing_ok=True)
    if final != target:
        warnings.append(f"{target.name} 正被别的程序占用或就是原视频，没有覆盖，这次存成了 {final.name}")
    if got < (b - a) - max(1.0, (b - a) * 0.02):
        warnings.append(f"{final.name} 只有 {fmt_time(got)}，应该是 {fmt_time(b - a)}，原视频可能有损坏的地方")
    return final, warnings


def _bring_font(tmp_dir: Path, font_path: str | None, font: str | None, lang: Lang) -> tuple[str, str]:
    """libass looks fonts up by family name. Put the font file the screenshots use next to the ASS file,
    so it is found no matter what is installed. Returns the family name and the filter option."""
    path = font_path
    if path or os.environ.get("DANMAKU_FONT") or font in (None, lang.ass_font):
        path = find_cjk_font(font_path, lang)
    family = font_family(path, lang) if path else None
    if not path or not family or "," in family:
        return font or lang.ass_font, ""
    (tmp_dir / "fonts").mkdir()
    copy = tmp_dir / "fonts" / f"font{Path(path).suffix.lower()}"
    try:
        copy.symlink_to(Path(path).resolve())
    except OSError:  # Windows without the right to make links
        shutil.copyfile(path, copy)
    return family, ":fontsdir=fonts"


def _shifted(filters: str, clock: float, start: float) -> str:
    """Run `filters` with the clock of the whole video, so that comments already on screen when a clip starts are where
    they belong. `clock` is the time in the whole video of what arrives here as 0, `start` that of the clip's first frame."""
    return f"setpts=PTS+round({clock:.3f}/TB),{filters},setpts=PTS-round({start:.3f}/TB)" if start else filters


def _burn_args(source: str, info: dict, clip: tuple[float, float] | None, fonts: str) -> list[str]:
    draw = "ass=f=d.ass" + fonts
    if info["sar"] != 1:  # the comments are laid out for the shown size; squeeze them like the picture
        draw += f":original_size={info['width']}x{info['height']}"
    args, sound = [], []
    if clip:
        # Some files (.ts for one) can only be entered at the next key frame, which may be past the start:
        # read from a little earlier and cut exactly here
        early = max(0.0, clip[0] - 10)
        cut = f"trim=start={clip[0] - early:.3f}:end={clip[1] - early:.3f}"
        args = ["-ss", f"{early:.3f}", "-t", f"{clip[1] - early:.3f}"]
        draw = f"{cut},{_shifted(draw, early, clip[0])}"
        sound = ["-af", f"a{cut},asetpts=PTS-round({clip[0] - early:.3f}/TB)"]
    if any(n % 2 for n in info["stored"]):  # yuv420p has no odd sizes
        draw += ",crop=trunc(iw/2)*2:trunc(ih/2)*2:0:0"
    if info["full_range"]:  # some phones and cameras record it; many sites and players expect the usual range
        draw += ",scale=out_range=tv"
    args += ["-i", os.path.abspath(source), "-map", "0:V:0", "-map_chapters", "-1", "-vf", draw + ",format=yuv420p",
             "-c:v", "libx264", "-preset", "medium", "-crf", "18"]
    if abs(info["fps"] - info["tbr"]) > 0.01:  # variable frame rate: keep every timestamp as it is
        args += ["-enc_time_base", "-1"]
    elif clip:  # _shifted() loses the length of the last frame
        args += ["-r", str(frame_rate(info))]
    if info["audio_streams"]:
        track = next((s for s in info["audio_streams"] if s["default"]), info["audio_streams"][0])
        args += ["-map", f"0:a:{track['order']}"]
        if track["codec"] in KEEP_AUDIO and not clip:
            args += ["-c:a", "copy"]
        else:  # a copied track can only be cut at its own packets, which would shift the sound of a clip
            args += [*sound, "-c:a", "aac", "-b:a", "384k" if track["wide"] else "192k"]
    return args + ["-movflags", "+faststart", "-f", "mp4"]


def _overlay_args(info: dict, start: float, end: float, fonts: str) -> list[str]:
    """ProRes 4444 with straight (not premultiplied) alpha.

    The ass filter leaves premultiplied colours, and its alpha is only right for opaque text:
    draw opaque, divide the colours back, then apply the opacity."""
    rate = frame_rate(info)
    draw = _shifted(f"ass=f=d.ass{fonts}:alpha=1", start, start)
    if start:
        draw = f"settb=1/90000,{draw},settb={1 / rate}"
    # the format belongs to the input: without it the colour source hands over a picture that has no alpha at all
    return ["-f", "lavfi", "-i", f"color=c=black@0.0:s={info['width']}x{info['height']}:r={rate},format=gbrap", "-r", str(rate),
            "-frames:v", str(max(1, round((end - start) * rate))),
            "-vf", f"{draw},unpremultiply=inplace=1,lutrgb=a=val*{OPACITY},"
                   "scale=out_color_matrix=bt709:out_range=tv,format=yuva444p10le,"
                   "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709",
            "-c:v", "prores_ks", "-profile:v", "4444", "-qscale:v", "9", "-vendor", "apl0", "-f", "mov"]


def frame_rate(info: dict) -> Fraction:
    """The exact rate behind ffmpeg's rounded "29.97 fps". For a variable frame rate, the rate it is based on."""
    fps, tbr = info.get("fps") or 0.0, info.get("tbr") or 0.0
    for value in (fps, tbr if tbr <= 120 else 0.0):
        if not value:
            continue
        if abs(value - round(value)) < 0.005:
            return Fraction(round(value))
        ntsc = Fraction(round(value * 1.001) * 1000, 1001)
        if abs(value - float(ntsc)) < 0.006:
            return ntsc
        if value == tbr:  # constant, just unusual, like 12.5
            return Fraction(str(value))
    return Fraction(max(1, round(fps or 30)))


# ------------------------------------------------------------------ ffmpeg

def _run(exe: str, args: list[str], cwd: Path, total: float, say: Callable[[dict], object]) -> float:
    """Run ffmpeg with progress reports. Returns the seconds written. Stops ffmpeg when interrupted (Ctrl+C)."""
    cmd = [os.path.abspath(exe), "-hide_banner", "-nostdin", "-loglevel", "error", "-nostats", "-progress", "pipe:1", "-y", *args]
    log = cwd / "ffmpeg.log"  # a file, not a pipe: a damaged video can produce more messages than a pipe holds
    began = said_at = time.monotonic()
    done, said = 0.0, 0
    say({"done": 0, "total": round(total, 1), "percent": 0})
    with log.open("wb") as err:
        proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err, creationflags=media._CREATE_FLAGS)
        assert proc.stdout is not None
        try:
            for raw in proc.stdout:
                key, _, value = raw.decode("ascii", "replace").strip().partition("=")
                if key != "out_time" or not value[:1].isdigit():
                    continue
                done = parse_time(value)
                now, percent = time.monotonic(), min(99, int(done / total * 100))
                if percent >= said + 5 or (now - said_at > 60 and percent > said):
                    say({"done": round(done, 1), "total": round(total, 1), "percent": percent,
                         "eta": round((now - began) * (total - done) / done) if done else None})
                    said, said_at = percent, now
            code = proc.wait()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()
    if code:
        lines = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        raise DanmakuError("ffmpeg 出错：" + (" / ".join(lines[-3:])[-400:] or f"退出码 {code}"))
    say({"done": round(total, 1), "total": round(total, 1), "percent": 100})
    return done


def _publish(part: Path, target: Path, source: str) -> Path:
    """Give the finished file its name. Never replaces the source video; a name that is open in a player gets a number instead."""
    for n in range(1, 100):
        name = target if n == 1 else target.with_name(f"{target.stem}-{n}{target.suffix}")
        try:
            if name.exists() and Path(source).exists() and name.samefile(source):
                continue
            os.replace(part, name)
            return name
        except PermissionError:
            continue
    raise DanmakuError(f"写不进 {target}")
