"""Novel / article input (.txt, .md, .epub): split into chapters and numbered paragraphs."""

from __future__ import annotations

import re
from pathlib import Path

from . import epub
from .lang import Lang, get_lang

TEXT_EXTS = {".txt", ".md", ".markdown", ".text"}

CHAPTER = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:"
    r"第\s*[0-9０-９零〇一二三四五六七八九十百千两]+\s*(?:[章节節卷集话話部篇]|回(?![合中里裡说說书書]))"
    r"|chapter\s+\d+|番外|(?:序章|楔子|引子|尾声|尾聲|后记|後記|前言)(?=$|[\s:：、.·\-—（(《0-9一二三四五六七八九十])"
    r")",
    re.I,
)
_MD_HEADING = re.compile(r"^\s*#{1,6}\s+(.+)$")


def load_text(path: str | Path, lang: str | Lang = "zh") -> dict:
    lang = get_lang(lang)
    if Path(path).suffix.lower() in epub.EPUB_EXTS:
        return epub.load_novel(path, lambda text: _split_long(text, lang))
    raw = lang.read_text(path)
    raw = raw.replace("\r\n", "\n").replace("\r", "\n").replace("　", " ")
    lines = [ln.strip() for ln in raw.split("\n")]
    if lang.words:
        lines = _unwrap(lines)
    paragraphs: list[dict] = []
    chapters: list[dict] = []
    title = Path(path).stem

    def is_heading(line: str) -> bool:
        return bool(CHAPTER.match(line) or re.match(lang.chapter, line))

    buf: list[str] = []
    # a short first line without sentence punctuation is the book title, not a paragraph
    first = next((i for i, ln in enumerate(lines) if ln), None)
    if first is not None:
        head = lines[first].strip("#《》 ").strip()
        if head and len(head) <= lang.title_max and not re.search(r"[。，！？!?,.：:“”\"]", head) and not is_heading(lines[first]):
            title = head
            lines[first] = ""

    def flush():
        if buf:
            text = "".join(buf).strip()
            buf.clear()
            if text:
                for piece in _split_long(text, lang):
                    paragraphs.append({"idx": len(paragraphs) + 1, "text": piece, "chapter": max(0, len(chapters) - 1)})

    for ln in lines:
        if not ln:
            flush()
            continue
        heading = None
        mh = _MD_HEADING.match(ln)
        if mh:
            heading = mh.group(1).strip()
        elif is_heading(ln) and len(ln) <= lang.heading_max:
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


def chapter_sizes(doc: dict) -> list[dict]:
    """The chapters with their number of characters."""
    size = [0] * len(doc["chapters"])
    for p in doc["paragraphs"]:
        size[p["chapter"]] += len(p["text"])
    return [dict(c, size=n) for c, n in zip(doc["chapters"], size)]


def select_chapters(doc: dict, numbers: list[int]) -> dict:
    """Only these chapters (1 = the first). Paragraphs are numbered from 1 again; every chapter keeps `no`, its place in the whole work,
    and `source_start`, the number of its first paragraph there."""
    wanted = {n - 1 for n in numbers}
    kept = [p for p in doc["paragraphs"] if p["chapter"] in wanted]
    new_index = {i: k for k, i in enumerate(sorted(wanted))}
    paragraphs = [dict(p, idx=k, chapter=new_index[p["chapter"]]) for k, p in enumerate(kept, 1)]
    chapters = []
    for i in sorted(wanted):
        ch = doc["chapters"][i]
        start = 1 + sum(1 for p in kept if p["idx"] < ch["start"])
        count = sum(1 for p in kept if p["chapter"] == i and p["idx"] >= ch["start"])
        chapters.append({"title": ch["title"], "start": start, "end": max(start, start + count - 1), "no": i + 1, "source_start": ch["start"]})
    return dict(doc, paragraphs=paragraphs, chapters=chapters, chars=sum(len(p["text"]) for p in paragraphs))


def _unwrap(lines: list[str]) -> list[str]:
    """Plain-text English books often break every line at some 70 characters and end a paragraph with an empty line."""
    blocks, cur = [], []
    for ln in [*lines, ""]:
        if ln:
            cur.append(ln)
        elif cur:
            blocks.append(cur)
            cur = []
    full = sum(1 for b in blocks for ln in b[:-1] if len(ln) >= 50)  # a line that was broken is nearly full
    broken = sum(len(b) - 1 for b in blocks)
    if not broken or max(map(len, lines)) > 90 or full < 0.6 * broken:
        return lines
    return [ln for b in blocks for ln in (" ".join(b), "")]


def _split_long(text: str, lang: Lang) -> list[str]:
    limit = lang.para_max
    if len(text) <= limit:
        return [text]
    parts = re.split(lang.sentence, text)
    if lang.words:  # split at the spaces, so put them back
        parts = [p + " " for p in parts[:-1]] + parts[-1:]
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
    return [p.strip() for p in out] if lang.words else out
