"""ffmpeg helpers: probe, fast-seek frame grabs, subtitle and audio extraction.

ffmpeg comes from the ``imageio-ffmpeg`` wheel (bundled binary, works on
Windows/macOS/Linux after a plain ``pip install``) or from PATH."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Iterator

from .util import DanmakuError

VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".flv", ".webm", ".m4v", ".ts", ".wmv", ".mpg", ".mpeg", ".3gp", ".rmvb"}
TEXT_SUB_CODECS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text"}

_CREATE_FLAGS = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW


def _ffmpegs() -> Iterator[str]:
    """Every ffmpeg we know of, the preferred one first."""
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            yield exe
    except Exception:
        pass
    exe = shutil.which("ffmpeg")
    if exe:
        yield exe


def ffmpeg_exe() -> str:
    exe = next(_ffmpegs(), None)
    if exe:
        return exe
    raise DanmakuError(
        "没有找到 ffmpeg。请运行 `python -m pip install -U imageio-ffmpeg`（自带 ffmpeg），"
        "或自行安装 ffmpeg 并加入 PATH。"
    )


PARTS = {"ass": "ass 滤镜（libass）", "libx264": "libx264 编码器", "prores_ks": "prores_ks 编码器"}


@lru_cache(maxsize=None)
def _parts_of(exe: str) -> frozenset[str]:
    """Names of the filters and encoders this ffmpeg was built with."""
    names = set()
    for what in ("-filters", "-encoders"):
        for line in _run([exe, "-hide_banner", what], timeout=60).stdout.decode("utf-8", errors="replace").splitlines():
            cols = line.split()
            if len(cols) > 1:
                names.add(cols[1])
    return frozenset(names)


def ffmpeg_with(*needs: str) -> str:
    """An ffmpeg that has all these filters and encoders; builds differ, and some come without libass."""
    first = ffmpeg_exe()
    for exe in _ffmpegs():
        if set(needs) <= _parts_of(exe):
            return exe
    lacking = "、".join(PARTS.get(n, n) for n in needs if n not in _parts_of(first))
    raise DanmakuError(f"这个 ffmpeg 缺少 {lacking}：{first}。请运行 `python -m pip install -U imageio-ffmpeg`，"
                       "或安装完整版 ffmpeg 并加入 PATH，也可以用环境变量 IMAGEIO_FFMPEG_EXE 指定它的路径")


def _run(args: list[str], timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        creationflags=_CREATE_FLAGS,
    )


_DUR = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_STREAM = re.compile(r"Stream #\d+:(\d+)(?:\[[^\]]*\])?(?:\(([^)]*)\))?:\s*(Video|Audio|Subtitle):\s*([^\s,]+)(.*)")
_RES = re.compile(r"\b(\d{2,5})x(\d{2,5})\b")
_FPS = re.compile(r"(\d+(?:\.\d+)?)\s*fps")
_TBR = re.compile(r"(\d+(?:\.\d+)?)\s*tbr")
_SAR = re.compile(r"\bSAR (\d+):(\d+)")
_ROTATION = re.compile(r"display ?matrix: rotation of (-?\d+(?:\.\d+)?) degrees", re.I)  # "Display Matrix" since ffmpeg 9
_TITLE = re.compile(r"^\s*title\s*:\s*(.+)$", re.M)


def probe(path: str | Path) -> dict:
    """`width` × `height` is the picture as it is shown: turned upright (phone videos) and in square
    pixels. `stored` is the frame size ffmpeg's filters see, `sar` its pixel aspect ratio."""
    path = str(path)
    if not Path(path).exists():
        raise DanmakuError(f"文件不存在：{path}")
    proc = _run([ffmpeg_exe(), "-hide_banner", "-i", path], timeout=120)
    err = proc.stderr.decode("utf-8", errors="replace")
    info: dict = {"duration": 0.0, "width": 0, "height": 0, "fps": 0.0, "tbr": 0.0, "sar": 1.0, "hdr": False, "full_range": False, "has_audio": False,
                  "audio_streams": [], "subtitle_streams": [], "title": None}
    m = _DUR.search(err)
    if m:
        h, mi, s = m.groups()
        info["duration"] = int(h) * 3600 + int(mi) * 60 + float(s)
    sub_order = 0
    in_picture = False  # reading the lines that belong to the main video stream
    for line in err.splitlines():
        sm = _STREAM.search(line)
        if not sm:
            turned = _ROTATION.search(line) if in_picture else None
            if turned and abs(abs(float(turned.group(1))) % 180 - 90) < 1:
                info["width"], info["height"] = info["height"], info["width"]
                info["sar"] = 1 / info["sar"]
            in_picture = in_picture and "Stream #" not in line
            continue
        _, lang, kind, codec, rest = sm.groups()
        in_picture = kind == "Video" and not info["width"] and "attached pic" not in rest
        if kind == "Video" and not info["width"]:
            if "attached pic" in rest:
                continue
            rm = _RES.search(rest)
            if rm:
                info["width"], info["height"] = int(rm.group(1)), int(rm.group(2))
            fm = _FPS.search(rest)
            if fm:
                info["fps"] = float(fm.group(1))
            tm = _TBR.search(rest)
            if tm:
                info["tbr"] = float(tm.group(1))
            sars = [int(a) / int(b) for a, b in _SAR.findall(rest) if int(a) and int(b)]
            if sars:
                info["sar"] = sars[-1]  # the container's value comes last, and ffmpeg goes by it
            info["hdr"] = "smpte2084" in rest or "arib-std-b67" in rest
            info["full_range"] = "yuvj" in rest or "(pc" in rest
        elif kind == "Audio":
            info["has_audio"] = True
            info["audio_streams"].append({"order": len(info["audio_streams"]), "codec": codec.lower(), "default": "(default)" in rest,
                                          "wide": "stereo" not in rest and "mono" not in rest})
        elif kind == "Subtitle":
            info["subtitle_streams"].append({"order": sub_order, "codec": codec.lower(), "lang": (lang or "").lower()})
            sub_order += 1
    tm = _TITLE.search(err.split("Stream #")[0]) if "Stream #" in err else None
    if tm:
        info["title"] = tm.group(1).strip()
    if not info["duration"] or not info["width"]:
        raise DanmakuError(f"ffmpeg 无法识别这个视频（时长或分辨率读取失败）：{path}")
    info["stored"] = [info["width"], info["height"]]
    if abs(info["sar"] - 1) > 0.001:
        info["width"] = max(2, round(info["width"] * info["sar"] / 2) * 2)
    return info


