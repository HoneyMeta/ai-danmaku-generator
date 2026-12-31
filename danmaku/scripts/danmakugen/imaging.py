"""Pillow helpers: perceptual hash, contact sheets, CJK font lookup."""

from __future__ import annotations

import os
import struct
import sys
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .lang import Lang, get_lang

FONT_CANDIDATES = {
    "win32": [
        "C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/Deng.ttf", "C:/Windows/Fonts/simsun.ttc",
    ],
    "darwin": [
        "/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc", "/Library/Fonts/Arial Unicode.ttf",
    ],
    "linux": [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc", "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf", "/usr/share/fonts/wenquanyi/wqy-microhei/wqy-microhei.ttc",
    ],
}


def _platform() -> str:
    return "win32" if sys.platform == "win32" else "darwin" if sys.platform == "darwin" else "linux"


@lru_cache(maxsize=None)
def find_cjk_font(explicit: str | None = None, lang: str | Lang = "zh") -> str | None:
    """The bold font of the danmaku. Another language than Chinese may put fonts of its own before and after the list."""
    if explicit and Path(explicit).exists():
        return explicit
    env = os.environ.get("DANMAKU_FONT")
    if env and Path(env).exists():
        return env
    key, lang = _platform(), get_lang(lang)
    for p in [*lang.fonts.get(key, []), *FONT_CANDIDATES[key], *(bold for bold, _ in lang.fonts_last.get(key, []))]:
        if Path(p).exists():
            return p
    # last resort: scan common dirs
    for d in ("/usr/share/fonts", "/usr/local/share/fonts", str(Path.home() / ".fonts")):
        if Path(d).exists():
            for f in Path(d).rglob("*"):
                n = f.name.lower()
                if f.suffix.lower() in (".ttc", ".otf", ".ttf") and any(k in n for k in ("cjk", "wqy", "hei", "noto sans sc", "sourcehan")):
                    return str(f)
    return None


REGULAR_CANDIDATES = {
    "win32": ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/Deng.ttf", "C:/Windows/Fonts/simsun.ttc"],
    "darwin": ["/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc"],
    "linux": ["/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
              "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"],
}


@lru_cache(maxsize=None)
def find_regular_font(explicit: str | None = None, lang: str | Lang = "zh") -> str | None:
    """Regular weight for body text (reading pages); falls back to the danmaku font."""
    if explicit and Path(explicit).exists():
        return explicit
    if os.environ.get("DANMAKU_FONT"):
        return find_cjk_font(None)
    key, lang = _platform(), get_lang(lang)
    for p in [*lang.fonts_regular.get(key, []), *REGULAR_CANDIDATES[key], *(regular for _, regular in lang.fonts_last.get(key, []))]:
        if Path(p).exists():
            return p
    return find_cjk_font(None, lang)


def font_family(path: str | Path, lang: str | Lang = "zh") -> str | None:
    """The family name libass finds this font file under: the Windows names in its name table
    (of a collection such as Noto Sans CJK, the face for the language)."""
    names: list[str] = []
    try:
        with open(path, "rb") as f:
            faces = [0]
            if f.read(4) == b"ttcf":
                _, count = struct.unpack(">II", f.read(8))
                faces = list(struct.unpack(f">{count}I", f.read(4 * count)))
            for face in faces:
                f.seek(face)
                tables = [struct.unpack(">4sIII", f.read(16)) for _ in range(struct.unpack(">4xH6x", f.read(12))[0])]
                at, size = next((off, size) for tag, _, off, size in tables if tag == b"name")
                f.seek(at)
                table = f.read(size)
                count, strings = struct.unpack(">2xHH", table[:6])
                found = []
                for i in range(count):
                    platform, _, lcid, name_id, size, pos = struct.unpack_from(">6H", table, 6 + 12 * i)
                    if platform == 3 and name_id == 1:
                        found.append((lcid != 0x409, table[strings + pos:strings + pos + size].decode("utf-16-be")))
                names += [name for _, name in sorted(found)[:1]]  # English if there is one
    except (OSError, struct.error, StopIteration, UnicodeDecodeError):
        pass
    if names:
        return next((n for n in names if n.endswith(get_lang(lang).font_face)), names[0])
    try:
        return ImageFont.truetype(str(path), size=20).getname()[0]
    except OSError:
        return None


@lru_cache(maxsize=64)
def load_font(size: int, path: str | None = None, regular: bool = False, lang: str | Lang = "zh") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    fp = find_regular_font(path, lang) if regular else find_cjk_font(path, lang)
    if fp:
        try:
            return ImageFont.truetype(fp, size=size)
        except OSError:
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # very old Pillow
        return ImageFont.load_default()


def dhash(path: str | Path, size: int = 8) -> int:
    with Image.open(path) as im:
        g = im.convert("L").resize((size + 1, size), Image.Resampling.BILINEAR)
        px = g.tobytes()
    bits = 0
    for row in range(size):
        for col in range(size):
            left = px[row * (size + 1) + col]
            right = px[row * (size + 1) + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return bits


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def build_sheet(cells: list[tuple[Path, str]], out: str | Path, cols: int = 3, cell_width: int = 512, label_h: int = 34) -> Path:
    """Grid of frames with a label strip ("#12  03:24") under each cell."""
    if not cells:
        raise ValueError("no cells")
    with Image.open(cells[0][0]) as first:
        ratio = first.height / first.width
    cell_h = int(round(cell_width * ratio))
    rows = (len(cells) + cols - 1) // cols
    gap = 6
    W = cols * cell_width + (cols + 1) * gap
    H = rows * (cell_h + label_h) + (rows + 1) * gap
    sheet = Image.new("RGB", (W, H), (24, 24, 28))
    draw = ImageDraw.Draw(sheet)
    font = load_font(22)
    for i, (path, label) in enumerate(cells):
        r, c = divmod(i, cols)
        x = gap + c * (cell_width + gap)
        y = gap + r * (cell_h + label_h + gap)
        with Image.open(path) as im:
            im = im.convert("RGB").resize((cell_width, cell_h), Image.Resampling.LANCZOS)
            sheet.paste(im, (x, y))
        draw.rectangle([x, y + cell_h, x + cell_width, y + cell_h + label_h], fill=(0, 0, 0))
        draw.text((x + 10, y + cell_h + 5), label, fill=(255, 214, 10), font=font)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=86)
    return out


def fit_image(src: str | Path, out: str | Path, max_w: int = 1200, max_h: int = 2400) -> tuple[Path, int, int]:
    with Image.open(src) as im:
        im = im.convert("RGB")
        im.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        im.save(out, quality=88)
        return out, im.width, im.height


def hex_color(color: int) -> tuple[int, int, int]:
    return ((color >> 16) & 255, (color >> 8) & 255, color & 255)
