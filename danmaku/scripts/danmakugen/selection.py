"""Work on part of a long novel or comic: `--chapters 3-5,8`, `--chapters 第12章-第15章`, `--pages 10-24`."""

from __future__ import annotations

import re
import unicodedata

from .util import DanmakuError, stable_seed

_DIGITS = {c: i for i, c in enumerate("零一二三四五六七八九")} | {"〇": 0, "两": 2}
_UNITS = {"十": 10, "百": 100, "千": 1000}
_RANGE = re.compile(r"^(\d*)\s*[-~–—]\s*(\d*)$")


def _cn_number(text: str) -> int:
    if not any(c in _UNITS or c == "万" for c in text):
        return int("".join(str(_DIGITS[c]) for c in text))
    total = section = digit = 0
    for c in text:
        if c in _DIGITS:
            digit = _DIGITS[c]
        elif c == "万":
            total, section, digit = (total + section + digit) * 10000, 0, 0
        else:
            section += (digit or 1) * _UNITS[c]
            digit = 0
    return total + section + digit


def normalize(title: str) -> str:
    """第十二章 / 第 12 章 / 第１２章 → 第12章; spaces and case do not matter."""
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", title or "")).lower()
    return re.sub(r"第0*([零〇一二三四五六七八九十百千万两]+|\d+)(?=[章节節回卷集话話部篇])",
                  lambda m: f"第{m.group(1) if m.group(1).isdigit() else _cn_number(m.group(1))}", text)


def _numbers(token: str, total: int, unit: str) -> list[int] | None:
    """5 / 3-5 / 10- (to the end) / -5; None when the token is not numeric."""
    if token.isdigit():
        a = b = int(token)
    else:
        m = _RANGE.match(token)
        if not m or not (m.group(1) or m.group(2)):
            return None
        a, b = int(m.group(1) or 1), int(m.group(2) or total)
    if a < 1 or a > b or a > total or (b > total and token.isdigit()):
        raise DanmakuError(f"没有第 {token} {unit}：一共 {total} {unit}")
    return list(range(a, min(b, total) + 1))


def _tokens(spec) -> list[str]:
    if isinstance(spec, (int, str)):
        spec = [spec]
    return [t.strip() for part in spec for t in re.split(r"[,，、;；]", unicodedata.normalize("NFKC", str(part))) if t.strip()]


def pick_pages(spec, total: int) -> list[int]:
    out: set[int] = set()
    for token in _tokens(spec):
        nums = _numbers(re.sub(r"[第页p]", "", token, flags=re.I), total, "页")
        if nums is None:
            raise DanmakuError(f"看不懂页码：{token}（例子：--pages 10-24,30）")
        out.update(nums)
    if not out:
        raise DanmakuError("--pages 是空的（例子：--pages 10-24,30）")
    return sorted(out)


def _find(token: str, chapters: list[dict]) -> int | None:
    """The one chapter a title fragment means; chapters without text (volume headings, a contents page) only when nothing else fits."""
    want = normalize(token)
    titles = [normalize(c["title"]) for c in chapters]
    for test in (lambda t: t == want, lambda t: t.startswith(want), lambda t: want in t):
        hits = [i for i, t in enumerate(titles) if test(t)]
        hits = [i for i in hits if chapters[i].get("size")] or hits
        if len(hits) > 1:
            some = "；".join(f"{i + 1} {chapters[i]['title']}" for i in hits[:6])
            raise DanmakuError(f"有 {len(hits)} 章都叫“{token}”，请改用编号：{some}{' ……' if len(hits) > 6 else ''}")
        if hits:
            return hits[0]
    return None


def pick_chapters(spec, chapters: list[dict]) -> list[int]:
    """Numbers are places in the list of the `chapters` command, anything else a title or part of one."""
    out: set[int] = set()
    for token in _tokens(spec):
        nums = _numbers(token, len(chapters), "章")
        if nums is not None:
            out.update(nums)
            continue
        one = _find(token, chapters)
        if one is not None:
            out.add(one + 1)
            continue
        for m in re.finditer(r"[-~–—到至]", token):
            left, right = token[: m.start()].strip(), token[m.end() :].strip()
            if not left or not right:
                continue
            a, b = (_find(x, chapters) if not x.isdigit() else int(x) - 1 for x in (left, right))
            if a is not None and b is not None and 0 <= a <= b < len(chapters):
                out.update(range(a + 1, b + 2))
                break
        else:
            raise DanmakuError(f"找不到这一章：{token}。先运行 chapters 命令看目录，再用编号（3-5,8）或标题（第12章-第15章）")
    if not out:
        raise DanmakuError("--chapters 是空的（例子：--chapters 3-5,8）")
    return sorted(out)


def compact(numbers: list[int]) -> str:
    """[3, 4, 5, 8] → 3-5_8, used in folder names; different selections never share a name."""
    runs: list[list[int]] = []
    for n in numbers:
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    text = "_".join(str(a) if a == b else f"{a}-{b}" for a, b in runs)
    return text if len(text) <= 40 else f"{numbers[0]}-{numbers[-1]}x{len(numbers)}-{stable_seed(text) % 0xFFFFFF:06x}"
