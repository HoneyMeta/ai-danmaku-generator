"""EPUB input (standard library only): novels become chapters and paragraphs, picture
EPUBs (comics, manga) a list of page images in reading order."""

from __future__ import annotations

import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

from .util import DanmakuError

EPUB_EXTS = {".epub"}
BEFORE = "正文之前"

BLOCKS = {"address", "article", "aside", "blockquote", "body", "br", "caption", "center", "dd", "div", "dl", "dt", "figcaption", "figure", "footer",
          "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section", "table", "td", "th", "tr", "ul"}
SILENT = {"head", "script", "style", "rt", "rp", "template", "math"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr", "image"}
GUTENBERG = ("pg-header", "pg-footer", "pg-machine-header")  # licence text around the books of gutenberg.org
FONT_OBFUSCATION = ("http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC")
# pages around the story that no reader comments on
FRONT_MATTER = re.compile(r"^(?:封面|封底|书封|扉页|书名页|版权(?:信息|页|声明|所有)?|目录|总目录|cover(?: page)?|title ?page|half ?title(?: page)?|copyright(?: page| notice)?"
                          r"|colophon|imprint|(?:table of )?contents|toc|the full project gutenberg license|表紙|目次|奥付)$", re.I)


def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _attr(attrs: dict, name: str) -> str:
    """An attribute with or without its namespace prefix."""
    for k, v in attrs.items():
        if k == name or k.endswith(":" + name) or k.endswith("}" + name):
            return v or ""
    return ""


_HAN = "\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef\u3000-\u303f“”‘’…—"


_RULE = re.compile(r"^[\s*＊\-—–―─━_=~～·•●○◆◇■□▲△☆★※#＃+]*$")  # * * *, ————; not ……, which is something people say


def _unwrap(text: str) -> list[str]:
    """Paragraphs of one block: lines wrapped at a fixed width are joined, an indented line or a chapter line starts a new one."""
    from .textsrc import CHAPTER

    out: list[str] = []
    for line in re.split(r"[\r\n]+", text):
        plain = _squash(line)
        chapter = bool(CHAPTER.match(plain)) and len(plain) <= 40
        if _RULE.match(plain):
            if plain and out:
                out[-1] = out[-1].rstrip("\0") + "\0"
            continue
        if not out or chapter or line.startswith("\u3000\u3000") or out[-1].endswith("\0"):
            out.append(plain + ("\0" if chapter and "\n" in text else ""))
        else:
            joint = "" if re.search(f"[{_HAN}]$", out[-1]) and re.match(f"[{_HAN}]", plain) else " "
            out[-1] += joint + plain
    return [t.rstrip("\0") for t in out]


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("　", " ").replace("​", "").replace("﻿", "")).strip()


