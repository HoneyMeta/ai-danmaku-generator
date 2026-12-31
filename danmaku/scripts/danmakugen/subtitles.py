"""Subtitle loading (SRT / VTT / ASS / SSA), sidecar discovery and optional ASR."""

from __future__ import annotations

import glob
import re
from pathlib import Path

from .lang import Lang, get_lang
from .util import DanmakuError

SUB_EXTS = (".srt", ".vtt", ".ass", ".ssa")

_TS = r"(\d+):(\d{2}):(\d{2})[,.](\d{1,3})"
_SRT_LINE = re.compile(_TS + r"\s*-->\s*" + _TS)
_VTT_LINE = re.compile(r"(?:(\d+):)?(\d{2}):(\d{2})\.(\d{1,3})\s*-->\s*(?:(\d+):)?(\d{2}):(\d{2})\.(\d{1,3})")
_TAGS = re.compile(r"<[^>]+>|\{[^}]*\}")


def _ms(h, m, s, ms) -> float:
    ms = (ms or "0").ljust(3, "0")[:3]
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def _clean(text: str) -> str:
    text = _TAGS.sub("", text)
    text = text.replace("\\N", " ").replace("\\n", " ").replace("\\h", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def parse_srt(text: str) -> list[dict]:
    cues: list[dict] = []
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n"))
    for b in blocks:
        lines = [ln for ln in b.strip().split("\n") if ln.strip()]
        for i, ln in enumerate(lines):
            m = _SRT_LINE.search(ln)
            if m:
                g = m.groups()
                start, end = _ms(*g[:4]), _ms(*g[4:])
                body = _clean(" ".join(lines[i + 1 :]))
                if body:
                    cues.append({"start": round(start, 3), "end": round(end, 3), "text": body})
                break
    return cues


def parse_vtt(text: str) -> list[dict]:
    cues: list[dict] = []
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n"))
    for b in blocks:
        lines = [ln for ln in b.strip().split("\n") if ln.strip()]
        for i, ln in enumerate(lines):
            m = _VTT_LINE.search(ln)
            if m:
                g = m.groups()
                start, end = _ms(*g[:4]), _ms(*g[4:])
                body = _clean(" ".join(lines[i + 1 :]))
                if body:
                    cues.append({"start": round(start, 3), "end": round(end, 3), "text": body})
                break
    return cues


def parse_ass(text: str) -> list[dict]:
    cues: list[dict] = []
    fmt: list[str] | None = None
    in_events = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.lower() == "[events]":
            in_events = True
            continue
        if line.startswith("[") and line.endswith("]"):
            in_events = False
            continue
        if not in_events:
            continue
        if line.lower().startswith("format:"):
            fmt = [f.strip().lower() for f in line[7:].split(",")]
            continue
        if line.lower().startswith("dialogue:") and fmt:
            parts = line[9:].split(",", len(fmt) - 1)
            if len(parts) < len(fmt):
                continue
            row = dict(zip(fmt, parts))
            try:
                start = _ass_time(row["start"])
                end = _ass_time(row["end"])
            except (KeyError, ValueError):
                continue
            body = _clean(row.get("text", ""))
            if body:
                cues.append({"start": round(start, 3), "end": round(end, 3), "text": body})
    cues.sort(key=lambda c: c["start"])
    return cues


def _ass_time(s: str) -> float:
    h, m, rest = s.strip().split(":")
    sec, cs = (rest.split(".") + ["0"])[:2]
    return int(h) * 3600 + int(m) * 60 + int(sec) + int(cs.ljust(2, "0")[:2]) / 100.0


def load_subtitles(path: str | Path, lang: str | Lang = "zh") -> list[dict]:
    p = Path(path)
    if not p.exists():
        raise DanmakuError(f"字幕文件不存在：{p}")
    text = get_lang(lang).read_text(p)
    ext = p.suffix.lower()
    if ext in (".ass", ".ssa"):
        cues = parse_ass(text)
    elif ext == ".vtt":
        cues = parse_vtt(text)
    else:
        cues = parse_srt(text)
        if not cues:
            cues = parse_vtt(text)
    return _dedupe(cues)


def _dedupe(cues: list[dict]) -> list[dict]:
    out: list[dict] = []
    for c in sorted(cues, key=lambda c: c["start"]):
        if out and out[-1]["text"] == c["text"] and c["start"] - out[-1]["end"] < 0.5:
            out[-1]["end"] = max(out[-1]["end"], c["end"])
            continue
        out.append(c)
    return out


def find_sidecar(video: str | Path, lang: str | Lang = "zh") -> Path | None:
    v = Path(video)
    preferred = get_lang(lang).sub_names
    cands: list[Path] = []
    for ext in SUB_EXTS:
        exact = v.with_suffix(ext)
        if exact.exists():
            cands.append(exact)
    for f in sorted(v.parent.glob(glob.escape(v.stem) + ".*")):  # names such as "[Group] Title 01"; the same choice on every system
        if f.suffix.lower() in SUB_EXTS and f not in cands:
            cands.append(f)

    def score(f: Path) -> int:
        n = f.name.lower()
        s = 0
        if any(k in n for k in preferred):
            s += 10
        if f.suffix.lower() == ".srt":
            s += 2
        return s

    return max(cands, key=score) if cands else None


def cues_between(cues: list[dict], t0: float, t1: float) -> list[dict]:
    return [c for c in cues if c["end"] >= t0 and c["start"] <= t1]


def transcribe(audio_wav: str | Path, model_size: str = "small", language: str | None = "zh") -> list[dict]:
    """Optional local ASR with faster-whisper (pip install faster-whisper)."""
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError as e:
        raise DanmakuError("语音识别需要 faster-whisper：python -m pip install faster-whisper") from e
    model = WhisperModel(model_size, device="auto", compute_type="auto")
    segments, _info = model.transcribe(str(audio_wav), language=language, vad_filter=True)
    cues = []
    for seg in segments:
        t = (seg.text or "").strip()
        if t:
            cues.append({"start": round(seg.start, 3), "end": round(seg.end, 3), "text": t})
    return cues
