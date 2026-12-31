"""Prompts for library mode. The same markdown packs the assistant reads in
agent mode are sent to the model as the user message; the reference guides
become the system prompt."""

from __future__ import annotations

import datetime as _dt
import json
from functools import lru_cache

from .lang import Lang, get_lang
from .util import reference_path


@lru_cache(maxsize=None)
def _ref(name: str) -> str:
    p = reference_path(name)
    return p.read_text(encoding="utf-8") if p.exists() else ""


def _system(key: str, guide: str, lang: str | Lang) -> str:
    lang = get_lang(lang)
    return lang.t(key) + "\n\n" + _ref(lang.folder + guide)


def understand_system(lang: str | Lang = "zh") -> str:
    return _system("p_understand", "understanding.md", lang)


def understand_user(pack_md: str, *, images_attached: int, vision: bool, kind: str, lang: str | Lang = "zh") -> str:
    lang = get_lang(lang)
    body = pack_md.split(lang.t("u_meta_heading"), 1)[0].rstrip()
    notes = []
    if images_attached:
        notes.append(lang.t("p_images", n=images_attached))
    elif kind in ("video", "comic") and not vision:
        notes.append(lang.t("p_blind"))
    notes.append(lang.t("p_segments"))
    return body + "\n\n" + "\n".join(notes)


def meta_system(lang: str | Lang = "zh") -> str:
    return _system("p_meta", "understanding.md", lang)


def meta_user(manifest: dict, segments: list[dict], sample_text: str = "", lang: str | Lang = "zh") -> str:
    lang = get_lang(lang)
    unit = manifest["unit"]
    lines = [lang.t("p_meta_title", x=manifest.get("title")), lang.t("p_meta_kind", x=lang.t("h_kind_" + manifest["kind"])), "", lang.t("p_meta_segments")]
    for s in segments:
        lines.append(f"- [{lang.pos(s['start'], unit)}–{lang.pos(s['end'], unit)}] {s['summary']}" + lang.t("p_meta_mood", x=s["mood"])
                     + (lang.t("f_people", x=lang.t("list").join(s["characters"])) if s.get("characters") else ""))
    if sample_text:
        lines += ["", lang.t("p_meta_sample"), sample_text[:3000]]
    lines += ["", lang.t("p_meta_out")]
    return "\n".join(lines)


def fill_system(lang: str | Lang = "zh") -> str:
    return _system("p_fill", "danmaku_style.md", lang)


def fill_user(pack_md: str, lang: str | Lang = "zh") -> str:
    return pack_md + "\n" + get_lang(lang).t("p_fill_end") + "\n"


def memes_system(lang: str | Lang = "zh") -> str:
    return _system("p_memes", "meme_collect.md", lang)


def memes_user(circles: list[str], hot_titles: list[str] | None = None, today: _dt.date | None = None, n: int = 30, lang: str | Lang = "zh") -> str:
    lang = get_lang(lang)
    today = today or _dt.date.today()
    lines = [lang.t("p_memes_today", x=today.isoformat())]
    if hot_titles:
        lines += [lang.t("p_memes_hot"), "", *[f"- {t}" for t in hot_titles[:120]]]
    else:
        lines.append(lang.t("p_memes_known"))
    lines += ["", lang.t("p_memes_circles", circles=lang.t("list").join(lang.circle_names(circles)), n=n), lang.t("p_memes_out")]
    return "\n".join(lines)


def to_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