def _key(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", text or "").lower()


def _decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    m = re.search(rb"""(?:encoding|charset)\s*=\s*["']?\s*([\w.-]+)""", raw[:1000])
    for enc in ("utf-8-sig", m.group(1).decode("ascii") if m else "", "gb18030"):
        try:
            if enc:
                return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def _xml(raw: bytes, name: str) -> ET.Element:
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", _decode(raw)).lstrip()
    for candidate in (text, re.sub(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", re.sub(r"&nbsp;", " ", text))):
        try:
            return ET.fromstring(candidate)
        except ET.ParseError:
            continue
    raise DanmakuError(f"EPUB 里的 {name} 读不出来，文件可能损坏。可以用 Calibre 重新转换一次再试")


class _Page(HTMLParser):
    """One content document as a list of events: ("p", text), ("h", level, text), ("img", src), ("id", anchor)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.events: list[tuple] = []
        self.buf: list[str] = []
        self.skip: list[str] = []
        self.heading = 0
        self.links = 0
        self.link_chars = 0
        self.in_link = 0

    def _flush(self):
        raw = "".join(self.buf)
        self.buf.clear()
        if self.heading:
            if raw.strip():
                self.events.append(("h", self.heading, _squash(raw)))
        else:
            self.events.extend(("p", text) for text in _unwrap(raw))

    def handle_starttag(self, tag, attrs):
        tag = tag.rsplit(":", 1)[-1]
        a = dict(attrs)
        if self.skip:
            if tag == self.skip[0] and tag not in VOID:
                self.skip.append(tag)
            return
        kind = _attr(a, "type").split()
        extra = "noteref" in kind or "pagebreak" in kind or a.get("role") in ("doc-noteref", "doc-pagebreak") or a.get("id") in GUTENBERG
        if tag in SILENT or extra or (tag == "aside" and {"footnote", "footnotes", "rearnote", "endnote"} & set(kind)):
            if tag not in VOID:
                self.skip.append(tag)
            return
        if tag in BLOCKS:
            self._flush()
        if tag[:1] == "h" and tag[1:] in ("1", "2", "3", "4", "5", "6"):
            self.heading = int(tag[1:])
        anchor = _attr(a, "id") or (a.get("name") if tag == "a" else "")
        if anchor:
            self.events.append(("id", anchor))
        if tag in ("img", "image"):
            src = a.get("src") or _attr(a, "href")
            if src:
                self.events.append(("img", src))
        if tag == "a":
            self.in_link += 1
            self.links += 1

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.rsplit(":", 1)[-1] not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.rsplit(":", 1)[-1]
        if self.skip:
            if tag == self.skip[0]:
                self.skip.pop()
            return
        if tag in BLOCKS:
            self._flush()
        if tag[:1] == "h" and tag[1:] in ("1", "2", "3", "4", "5", "6"):
            self.heading = 0
        if tag == "a" and self.in_link:
            self.in_link -= 1

    def handle_data(self, data):
        if self.skip:
            return
        self.buf.append(data)
        if self.in_link:
            self.link_chars += len(data.strip())

    def close(self):
        super().close()
        self._flush()

    @property
    def text(self) -> str:
        return "".join(e[-1] for e in self.events if e[0] in ("p", "h"))


_PARSED: dict[tuple, list] = {}


class Book:
    """The parts of an EPUB this tool needs: title, reading order, table of contents."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        try:
            self.zip = zipfile.ZipFile(self.path)
            self.names = {n.lower(): n for n in self.zip.namelist()}
        except (zipfile.BadZipFile, OSError) as e:
            raise DanmakuError(f"打不开这个 EPUB：{self.path.name}（文件损坏，或者只是改了后缀）") from e
        try:
            self._open()
        except (KeyError, RuntimeError, zipfile.BadZipFile) as e:
            self.close()
            raise DanmakuError(f"这个 EPUB 缺内容或损坏：{self.path.name}（{e}）") from e
        except DanmakuError:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self.zip.close()

    def read(self, name: str) -> bytes:
        return self.zip.read(self.names[name.lower()])

    def _open(self) -> None:
        self._refuse_drm()
        opf = next((n for low, n in self.names.items() if low.endswith(".opf")), "")
        if "meta-inf/container.xml" in self.names:
            for el in _xml(self.read("META-INF/container.xml"), "container.xml").iter():
                full = unquote(el.get("full-path") or "") if _local(el.tag) == "rootfile" else ""
                if full.lower() in self.names:
                    opf = full
                    break
        if not opf:
            raise DanmakuError(f"这不是有效的 EPUB：{self.path.name}（里面没有 .opf 目录文件）")
        self.base = posixpath.dirname(opf)
        root = _xml(self.read(opf), posixpath.basename(opf))
        self.title = ""
        items: dict[str, dict] = {}
        spine: list[str] = []
        ncx_id = ""
        guide: dict[str, str] = {}
        for el in root.iter():
            tag = _local(el.tag)
            if tag == "title" and not self.title:
                self.title = _squash("".join(el.itertext()))
            elif tag == "item" and el.get("id") and el.get("href"):
                items[el.get("id")] = {"path": self._resolve(self.base, el.get("href"))[0], "type": (el.get("media-type") or "").lower(),
                                       "props": (el.get("properties") or "").split()}
            elif tag == "spine":
                ncx_id = el.get("toc") or ""
            elif tag == "itemref" and el.get("idref"):
                spine.append(el.get("idref"))
            elif tag == "reference" and el.get("href"):
                guide[self._resolve(self.base, el.get("href"))[0]] = (el.get("type") or "").lower()
        nav = next((i for i in items.values() if "nav" in i["props"]), None)
        ncx = items.get(ncx_id) or next((i for i in items.values() if i["type"] == "application/x-dtbncx+xml"), None)
        self.toc: list[tuple[int, str, str, str]] = []  # level, title, document, anchor
        if nav and nav["path"].lower() in self.names:
            self.toc = self._read_nav(nav["path"])
        if not self.toc and ncx and ncx["path"].lower() in self.names:
            self.toc = self._read_ncx(ncx["path"])
        skip = {nav["path"].lower()} if nav else set()
        skip |= {p.lower() for p, kind in guide.items() if kind in ("toc", "copyright-page", "title-page", "titlepage")}
        self.docs: list[dict] = []
        for ref in spine:
            item = items.get(ref)
            if item and item["path"].lower() in self.names and item["path"].lower() not in skip:
                self.docs.append(item)
        if not self.docs:
            raise DanmakuError(f"这个 EPUB 里没有正文：{self.path.name}")

    def _refuse_drm(self) -> None:
        if "meta-inf/encryption.xml" not in self.names:
            return
        for el in _xml(self.read("META-INF/encryption.xml"), "encryption.xml").iter():
            if _local(el.tag) == "encryptionmethod" and el.get("Algorithm") not in FONT_OBFUSCATION:
                # EncryptedKey entries have a method too, but only protected books carry them
                raise DanmakuError(f"这个 EPUB 有版权保护（DRM），内容是加密的，读不了：{self.path.name}")

    def _resolve(self, base: str, href: str) -> tuple[str, str]:
        ref, _, anchor = href.partition("#")
        return posixpath.normpath(posixpath.join(base, unquote(ref))).lstrip("/"), unquote(anchor)

    def _read_nav(self, path: str) -> list[tuple[int, str, str, str]]:
        try:
            root = _xml(self.read(path), "目录")
        except DanmakuError:
            return []
        navs = [el for el in root.iter() if _local(el.tag) == "nav"]
        nav = next((el for el in navs if "toc" in _attr(el.attrib, "type").split()), navs[0] if navs else None)
        out: list[tuple[int, str, str, str]] = []

        def walk(el, level):
            for child in el:
                tag = _local(child.tag)
                if tag == "a" and child.get("href"):
                    doc, anchor = self._resolve(posixpath.dirname(path), child.get("href"))
                    out.append((level, _squash("".join(child.itertext())), doc, anchor))
                else:
                    walk(child, level + (tag == "ol"))

        if nav is not None:
            walk(nav, 0)
        return [t for t in out if t[1]]

    def _read_ncx(self, path: str) -> list[tuple[int, str, str, str]]:
        try:
            root = _xml(self.read(path), "目录")
        except DanmakuError:
            return []
        out: list[tuple[int, str, str, str]] = []

        def walk(el, level):
            for child in el:
                tag = _local(child.tag)
                if tag == "navpoint":
                    label = next((c for c in child if _local(c.tag) == "navlabel"), None)
                    src = next((c.get("src") for c in child if _local(c.tag) == "content" and c.get("src")), "")
                    if label is not None and src:
                        doc, anchor = self._resolve(posixpath.dirname(path), src)
                        out.append((level + 1, _squash("".join(label.itertext())), doc, anchor))
                    walk(child, level + 1)
                elif tag == "navmap":
                    walk(child, level)

        walk(root, 0)
        return [t for t in out if t[1]]

    # -------------------------------------------------------------- content

    def pages(self) -> list[tuple[dict, _Page | None]]:
        """Every document of the reading order; None = the entry is itself a picture. The last book stays parsed:
        finding out what kind of book it is and reading it are two calls."""
        info = self.path.stat()
        key = (str(self.path.resolve()), info.st_mtime_ns, info.st_size)
        if key not in _PARSED:
            parsed: list[tuple[dict, _Page | None]] = []
            for doc in self.docs:
                if doc["type"].startswith("image/") and "svg" not in doc["type"]:
                    parsed.append((doc, None))
                    continue
                page = _Page()
                page.feed(re.sub(r"<(script|style|title)\b([^>]*)/>", r"<\1\2></\1>", _decode(self.read(doc["path"]))))
                page.close()
                parsed.append((doc, page))
            _PARSED.clear()
            _PARSED[key] = parsed
        return _PARSED[key]

    def images(self) -> list[tuple[str, str]]:
        """(document, picture) for every page picture in reading order."""
        out: list[tuple[str, str]] = []
        for doc, page in self.pages():
            srcs = [doc["path"]] if page is None else [self._resolve(posixpath.dirname(doc["path"]), e[1])[0] for e in page.events
                                                       if e[0] == "img" and not e[1].startswith("data:")]
            for src in srcs:
                if src.lower() in self.names and Path(src).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp") and (doc["path"], src) not in out[-1:]:
                    out.append((doc["path"], src))
        return out

    def is_comic(self) -> bool:
        """Nearly every page is a picture and there is hardly any text."""
        images = len(self.images())
        chars = sum(len(p.text) for _, p in self.pages() if p)
        return images >= max(3, 0.6 * len(self.docs)) and chars < 150 * images


def load_novel(path: str | Path, split) -> dict:
    """The same structure as textsrc.load_text. `split(text)` cuts long paragraphs."""
    with Book(path) as book:
        title = book.title or Path(path).stem
        pages = [(doc["path"].lower(), page) for doc, page in book.pages() if page]
        toc = book.toc
    linked = {doc.lower() for _, _, doc, _ in toc}
    dropped: list[str] = []
    kept = []
    for path_, page in pages:
        first = next((e[2] for e in page.events if e[0] == "h"), "")
        contents = page.links >= 5 and page.link_chars > 0.6 * max(1, len(page.text))
        if contents or (path_ not in linked and FRONT_MATTER.match(first)):
            dropped.append(first if FRONT_MATTER.match(first) else "目录")
        else:
            kept.append((path_, page))
    depth = 2
    while True:  # books with parts > chapters > sections: go deeper while a "chapter" is as long as a small book
        doc = _build(title, kept, [t for t in toc if t[0] <= depth])
        size = [0] * len(doc["chapters"])
        for p in doc["paragraphs"]:
            size[p["chapter"]] += len(p["text"])
        if depth >= 4 or max(size, default=0) < 60000 or not any(t[0] > depth for t in toc):
            break
        depth += 1
    doc["skipped"] = dropped + doc["skipped"]
    return _split(doc, split)


def _is_chapter_line(event: tuple) -> bool:
    from .textsrc import CHAPTER

    return event[0] in ("h", "p") and len(event[-1]) <= 40 and bool(CHAPTER.match(event[-1])) and event[-1][-1] not in "。，”"


def _build(title: str, pages: list[tuple[str, _Page]], toc: list[tuple[int, str, str, str]]) -> dict:
    starts: dict[str, list[tuple[str, str]]] = {}
    for _, name, doc, anchor in toc:
        starts.setdefault(doc.lower(), []).append((anchor, name))
    # what marks the chapters: the table of contents, headings, or lines such as 第一回 (when the others only name a few parts)
    n_toc = sum(len(starts.get(p, [])) for p, _ in pages)
    n_head = sum(1 for _, page in pages for e in page.events if e[0] == "h" and e[1] <= 3 and _key(e[2]) != _key(title))
    n_line = sum(1 for _, page in pages for e in page.events if _is_chapter_line(e))
    if n_toc >= 2 and n_line < 3 * n_toc:
        by = "toc"
    elif n_head >= 2 and n_line < 3 * n_head:
        by = "heading"
    else:
        by = "line" if n_line else "heading" if n_head else "toc"

    paragraphs: list[dict] = []
    chapters: list[dict] = []
    dropped: list[str] = []
    skipping = False

    def begin(name: str) -> None:
        nonlocal skipping
        skipping = bool(FRONT_MATTER.match(name))
        if skipping:
            dropped.append(name)
        else:
            chapters.append({"title": name})

    for path, page in pages:
        anchors = {e[1] for e in page.events if e[0] == "id"}
        inside: dict[str, list[str]] = {}
        opened = ""  # titles just opened: headings that repeat them are not paragraphs
        for anchor, name in starts.get(path, []) if by == "toc" else []:
            if anchor in anchors:
                inside.setdefault(anchor, []).append(name)
            else:
                begin(name)
                opened += _key(name)
        for e in page.events:
            if e[0] == "id":
                for name in inside.get(e[1], []):
                    begin(name)
                if e[1] in inside:
                    opened = "".join(_key(n) for n in inside.pop(e[1]))
                continue
            if e[0] == "img":
                continue
            text = e[-1]
            if _RULE.match(text) or (e[0] == "h" and not paragraphs and _key(text) == _key(title)):
                continue
            if opened and len(text) <= 60 and _key(text) and (_key(text) in opened or opened in _key(text)):
                continue
            opened = ""
            if (by == "heading" and e[0] == "h" and e[1] <= 3) or (by == "line" and _is_chapter_line(e)):
                begin(text)
            elif not skipping:
                if not chapters:
                    begin(title if n_toc + n_head + n_line == 0 else BEFORE)
                paragraphs.append({"text": text, "chapter": len(chapters) - 1})
    if len(chapters) > 1 and chapters[0]["title"] == BEFORE and sum(len(p["text"]) for p in paragraphs if not p["chapter"]) < 200:
        dropped.insert(0, BEFORE)  # author, publisher, dedication: not worth a chapter of its own
        chapters.pop(0)
        paragraphs = [dict(p, chapter=p["chapter"] - 1) for p in paragraphs if p["chapter"]]
    filled = {p["chapter"] for p in paragraphs}
    if chapters and 0 not in filled and _key(chapters[0]["title"]) == _key(title):  # the title page as an entry of its own
        chapters.pop(0)
        paragraphs = [dict(p, chapter=p["chapter"] - 1) for p in paragraphs]
    return {"title": title, "chapters": chapters, "paragraphs": paragraphs, "skipped": dropped}


def _split(doc: dict, split) -> dict:
    """Cut long paragraphs, number them and give every chapter its range."""
    paragraphs = []
    for p in doc["paragraphs"]:
        for piece in split(p["text"]):
            paragraphs.append({"idx": len(paragraphs) + 1, "text": piece, "chapter": p["chapter"]})
    count = [0] * len(doc["chapters"])
    for p in paragraphs:
        count[p["chapter"]] += 1
    start = 1
    chapters = []
    for ch, n in zip(doc["chapters"], count):
        chapters.append({"title": ch["title"], "start": start, "end": max(start, start + n - 1)})
        start += n
    return {"title": doc["title"], "chapters": chapters, "paragraphs": paragraphs, "chars": sum(len(p["text"]) for p in paragraphs), "skipped": doc["skipped"]}


def comic_pages(path: str | Path) -> tuple[str, list[dict]]:
    """Title and [{name, chapter}] of a picture EPUB; the table of contents gives the chapters."""
    with Book(path) as book:
        starts = {}
        for _, name, doc, _ in book.toc:
            starts.setdefault(doc.lower(), name)
        out, chapter = [], None
        order = [doc["path"].lower() for doc in book.docs]
        seen = 0  # documents without a picture can open a chapter too
        for doc, image in book.images():
            at = order.index(doc.lower())
            for path_ in order[seen : at + 1]:
                chapter = starts.get(path_, chapter)
            seen = max(seen, at + 1)
            out.append({"name": book.names[image.lower()], "chapter": chapter})
        return book.title, out
