"""Prompts for library mode. The same markdown packs the assistant reads in
agent mode are sent to the model as the user message; the reference guides
become the system prompt."""

from __future__ import annotations

import datetime as _dt
import json
from functools import lru_cache

from .util import fmt_pos, reference_path


@lru_cache(maxsize=None)
def _ref(name: str) -> str:
    p = reference_path(name)
    return p.read_text(encoding="utf-8") if p.exists() else ""


def understand_system() -> str:
    return (
        "你在给一个弹幕生成器做「作品理解」：读联系表/正文/漫画页，输出结构化的剧情片段和爆点。"
        "只输出要求的 JSON，不要任何解释。\n\n" + _ref("understanding.md")
    )


def understand_user(pack_md: str, *, images_attached: int, vision: bool, kind: str) -> str:
    body = pack_md.split("## 全部理解包读完后", 1)[0].rstrip()
    notes = []
    if images_attached:
        notes.append(f"（{images_attached} 张图片已按文中「图片：」出现的顺序附在消息里，文件路径仅作编号用）")
    elif kind in ("video", "comic") and not vision:
        notes.append("（你看不到图片，只能根据字幕/文字推断；拿不准的地方写「疑似」）")
    notes.append("只输出 JSON 对象 {\"segments\": [...]}，不要 markdown 代码块以外的任何文字。")
    return body + "\n\n" + "\n".join(notes)


def meta_system() -> str:
    return "你在给一个弹幕生成器整理作品信息。只输出 JSON 对象，不要任何解释。\n\n" + _ref("understanding.md")


def meta_user(manifest: dict, segments: list[dict], sample_text: str = "") -> str:
    unit = manifest["unit"]
    lines = [f"作品文件标题：{manifest.get('title')}", f"类型：{ {'video': '视频', 'text': '小说', 'comic': '漫画'}[manifest['kind']] }", "", "## 已经整理好的片段"]
    for s in segments:
        lines.append(f"- [{fmt_pos(s['start'], unit)}–{fmt_pos(s['end'], unit)}] {s['summary']}（{s['mood']}）"
                     + (f" 人物：{'、'.join(s['characters'])}" if s.get("characters") else ""))
    if sample_text:
        lines += ["", "## 原文/字幕节选", sample_text[:3000]]
    lines += ["", """## 输出 scenes/meta.json

```json
{"title": "作品名", "genre": "题材", "synopsis": "三五句话的剧情概要",
 "characters": [{"name": "角色名", "nicks": ["观众会叫的外号"], "desc": "一句话人设"}],
 "circles": ["通用"], "audience": "主要观众是谁，他们的笑点和梗", "tone": "整体基调",
 "source_material": "", "romance": false}
```

`circles` 从这些里选 1~3 个：通用 / 二次元 / 游戏 / 影视 / 鬼畜 / 体育 / 科技 / 生活 / 音乐 / 小说 / 美食。
`source_material`：改编自哪部原著就写它的名字，原创作品写空字符串。`romance`：有感情线/CP 向内容写 true，没有写 false。只输出 JSON。"""]
    return "\n".join(lines)


def fill_system() -> str:
    return (
        "你在扮演一群真实的中文网友，在看片/看书时发弹幕。每条弹幕属于一个具体的网友，按他的人设和意图来写。"
        "放开写，像真人一样有情绪、有态度、会吐槽会玩梗。只输出 JSONL，不要任何解释。\n\n" + _ref("danmaku_style.md")
    )


def fill_user(pack_md: str) -> str:
    return pack_md + "\n只输出 JSONL（每行一个 {\"id\": ..., \"text\": ...}），不要其他文字。\n"


def memes_system() -> str:
    return (
        "你在为一个弹幕生成器整理中文互联网的流行梗。只输出 JSONL，每行一个梗，不要解释。\n\n" + _ref("meme_collect.md")
    )


def memes_user(circles: list[str], hot_titles: list[str] | None = None, today: _dt.date | None = None, n: int = 30) -> str:
    today = today or _dt.date.today()
    lines = [f"今天是 {today.isoformat()}。"]
    if hot_titles:
        lines += [
            "下面是刚抓到的各平台热榜标题。从里面提炼出正在流行、能在弹幕里用的梗（梗本身，不是新闻标题），"
            "再补充你确定仍在流行的近期梗：",
            "",
            *[f"- {t}" for t in hot_titles[:120]],
        ]
    else:
        lines.append("按你所知道的最新情况，列出近期中文互联网（B站/微博/抖音/小红书）流行、能直接用在弹幕里的梗。")
    lines += [
        "",
        f"重点圈层：{'、'.join(circles)}；其余类别也各给几条。共约 {n} 条。",
        "每行一个 JSON：{\"text\", \"variants\", \"meaning\", \"use\", \"intents\", \"moods\", \"circles\", \"category\", \"heat\", \"ttl_days\", \"source\", \"example\"}",
        "字段含义和取值范围见系统提示。meaning 用你自己的话写。不确定是否还在流行的，heat 给低一点、ttl_days 给短一点。",
    ]
    return "\n".join(lines)


def to_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
