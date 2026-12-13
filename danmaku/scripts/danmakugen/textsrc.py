"""Novel / article input: split into chapters and numbered paragraphs."""

from __future__ import annotations

import re
from pathlib import Path

from .util import read_text_auto

TEXT_EXTS = {".txt", ".md", ".markdown", ".text"}

_CHAPTER = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:"
    r"第[0-9零〇一二三四五六七八九十百千两]+[章节回卷集话部篇]"
    r"|chapter\s+\d+|序章|楔子|引子|尾声|番外|后记|前言"
    r")",
    re.I,
)
_MD_HEADING = re.compile(r"^\s*#{1,6}\s+(.+)$")


def load_text(path: str | Path, max_paragraph_chars: int = 400) -> dict:
    raw = read_text_auto(path)
    raw = raw.replace("\r\n", "\n").replace("\r", "\n").replace("　", " ")
    lines = [ln.strip() for ln in raw.split("\n")]
    paragraphs: list[dict] = []
    chapters: list[dict] = []
    title = Path(path).stem
    buf: list[str] = []
    # a short first line without sentence punctuation is the book title, not a paragraph
    first = next((i for i, ln in enumerate(lines) if ln), None)
    if first is not None:
        head = lines[first].strip("#《》 ").strip()
        if head and len(head) <= 30 and not re.search(r"[。，！？!?,.：:“”\"]", head) and not _CHAPTER.match(lines[first]):
            title = head
            lines[first] = ""

    def flush():
        if buf:
            text = "".join(buf).strip()
            buf.clear()
            if text:
                for piece in _split_long(text, max_paragraph_chars):
                    paragraphs.append({"idx": len(paragraphs) + 1, "text": piece, "chapter": max(0, len(chapters) - 1)})

    for ln in lines:
        if not ln:
            flush()
            continue
        heading = None
        mh = _MD_HEADING.match(ln)
        if mh:
            heading = mh.group(1).strip()
        elif _CHAPTER.match(ln) and len(ln) <= 40:
            heading = ln.strip("# ").strip()
        if heading:
            flush()
            chapters.append({"title": heading, "start": len(paragraphs) + 1})
            continue
        # most web novels put one paragraph per line
        buf.append(ln)
        flush()
    flush()
    if not chapters:
        chapters.append({"title": title, "start": 1})
    for i, ch in enumerate(chapters):
        nxt = chapters[i + 1]["start"] if i + 1 < len(chapters) else len(paragraphs) + 1
        ch["end"] = max(ch["start"], nxt - 1)
    if len(chapters) == 1 and chapters[0]["title"] != title:
        title = chapters[0]["title"]
    return {"title": title, "chapters": chapters, "paragraphs": paragraphs, "chars": sum(len(p["text"]) for p in paragraphs)}


def _split_long(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts = re.split(r"(?<=[。！？!?…」”])", text)
    out: list[str] = []
    cur = ""
    for p in parts:
        if not p:
            continue
        if len(cur) + len(p) > limit and cur:
            out.append(cur)
            cur = p
        else:
            cur += p
    if cur:
        out.append(cur)
    return out