def _shown_size(width: int) -> str:
    """Scale to this width, height to match the shape the picture is shown in (-2 would ignore non-square pixels)."""
    return f"scale={int(width)}:trunc({int(width)}/dar/2+0.5)*2"


def extract_frame(video: str | Path, t: float, out: str | Path, width: int = 512, quality: int = 3) -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    args = [
        ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{max(0.0, t):.3f}", "-i", str(video),
        "-frames:v", "1", "-vf", _shown_size(width), "-q:v", str(quality), str(out),
    ]
    proc = _run(args, timeout=120)
    if proc.returncode != 0 or not out.exists():
        # retry with accurate (slow) seek: helps with some broken indexes
        args = [
            ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(video), "-ss", f"{max(0.0, t):.3f}",
            "-frames:v", "1", "-vf", _shown_size(width), "-q:v", str(quality), str(out),
        ]
        proc = _run(args, timeout=600)
    if proc.returncode != 0 or not out.exists():
        msg = proc.stderr.decode("utf-8", errors="replace")[-300:]
        raise DanmakuError(f"抽帧失败（t={t:.2f}s）：{msg}")
    return out


def extract_frames(video: str | Path, times: list[float], out_paths: list[Path], width: int = 512, workers: int = 6) -> list[Path]:
    if len(times) != len(out_paths):
        raise ValueError("times and out_paths length mismatch")
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = [ex.submit(extract_frame, video, t, p, width) for t, p in zip(times, out_paths)]
        return [f.result() for f in futs]


def pick_subtitle_stream(streams: list[dict], prefer_langs: tuple[str, ...] = ("chi", "zho", "chs", "zh", "cht")) -> dict | None:
    text_streams = [s for s in streams if s["codec"] in TEXT_SUB_CODECS]
    if not text_streams:
        return None
    for lang in prefer_langs:
        for s in text_streams:
            if s["lang"].startswith(lang):
                return s
    return text_streams[0]


def extract_subtitle(video: str | Path, order: int, out_srt: str | Path) -> Path | None:
    out_srt = Path(out_srt)
    out_srt.parent.mkdir(parents=True, exist_ok=True)
    proc = _run([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-map", f"0:s:{order}", "-f", "srt", str(out_srt)], timeout=600)
    if proc.returncode != 0 or not out_srt.exists() or out_srt.stat().st_size == 0:
        return None
    return out_srt


def extract_audio(video: str | Path, out_wav: str | Path) -> Path:
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    proc = _run([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-f", "wav", str(out_wav)], timeout=3600)
    if proc.returncode != 0:
        raise DanmakuError("音频提取失败：" + proc.stderr.decode("utf-8", errors="replace")[-300:])
    return out_wav


def extract_clip_frames(video: str | Path, start: float, duration: float, fps: float, width: int, out_dir: str | Path) -> list[Path]:
    """Decode a short clip to numbered JPGs (used for animated GIF previews)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("g*.jpg"):
        old.unlink()
    pattern = out_dir / "g%05d.jpg"
    proc = _run([
        ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{max(0.0, start):.3f}", "-i", str(video), "-t", f"{duration:.3f}",
        "-vf", f"fps={fps},{_shown_size(width)}", "-q:v", "3", str(pattern),
    ], timeout=600)
    if proc.returncode != 0:
        raise DanmakuError("片段抽帧失败：" + proc.stderr.decode("utf-8", errors="replace")[-300:])
    return sorted(out_dir.glob("g*.jpg"))
