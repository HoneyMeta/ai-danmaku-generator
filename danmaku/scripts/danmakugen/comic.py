"""Comic / manga input: a folder of pictures (or of chapter folders), a .cbz/.zip archive, a .pdf, a picture .epub, or a single picture."""

from __future__ import annotations

import re
import shutil
import statistics
import zipfile
from contextlib import contextmanager
from pathlib import Path

from . import epub
from .imaging import fit_image
from .util import DanmakuError

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}
ARCHIVE_EXTS = {".cbz", ".zip"}
PDF_EXTS = {".pdf"}
MAX_WIDTH = 1080


def _natural_key(name: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def _is_picture(name: str) -> bool:
    """Not the resource forks a Mac puts into archives (__MACOSX/._001.jpg)."""
    parts = name.replace("\\", "/").split("/")
    return Path(name).suffix.lower() in IMAGE_EXTS and "__MACOSX" not in parts and not parts[-1].startswith("._")


def _folder_pictures(path: Path) -> list[Path]:
    """The pictures in the folder itself, or else those in its chapter folders (at most two levels down)."""
    own = [f for f in path.iterdir() if f.is_file() and _is_picture(f.name)]
    if own:
        return sorted(own, key=lambda f: _natural_key(f.name))
    found: list[Path] = []
    for pattern in ("*/*", "*/*/*"):
        for f in path.glob(pattern):
            folders = f.relative_to(path).parts[:-1]
            if f.is_file() and _is_picture(f.name) and not any(p.startswith(".") or p.endswith(".danmaku") for p in folders):
                found.append(f)
    return sorted(found, key=lambda f: [_natural_key(p) for p in f.relative_to(path).parts])


def is_comic_input(path: Path) -> bool:
    if path.is_dir():
        return bool(_folder_pictures(path))
    return path.suffix.lower() in IMAGE_EXTS | ARCHIVE_EXTS | PDF_EXTS


# --------------------------------------------------------------------- pdf

@contextmanager
def _open_pdf(path: Path):
    try:
        import pypdfium2 as pdfium
    except ImportError as e:
        raise DanmakuError("读 PDF 需要 pypdfium2：pip install pypdfium2") from e
    try:
        pdf = pdfium.PdfDocument(str(path))
    except pdfium.PdfiumError as e:
        hint = "有打开密码，请先去掉密码" if "password" in str(e).lower() else "文件可能损坏"
        raise DanmakuError(f"打不开这个 PDF：{path.name}（{hint}）") from e
    try:
        yield pdf
    finally:
        pdf.close()


def pdf_is_text(path: Path) -> bool:
    """A PDF of a novel or an article: the typical page has a page full of characters."""
    with _open_pdf(path) as pdf:
        n = len(pdf)
        counts = []
        for i in sorted({round(k * (n - 1) / 8) for k in range(9)}) if n else []:
            text = pdf[i].get_textpage()
            counts.append(text.count_chars())
        return bool(counts) and statistics.median(counts) > 400


def _pdf_entries(path: Path) -> list[dict]:
    with _open_pdf(path) as pdf:
        marks: dict[int, str] = {}
        for bm in pdf.get_toc(max_depth=2):
            dest = bm.get_dest()
            index = dest.get_index() if dest else None
            if index is not None and (bm.get_title() or "").strip():
                marks[index] = bm.get_title().strip()  # the deeper of two marks on one page is the chapter
        out, chapter = [], None
        for i in range(len(pdf)):
            chapter = marks.get(i, chapter)
            out.append({"name": f"第 {i + 1} 页", "chapter": chapter, "index": i})
        return out


# ------------------------------------------------------------------- pages

def list_pages(src: str | Path) -> dict:
    """{"title", "pages": [{"name", "chapter"}], "chapters": [{"title", "start", "end", "size"}]} without unpacking anything."""
    src = Path(src)
    ext = src.suffix.lower()
    title = src.name if src.is_dir() else src.stem
    if src.is_dir():
        pages = [{"name": f.relative_to(src).as_posix(), "chapter": "/".join(f.relative_to(src).parts[:-1]) or None} for f in _folder_pictures(src)]
    elif ext in ARCHIVE_EXTS:
        try:
            with zipfile.ZipFile(src) as zf:
                names = sorted((n for n in zf.namelist() if _is_picture(n) and not n.endswith("/")), key=_natural_key)
        except zipfile.BadZipFile as e:
            raise DanmakuError(f"打不开这个压缩包：{src.name}（文件损坏，或者其实是 RAR；请解压成文件夹再试）") from e
        pages = [{"name": n, "chapter": n.rpartition("/")[0] or None} for n in names]
    elif ext in PDF_EXTS:
        pages = _pdf_entries(src)
    elif ext in epub.EPUB_EXTS:
        name, pages = epub.comic_pages(src)
        title = name or title
    else:
        pages = [{"name": src.name, "chapter": None}] if ext in IMAGE_EXTS else []
    if not pages:
        raise DanmakuError(f"没有找到漫画图片：{src}")
    chapters: list[dict] = []
    for i, p in enumerate(pages, 1):
        if not chapters or p["chapter"] != chapters[-1]["path"]:
            chapters.append({"title": (p["chapter"] or "").split("/")[-1] or title, "path": p["chapter"], "start": i, "end": i, "size": 0})
        chapters[-1]["end"] = i
        chapters[-1]["size"] += 1
    for ch in chapters:
        del ch["path"]
    return {"title": title, "pages": pages, "chapters": chapters if len(chapters) > 1 else []}


def load_pages(src: str | Path, out_dir: str | Path, max_width: int = MAX_WIDTH, *, listing: dict | None = None, numbers: list[int] | None = None) -> list[dict]:
    """Copy the pages (all, or only `numbers`), resized, into out_dir/pages/pNNN.jpg in reading order."""
    src, out_dir = Path(src), Path(out_dir)
    entries = (listing or list_pages(src))["pages"]
    numbers = numbers or list(range(1, len(entries) + 1))
    pages_dir = out_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    for old in pages_dir.glob("p*.jpg"):
        old.unlink()
    unpacked = out_dir / "_archive"
    pages = []
    with _reader(src, unpacked) as fetch:
        for i, number in enumerate(numbers, 1):
            entry = entries[number - 1]
            try:
                out, w, h = fit_image(fetch(entry, i), pages_dir / f"p{i:03d}.jpg", max_w=max_width, max_h=max_width * 4)
            except OSError as e:
                raise DanmakuError(f"第 {number} 页的图片打不开：{entry['name']}（{e}）") from e
            page = {"page": i, "file": out.relative_to(out_dir).as_posix(), "width": w, "height": h, "source": entry["name"].split("/")[-1]}
            if number != i:
                page["source_page"] = number
            pages.append(page)
    shutil.rmtree(unpacked, ignore_errors=True)
    return pages


@contextmanager
def _reader(src: Path, unpacked: Path):
    """fetch(entry, i) → a picture file, for each kind of source."""
    ext = src.suffix.lower()
    if src.is_dir():
        yield lambda entry, i: src / entry["name"]
        return
    if ext in IMAGE_EXTS:
        yield lambda entry, i: src
        return
    unpacked.mkdir(parents=True, exist_ok=True)
    if ext in PDF_EXTS:
        with _open_pdf(src) as pdf:
            def render(entry, i):
                page = pdf[entry["index"]]
                target = unpacked / f"{i:04d}.bmp"  # quick to write, deleted again below
                page.render(scale=min(8.0, MAX_WIDTH / max(1.0, page.get_width()))).to_pil().save(target)
                page.close()
                return target
            yield render
        return
    with zipfile.ZipFile(src) as zf:
        def extract(entry, i):
            target = unpacked / f"{i:04d}{Path(entry['name']).suffix.lower()}"
            target.write_bytes(zf.read(entry["name"]))
            return target
        yield extract
