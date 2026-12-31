"""Realistic internet nicknames, UIDs and levels."""

from __future__ import annotations

import json
import random
import zlib
from functools import lru_cache

from .existing import GENERATED_HASH_PREFIX
from .lang import Lang, get_lang
from .util import data_path

_FALLBACK = {
    "adj": ["摸鱼的", "不想上班的", "爱吃香菜的", "社恐", "熬夜", "快乐", "迷路的", "睡不醒的", "暴躁", "佛系"],
    "noun": ["咸鱼", "小熊", "星星", "奶茶", "柠檬", "月亮", "云朵", "橘子", "汽水", "饼干"],
    "animal": ["猫猫", "柴犬", "企鹅", "水豚", "仓鼠", "兔叽"],
    "food": ["香菜", "螺蛳粉", "芋圆", "炸鸡", "榴莲", "火锅"],
    "verb_phrase": ["今天也要早睡", "想吃火锅", "在线等更新", "不想起床", "只想摸鱼"],
    "acgn_char": ["蕾姆", "派蒙", "五条悟", "炭治郎", "阿尼亚"],
    "en_word": ["moon", "sakura", "lucky", "momo", "nana", "kiki"],
    "name_char": ["柒", "玖", "橘", "鹿", "予", "栀", "汐", "糖"],
    "suffix": ["酱", "君", "呀", "吖", "w", "丶", "~"],
    "kaomoji": ["(｡･ω･｡)", "QAQ", "OvO"],
    "phrases": ["我不是鱼", "退堂鼓表演艺术家", "人间清醒", "一只没有感情的杀手"],
    "edgy": ["夜之魔王", "不死鸟", "暗影之刃"],
}

# (pattern, weight). Placeholders resolve from the pools above. Other languages keep their patterns in their nick_pools.json;
# there a capital first letter ({Noun}) capitalises the word taken from the pool.
PATTERNS = [
    ("{adj}{noun}", 12), ("{adj}{animal}", 8), ("一只{adj}{animal}", 3), ("{noun}{suffix}", 4), ("{animal}不吃{food}", 3),
    ("{noun}不吃{food}", 2), ("是{name_char}{name_char}呀", 3), ("{name_char}{name_char}", 2), ("阿{name_char}", 2),
    ("{name_char}{noun}", 3), ("{verb_phrase}", 3), ("{noun}{verb_phrase}", 2), ("{acgn_char}的{noun}", 2), ("{acgn_char}的狗", 1),
    ("{acgn_char}厨", 1), ("{en_word}{digits}", 4), ("{en_word}_{en_word}", 2), ("{En_word}", 2), ("bili_{bili_digits}", 6),
    ("{phrases}", 8), ("{edgy}", 2), ("{phrases}{kaomoji}", 1), ("{noun}{noun}", 2), ("{name_char}{suffix}", 2),
    ("{food}{suffix}", 1), ("{adj}{food}", 2), ("{noun}{digits}", 2), ("今天也是{adj}{noun}", 1),
]

LEVEL_WEIGHTS = [(0, 2), (1, 3), (2, 8), (3, 15), (4, 30), (5, 30), (6, 12)]


@lru_cache(maxsize=None)
def load_pools(lang: str | Lang = "zh") -> dict:
    lang = get_lang(lang)
    p = data_path(lang.folder + "nick_pools.json")
    if lang.folder:
        return json.loads(p.read_text(encoding="utf-8"))
    pools = dict(_FALLBACK, patterns=PATTERNS)
    if p.exists():
        try:
            loaded = json.loads(p.read_text(encoding="utf-8"))
            for k, v in loaded.items():
                if isinstance(v, list) and v:
                    pools[k] = [str(x) for x in v if str(x).strip()]
        except (json.JSONDecodeError, OSError):
            pass
    return pools


def _weighted(rng: random.Random, items):
    total = sum(w for _, w in items)
    r = rng.random() * total
    for item, w in items:
        r -= w
        if r <= 0:
            return item
    return items[-1][0]


def make_nickname(rng: random.Random, lang: str | Lang = "zh") -> str:
    lang = get_lang(lang)
    pools = load_pools(lang)
    pattern = _weighted(rng, pools["patterns"])
    out = []
    i = 0
    while i < len(pattern):
        if pattern[i] == "{":
            j = pattern.index("}", i)
            key = pattern[i + 1 : j]
            if key == "digits":
                out.append(str(rng.choice([rng.randint(1, 99), rng.randint(100, 9999), rng.randint(1990, 2012)])))
            elif key == "bili_digits":
                out.append(str(rng.randint(10**7, 10**11)))
            elif key == "code":  # what a site hands out: user-7kq2xd
                out.append("".join(rng.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6)))
            elif key[:1].isupper():
                w = rng.choice(pools[key.lower()])
                out.append(w[:1].upper() + w[1:])
            else:
                out.append(rng.choice(pools.get(key) or _FALLBACK.get(key, ["x"])))
            i = j + 1
        else:
            out.append(pattern[i])
            i += 1
    name = "".join(out)
    return name[:lang.nick_max]


def make_audience_member(rng: random.Random, taken: set[str], lang: str | Lang = "zh") -> dict:
    name = make_nickname(rng, lang)
    tries = 0
    while name in taken and tries < 20:
        name = make_nickname(rng, lang)
        tries += 1
    if name in taken:
        name = f"{name}{rng.randint(10, 99)}"
    taken.add(name)
    uid = rng.randint(1_000_000, 3_999_999_999)
    level = _weighted(rng, LEVEL_WEIGHTS)
    return {
        "name": name,
        "uid": uid,
        # Bilibili-style user hash, but with a fixed non-hex prefix: generated comments stay recognisable
        "mid_hash": GENERATED_HASH_PREFIX + f"{zlib.crc32(str(uid).encode()) & 0xFFFFFFFF:08x}"[-6:],
        "level": level,
        "vip": rng.random() < (0.12 + 0.05 * level),
    }
