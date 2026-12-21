"""Quality control for written danmaku: catches the "LLM voice".

Each check returns a reason string (reject) or None. Auto-fixes (trailing
period, piled-up exclamation marks) are applied before checking."""

from __future__ import annotations

import re

from .util import bigrams, jaccard

# Only words that real viewers almost never type mid-video. Slang that merely
# sounds formal (张力拉满, 这一幕我哭死, 不得不说) is fine and stays allowed.
BOOKISH = [
    "仿佛", "不禁", "令人", "展现", "彰显", "动容", "让人感受到", "诠释", "淋漓尽致", "娓娓道来",
    "引人深思", "发人深省", "值得一提", "总的来说", "总而言之", "作为观众", "笔者",
    "映入眼帘", "跃然", "栩栩如生", "扣人心弦", "引人入胜", "耐人寻味", "情感共鸣", "叙事", "镜头语言",
]
DESCRIBE_START = ["画面中", "镜头中", "视频中", "本集", "这一集中", "只见", "随着", "在这里我们看到", "我们可以看到"]
AI_TELLS = ["作为AI", "作为一个AI", "以下是", "希望对你", "弹幕：", "弹幕内容", "（弹幕）"]
_EXCL = re.compile(r"([！!]){4,}")
_Q = re.compile(r"([？?]){8,}")


def autofix(text: str) -> str:
    t = text.strip()
    t = re.sub(r"^[-•*]\s+", "", t)
    t = re.sub(r"[。]+$", "", t)
    t = _EXCL.sub(lambda m: m.group(1) * 3, t)
    t = _Q.sub(lambda m: m.group(1) * 6, t)
    return t.strip()


def check(text: str, slot: dict, seg_summary: str = "") -> str | None:
    t = text
    if not t.strip():
        return "空内容"
    intent = slot.get("intent", "comment")
    hint = int(slot.get("len") or 10)
    limit = max(24, int(hint * 2.5))
    if intent in ("knowledge",):
        limit = max(limit, 46)
    if len(t) > limit:
        return f"太长（{len(t)} 字，约定约 {hint} 字）"
    if "XX" in t:  # a meme slot template (一种很新的XX) copied as is
        return "梗里的 XX 没换成具体的东西"
    for w in AI_TELLS:
        if w in t:
            return f"像 AI 回复（{w}）"
    for w in BOOKISH:
        if w in t:
            return f"书面腔（{w}）"
    for w in DESCRIBE_START:
        if t.startswith(w):
            return f"在描述画面（{w}…）"
    if t.count("，") >= 3 and len(t) > 24:
        return "句子太完整，像在写评论"
    if seg_summary and len(t) >= 10 and intent not in ("quote", "knowledge"):
        if jaccard(bigrams(t), bigrams(seg_summary)) >= 0.38:
            return "像在复述剧情笔记"
    return None


def dedupe_key(text: str) -> str:
    return re.sub(r"[\s！!？?。，,~～…]+", "", text).lower()
