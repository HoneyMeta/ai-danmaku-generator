"""Everything that depends on the language of the danmaku, in one place.

Each language is one module here (constants and every string the program writes),
one folder in data/ (personas, rule templates, nicknames, memes) and one in
references/ (guides for the writer). Ids of personas, intents, moods and circles
are the same everywhere, so the planner is shared.

prepare or plan choose the language. It is stored as "lang" in manifest.json (what
the folder is for) and in plan.json (what this plan was made with), and the later
steps read it there. A file without it is Chinese."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path
from random import Random
from typing import Callable

from ..util import DanmakuError, char_width, fmt_pos, read_json, read_text_auto

CODES = ("zh", "en", "ja")
_ALIASES = {"cn": "zh", "chinese": "zh", "中文": "zh", "english": "en", "英文": "en", "英语": "en", "jp": "ja", "jpn": "ja",
            "japanese": "ja", "日文": "ja", "日语": "ja", "日本語": "ja"}

_HAN = re.compile(r"[㐀-鿿豈-﫿]")
_KANA = re.compile(r"[ぁ-ゖァ-ヺｦ-ﾟ]")
_HANGUL = re.compile(r"[가-힣]")


@dataclass(frozen=True, eq=False)
class Lang:
    """The defaults are the Chinese values. Lengths are characters, or words when `words` is set."""

    code: str
    name: str
    text: dict[str, object]                 # strings for packs, prompts, screenshots, report and check; the keys are explained in zh.py
    intents: dict[str, str]                 # intent id -> label
    circles: dict[str, str]                 # name used in this language's files and packs -> circle id
    laugh: Callable[[Random], str]          # one burst of laughter, for {haha} in the rule templates
    tidy: Callable[[str], bool]             # is it so well built that nobody typed it while watching?
    folder: str = ""                        # of its files in data/ and references/

    # ---- lengths
    words: bool = False
    short_max: int = 10                     # laughs, questions, feelings and check-ins are never longer
    knowledge_min: int = 8
    len_cap: int = 40                       # --style-from may not stretch a length past this
    meme_room: int = 2                      # what a line needs besides its meme
    limit: tuple[int, int] = (24, 46)       # QC accepts at least this much: any line, a piece of trivia
    len_buckets: tuple = ((1, 3), (4, 6), (7, 10), (11, 15), (16, 25), (26, 10**6))
    len_short: int = 3                      # what `check` calls short and long
    len_long: int = 16
    latin: dict[str, float] = field(default_factory=dict)  # widths in em where one average for all Latin letters is not enough
    name_max: int = 8                       # longer character names are not used in rule texts (always characters)
    nick_max: int = 16                      # longest nickname (characters)

    # ---- a line of a novel to echo
    quote_len: tuple[int, int] = (3, 16)    # characters
    quoted: str = r"[「“\"]([^」”\"]{2,40})[」”\"]"                  # regex: what somebody says
    clause: str = r"[^，。！？；…!?;,‘’“”「」]+[！？!?]*"               # keeps a clause's own ！/？, never cuts in the middle of one
    pack_quote: int = 30                    # of a real comment shown in a fill pack
    nested: str = r"[‘’「」]"                                          # marks that may not be left inside an echo

    # ---- duplicates: compared without spaces and punctuation, in characters
    ignored: str = r"[\s！!？?。，,~～…]+"
    dup_exact: int = 3                      # up to this long, the same line may come twice in a row
    dup_similar: int = 6                    # longer lines are also compared by likeness

    # ---- rule texts
    stretch: str = ""                       # regex: a line whose last character people repeat when typing fast
    stretch_max: int = 8                    # longer lines are never stretched (characters)
    exclaim: tuple[str, ...] = ("！", "！！", "!!!", "！！！")
    final: str = r"[？?！!]$"               # regex: a line that gets no exclamation mark
    typos: tuple[tuple[str, str], ...] = () # (regex, replacement), the first that matches
    trailing: str = r"[。，,.]+$"           # dropped at the end of a rule text and of what a writer sends
    fixes: tuple[tuple[str, str], ...] = ((r"[。]+$", ""),)                    # (regex, replacement), applied before QC
    slot: str = "XX"                        # the gap in a meme template
    slot_left: str = r"XX"                  # regex: a gap nobody filled

    # ---- QC: words that give a text away
    ai_tells: tuple[str, ...] = ()
    bookish: tuple[str, ...] = ()
    describe_start: tuple[str, ...] = ()

    # ---- fonts, by platform; tried before the usual list
    fonts: dict[str, list[str]] = field(default_factory=dict)
    fonts_regular: dict[str, list[str]] = field(default_factory=dict)
    fonts_last: dict[str, list[tuple[str, str]]] = field(default_factory=dict) # (bold, regular), tried after it
    font_face: str = " SC"                  # the face to use in a collection such as Noto Sans CJK
    ass_font: str = "Microsoft YaHei"

    # ---- reading the source
    sub_names: tuple[str, ...] = (".zh", ".chs", ".chi", ".sc", "简", ".cn")   # preferred subtitle files
    sub_tracks: tuple[str, ...] = ("chi", "zho", "chs", "zh", "cht")           # preferred embedded subtitles
    asr: str | None = "zh"                  # spoken language; None: the recogniser finds out
    encodings: tuple[str, ...] = ()         # of old files that are not UTF-8, tried before the Chinese ones
    chapter: str = r"(?!)"                  # regex: headings besides those of textsrc.CHAPTER
    heading_max: int = 40                   # characters
    title_max: int = 30                     # a first line up to this long is the title of the book
    para_max: int = 400                     # longer paragraphs of a novel are split
    sentence: str = r"(?<=[。！？!?…」”])"   # regex: where that may happen
    pack_chars: int = 5000                  # of a novel in one understanding pack

    # ------------------------------------------------------------- strings
    def t(self, key: str, **values) -> str:
        """A string of this language. Braces only count when there are values to fill in."""
        s = self.text[key]
        return s.format(**values) if values else s

    def pos(self, t: float, unit: str) -> str:
        return fmt_pos(t, unit, self.text["page"])

    def circle_id(self, name: str) -> str:
        wanted = str(name).strip().lower()
        return next((cid for own, cid in self.circles.items() if own.lower() == wanted), name)

    def circle_names(self, ids: list[str]) -> list[str]:
        names = {v: k for k, v in self.circles.items()}
        return [names.get(c, c) for c in ids]

    def read_text(self, path: str | Path) -> str:
        """A text file in an unknown encoding. Old encodings read each other's bytes without an error,
        so the result has to look like its language; if it does not, the file is taken for a Chinese one."""
        raw = Path(path).read_bytes()
        if self.encodings and raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            return raw.decode("utf-16", "replace")
        for enc in ("utf-8-sig", *self.encodings) if self.encodings else ():
            try:
                text = raw.decode(enc)
            except UnicodeDecodeError:
                continue
            usual = sum(c < "\x80" if self.words else "ぁ" <= c <= "ヺ" for c in text)
            if enc == "utf-8-sig" or usual > len(text) * (0.7 if self.words else 0.05):
                return text
        return read_text_auto(path)

    # ------------------------------------------------------------- lengths
    def size(self, text: str) -> int:
        return len(text.split()) if self.words else len(text)

    def char_width(self, ch: str) -> float:
        """Width in em for the layout."""
        return self.latin.get(ch) or char_width(ch)

    def width(self, text: str) -> float:
        return sum(self.char_width(c) for c in text)

    # ------------------------------------------------------------- scripts
    def fits(self, text: str) -> bool:
        """Would a viewer who writes this language type `text` as it is (a line from the work, a hot-list title)?"""
        if self.code == "zh":
            return True
        if _HANGUL.search(text):
            return False
        if self.code == "ja":
            return bool(_KANA.search(text)) or not _HAN.search(text)
        return not _HAN.search(text) and not _KANA.search(text)

    def fits_name(self, name: str) -> bool:
        """Like fits(), but a Japanese name may well be all kanji, as long as they are the ones written in Japan."""
        return self.fits(name) or (self.code == "ja" and name.encode("cp932", "ignore").decode("cp932") == name)


# The fonts of the screenshots and of a burned-in video have no emoji
EMOJI = "[\U0001F000-\U0001FAFF\U000E0000-\U000E007F\uFE0F\u200D\u2705\u2728\u274C\u2753\u2757\u2764\u2B50\u26A0\u26A1]+"

# Bold UI fonts, rounded up. Chinese comments have so little Latin in them that one average does;
# elsewhere a line of capitals or wwwww would run into its neighbour.
LATIN_WIDTH = {ch: w for w, chars in {0.35: " .,!:;'|ijlI", 0.43: "frt()[]-\"", 0.62: "bdghnopqu0123456789", 0.78: "ABCEFGJKLPRSTUVXYZ&~+=<>^",
                                 0.87: "wDHNOQ%", 1.05: "mMW@"}.items() for ch in chars}
_loaded: dict[str, Lang] = {}


def get_lang(code: str | Lang | None = None) -> Lang:
    """zh, en or ja; other spellings such as en-US and jp are understood. None: Chinese."""
    if isinstance(code, Lang):
        return code
    asked = str(code or "zh").strip().lower()
    short = re.split(r"[-_]", asked)[0]
    short = _ALIASES.get(short, short)
    if short not in CODES:
        raise DanmakuError(f"不支持的弹幕语言：{code}（可选 {' / '.join(CODES)}）")
    if short not in _loaded:
        _loaded[short] = import_module(f".{short}", __name__).LANG
    return _loaded[short]


def folder_lang(work: str | Path | None) -> Lang:
    """What the next plan of this work folder will be written in."""
    f = Path(work) / "manifest.json" if work else None
    return get_lang(read_json(f).get("lang") if f and f.exists() else None)


def plan_lang(work: str | Path, plan_data: dict | None = None) -> Lang:
    """What the comments of this work folder are written in."""
    if not plan_data:
        f = Path(work) / "plan.json"
        plan_data = read_json(f) if f.exists() else None
    return get_lang(plan_data.get("lang")) if plan_data else folder_lang(work)


def store_lang(data: dict, lang: Lang) -> dict:
    """Mark a manifest or a plan. Chinese stays unmarked, as it was before there was a choice."""
    data.pop("lang", None)
    if lang.code != "zh":
        data["lang"] = lang.code
    return data
