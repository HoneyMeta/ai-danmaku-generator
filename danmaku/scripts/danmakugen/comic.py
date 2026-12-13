"""Comic / manga input: an image folder, a .cbz/.zip archive, or a single image."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

from .imaging import fit_image
from .util import DanmakuError

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}
ARCHIVE_EXTS = {".cbz", ".zip"}


def _natural_key(name: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def is_comic_input(path: Path) -> bool:
    if path.is_dir():
        return any(f.suffix.lower() in IMAGE_EXTS for f in path.iterdir())
    return path.suffix.lower() in IMAGE_EXTS | ARCHIVE_EXTS


def load_pages(src: str | Path, out_dir: str | Path, max_width: int = 1080) -> list[dict]:
    """Copy pages (resized) into out_dir/pages/pNNN.jpg in reading order."""
    src = Path(src)
    out_dir = Path(out_dir)
    pages_dir = out_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    sources: list[Path] = []
    if src.is_dir():
        sources = sorted((f for f in src.iterdir() if f.suffix.lower() in IMAGE_EXTS), key=lambda f: _natural_key(f.name))
    elif src.suffix.lower() in ARCHIVE_EXTS:
        extract_to = out_dir / "_archive"
        extract_to.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(src) as zf:
            names = sorted((n for n in zf.namelist() if Path(n).suffix.lower() in IMAGE_EXTS and not n.endswith("/")), key=_natural_key)
            for i, n in enumerate(names):
                target = extract_to / f"{i:04d}{Path(n).suffix.lower()}"
                with zf.open(n) as fsrc:
                    target.write_bytes(fsrc.read())
                sources.append(target)
    elif src.suffix.lower() in IMAGE_EXTS:
        sources = [src]
    if not sources:
        raise DanmakuError(f"没有找到漫画图片：{src}")
    pages = []
    for i, f in enumerate(sources, 1):
        out, w, h = fit_image(f, pages_dir / f"p{i:03d}.jpg", max_w=max_width, max_h=max_width * 4)
        pages.append({"page": i, "file": str(out.relative_to(out_dir)).replace("\\", "/"), "width": w, "height": h, "source": f.name})
    return pages
