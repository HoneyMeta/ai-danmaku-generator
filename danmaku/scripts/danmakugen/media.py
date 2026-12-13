"""ffmpeg helpers: probe, fast-seek frame grabs, subtitle and audio extraction.

ffmpeg comes from the ``imageio-ffmpeg`` wheel (bundled binary, works on
Windows/macOS/Linux after a plain ``pip install``) or from PATH."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .util import DanmakuError

VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".flv", ".webm", ".m4v", ".ts", ".wmv", ".mpg", ".mpeg", ".3gp", ".rmvb"}
TEXT_SUB_CODECS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text"}

_CREATE_FLAGS = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW


def ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    raise DanmakuError(
        "没有找到 ffmpeg。请运行 `python -m pip install -U imageio-ffmpeg`（自带 ffmpeg），"
        "或自行安装 ffmpeg 并加入 PATH。"
    )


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
_TITLE = re.compile(r"^\s*title\s*:\s*(.+)$", re.M)


def probe(path: str | Path) -> dict:
    path = str(path)
    if not Path(path).exists():
        raise DanmakuError(f"文件不存在：{path}")
    proc = _run([ffmpeg_exe(), "-hide_banner", "-i", path], timeout=120)
    err = proc.stderr.decode("utf-8", errors="replace")
    info: dict = {"duration": 0.0, "width": 0, "height": 0, "fps": 0.0, "has_audio": False, "subtitle_streams": [], "title": None}
    m = _DUR.search(err)
    if m:
        h, mi, s = m.groups()
        info["duration"] = int(h) * 3600 + int(mi) * 60 + float(s)
    sub_order = 0
    for line in err.splitlines():
        sm = _STREAM.search(line)
        if not sm:
            continue
        _, lang, kind, codec, rest = sm.groups()
        if kind == "Video" and not info["width"]:
            if "attached pic" in rest:
                continue
            rm = _RES.search(rest)
            if rm:
                info["width"], info["height"] = int(rm.group(1)), int(rm.group(2))
            fm = _FPS.search(rest)
            if fm:
                info["fps"] = float(fm.group(1))
        elif kind == "Audio":
            info["has_audio"] = True
        elif kind == "Subtitle":
            info["subtitle_streams"].append({"order": sub_order, "codec": codec.lower(), "lang": (lang or "").lower()})
            sub_order += 1
    tm = _TITLE.search(err.split("Stream #")[0]) if "Stream #" in err else None
    if tm:
        info["title"] = tm.group(1).strip()
    if not info["duration"] or not info["width"]:
        raise DanmakuError(f"ffmpeg 无法识别这个视频（时长或分辨率读取失败）：{path}")
    return info


def extract_frame(video: str | Path, t: float, out: str | Path, width: int = 512, quality: int = 3) -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    args = [
        ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
        "-ss", f"{max(0.0, t):.3f}", "-i", str(video),
        "-frames:v", "1", "-vf", f"scale={int(width)}:-2", "-q:v", str(quality), str(out),
    ]
    proc = _run(args, timeout=120)
    if proc.returncode != 0 or not out.exists():
        # retry with accurate (slow) seek: helps with some broken indexes
        args = [
            ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(video), "-ss", f"{max(0.0, t):.3f}",
            "-frames:v", "1", "-vf", f"scale={int(width)}:-2", "-q:v", str(quality), str(out),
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
        "-vf", f"fps={fps},scale={int(width)}:-2", "-q:v", "3", str(pattern),
    ], timeout=600)
    if proc.returncode != 0:
        raise DanmakuError("片段抽帧失败：" + proc.stderr.decode("utf-8", errors="replace")[-300:])
    return sorted(out_dir.glob("g*.jpg"))
