"""Small shared helpers: JSON / JSONL IO, time formatting, text width, seeding."""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Iterable

WORK_VERSION = 1


class DanmakuError(Exception):
    """User-facing error with a readable (Chinese) message."""


# --------------------------------------------------------------------------- IO

def read_json(path: str | os.PathLike) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path: str | os.PathLike, obj: Any) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


_FENCE = re.compile(r"^\s*```")


def parse_json_loose(text: str) -> Any:
    """Parse JSON that may be wrapped in ``` fences or have prose around it."""
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", t)
        t = re.sub(r"\s*```\s*$", "", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    # find the outermost {...} or [...]
    for open_c, close_c in (("{", "}"), ("[", "]")):
        start = t.find(open_c)
        end = t.rfind(close_c)
        if start != -1 and end > start:
            try:
                return json.loads(t[start : end + 1])
            except json.JSONDecodeError:
                continue
    raise DanmakuError("无法解析 JSON：" + t[:200])


def parse_jsonl_text(text: str) -> tuple[list[dict], list[str]]:
    """Tolerant JSONL parser: skips blank lines, ``` fences and # comments.

    Also accepts a JSON array (some models return one).
    Returns (records, errors)."""
    records: list[dict] = []
    errors: list[str] = []
    stripped = text.strip()
    if stripped.startswith("[") or (stripped.startswith("```") and "[" in stripped[:20]):
        try:
            data = parse_json_loose(stripped)
            if isinstance(data, list):
                return [r for r in data if isinstance(r, dict)], []
        except DanmakuError:
            pass
    for no, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or _FENCE.match(s) or s.startswith("#") or s.startswith("//"):
            continue
        if s.endswith(","):
            s = s[:-1]
        try:
            obj = json.loads(s)
        except json.JSONDecodeError as e:
            errors.append(f"第 {no} 行不是合法 JSON：{e.msg}")
            continue
        if isinstance(obj, dict):
            records.append(obj)
        else:
            errors.append(f"第 {no} 行不是 JSON 对象")
    return records, errors


def read_jsonl(path: str | os.PathLike) -> list[dict]:
    records, _ = parse_jsonl_text(Path(path).read_text(encoding="utf-8-sig"))
    return records


def write_jsonl(path: str | os.PathLike, records: Iterable[dict]) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="\n") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return p


def read_text_auto(path: str | os.PathLike) -> str:
    """Read text trying UTF-8 first, then GB18030 (common for Chinese novels)."""
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


# ------------------------------------------------------------------------- time

def fmt_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    total = int(sec)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def parse_time(value: Any) -> float:
    """Accept 83.5, "83.5", "01:23", "1:02:03", "01:23.5"."""
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if not s:
        raise ValueError("empty time")
    if ":" not in s:
        return float(s)
    parts = s.split(":")
    total = 0.0
    for p in parts:
        total = total * 60 + float(p)
    return total


def fmt_pos(t: float, unit: str, page: str = "第{n}页") -> str:
    """`page`: how the language of the output writes a page number (Lang.pos fills it in)."""
    if unit == "s":
        return fmt_time(t)
    if unit == "para":
        return f"P{int(t)}"
    if unit == "page":
        return page.format(n=int(t))
    return str(t)


# ------------------------------------------------------------------------- text

def char_width(ch: str) -> float:
    """Width in em of one character for danmaku layout."""
    if ch in "​‍️":
        return 0.0
    eaw = unicodedata.east_asian_width(ch)
    if eaw in ("W", "F"):
        return 1.0
    if ord(ch) >= 0x1F000:  # emoji and pictographs
        return 1.0
    return 0.56


def text_width(text: str) -> float:
    return sum(char_width(c) for c in text)


def is_dark(color: int) -> bool:
    """Dark danmaku colors get a light outline, or they vanish on dark frames."""
    r, g, b = (color >> 16) & 255, (color >> 8) & 255, color & 255
    return 0.299 * r + 0.587 * g + 0.114 * b < 110


_CJK = re.compile(r"[㐀-鿿豈-﫿]")


def cjk_ratio(text: str) -> float:
    if not text:
        return 0.0
    return len(_CJK.findall(text)) / max(1, len(text))


def bigrams(text: str) -> set[str]:
    t = re.sub(r"[\s，。！？、,.!?~…：:；;“”\"'（）()【】\[\]]+", "", text)
    if len(t) < 2:
        return {t} if t else set()
    return {t[i : i + 2] for i in range(len(t) - 1)}


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


# ------------------------------------------------------------------------ seeds

def stable_seed(*parts: Any) -> int:
    h = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()
    return int(h[:12], 16)


def data_path(name: str) -> Path:
    return Path(__file__).resolve().parent / "data" / name


def skill_root() -> Path:
    """The skill folder (…/danmaku) that holds SKILL.md and references/."""
    return Path(__file__).resolve().parents[2]


def reference_path(name: str) -> Path:
    """references/ next to SKILL.md; a pip-installed wheel ships a copy as danmakugen/references/."""
    p = skill_root() / "references" / name
    if p.exists():
        return p
    return Path(__file__).resolve().parent / "references" / name


def home_dir() -> Path:
    env = os.environ.get("DANMAKU_HOME")
    p = Path(env) if env else Path.home() / ".ai-danmaku-generator"
    return p


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))
