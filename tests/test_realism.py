"""Checks for the things that made the first full demo look fake."""

import random
import re

from danmakugen import memes, personas, planner, rules, scenes
from danmakugen.assembler import _uses_meme
from danmakugen.exporters import parse_formats
from danmakugen.exporters.shots import best_gif_start, pick_moments
from danmakugen.layout import layout
from danmakugen.util import is_dark


def test_only_stretchable_characters_repeat():
    rng = random.Random(1)
    for text in ["是", "对", "吸", "实在", "体"]:
        for _ in range(200):
            out = rules.apply_style(rng, text, "clown", "comment")
            assert not re.search(r"([是对吸在体])\1", out), out
    stretched = {rules.apply_style(rng, "啊", "clown", "emotion") for _ in range(300)}
    assert any(len(s) > 1 and set(s) == {"啊"} for s in stretched)


def test_hype_reactions_carry_no_warnings():
    tpl = rules.templates()["hype"]
    texts = {t for bucket in tpl.values() for t, _ in bucket}
    assert not texts & {"前方高能", "高能预警", "注意注意", "前方高能预警"}
    assert "前方高能" in {t for t, _ in rules.templates()["prophecy"]["_"]}


def test_clip_quote_never_cuts_a_word():
    assert planner.clip_quote("我还会回来的") == "我还会回来的"
    en = "THE PEACH OPEN MOVIE PROJECT PRESENTS A BIG BUCK BUNNY FILM"
    out = planner.clip_quote(en)
    assert out and len(out) > 20 and en.startswith(out) and en[len(out)] == " "
    long_cn = "你以为这样就能赢我吗，我告诉你，今天谁也别想从这里走出去一步"
    assert planner.clip_quote(long_cn) == "你以为这样就能赢我吗，我告诉你，"
    assert planner.clip_quote("这" * 40) is None


def _seg(mood, beats, start=0, end=60):
    return {"id": "g001", "start": start, "end": end, "mood": mood, "beats": beats, "characters": [], "quotes": []}


def test_moment_moods_wait_for_their_beat():
    beat = {"t": 40, "type": "touching", "note": "", "intensity": 3}
    seg = _seg("touching", [beat])
    assert planner._mood_now(seg, None, 10, "s") == "build"
    assert planner._mood_now(seg, None, 50, "s") == "touching"
    assert planner._mood_now(seg, beat, 41, "s") == "touching"
    assert planner._mood_now(_seg("tense", [beat]), None, 10, "s") == "tense"


def test_no_laughing_right_after_a_sad_beat():
    sad = {"t": 20, "type": "sad", "note": "", "intensity": 2}
    segs = [_seg("funny", [sad])]
    assert planner._after_negative(segs, 30, "s")
    assert not planner._after_negative(segs, 50, "s")
    mix = planner.BASE_MIX["video"]
    calm = planner._intent_weights(mix, segs[0], None, None, None, False, False, mood="funny", after_negative=False)
    after = planner._intent_weights(mix, segs[0], None, None, None, False, False, mood="funny", after_negative=True)
    assert after["laugh"] < calm["laugh"] * 0.1


def test_crowd_caps_the_loudest_viewer():
    rng = random.Random(3)
    audience = [{"idx": i, "persona": "laugher", "activity": 1.0 / (i + 1) ** 0.7} for i in range(60)]
    crowd = planner._Crowd(audience, "s", n_expected=400)
    counts = {}
    for k in range(400):
        u = crowd.pick(rng, "laugh", k * 0.75)
        counts[u["idx"]] = counts.get(u["idx"], 0) + 1
    assert max(counts.values()) <= crowd.cap == 16


def test_persona_weights_follow_the_work():
    base = personas.persona_weights("video", ["通用"])
    orig = personas.persona_weights("video", ["通用"], meta={"source_material": "", "romance": False})
    assert orig["source_fan"] < base["source_fan"] * 0.2
    assert orig["shipper"] < base["shipper"] * 0.4
    unknown = personas.persona_weights("video", ["通用"], meta={})
    assert unknown == base


def test_meta_flags_normalize():
    man = {"title": "t"}
    m = scenes.normalize_meta({"source_material": "原创", "romance": "否"}, man)
    assert m["source_material"] == "" and m["romance"] is False
    m = scenes.normalize_meta({"source_material": "原著小说《三体》", "romance": True}, man)
    assert m["source_material"] == "原著小说《三体》" and m["romance"] is True
    m = scenes.normalize_meta({}, man)
    assert "source_material" not in m and "romance" not in m


def test_position_bound_memes():
    lib = [memes.normalize({"text": "完结撒花", "intents": ["meta"], "when": "ending"}),
           memes.normalize({"text": "前排", "intents": ["meta"], "when": "opening"}),
           memes.normalize({"text": "打卡", "intents": ["meta"]})]
    rng = random.Random(0)
    for _ in range(50):
        assert memes.pick(rng, lib, mood=None, intent="meme", circles=["通用"], position=None) is None
        m = memes.pick(rng, lib, mood=None, intent="meme", circles=["通用"], position="ending")
        assert m["text"] in ("完结撒花", "打卡")


def test_meme_counted_only_when_used():
    assert _uses_meme("孩子们 我回来了", "孩子们 我回来了")
    assert _uses_meme("压力给到兔子了", "压力给到XX")
    assert not _uses_meme("这鸟也太惨了", "原神，启动！")


def test_fixed_and_scrolling_comments_do_not_cross():
    recs = []
    for i in range(80):
        recs.append({"t": i * 0.25, "text": "滚动弹幕" * (1 + i % 2), "mode": 1, "size": 25, "color": 0xFFFFFF})
        if i % 10 == 0:
            recs.append({"t": i * 0.25 + 0.1, "text": "顶部弹幕", "mode": 5, "size": 25, "color": 0xFE0302})
    W, H, px = 1280, 720, 36
    placed = layout(recs, W, H, px)
    fixed = [p for p in placed if p.mode == 5]
    scroll = [p for p in placed if p.mode == 1]
    hits = 0
    for f in fixed:
        for s in scroll:
            if abs(s.y - f.y) >= px:
                continue
            for k in range(41):
                t = f.start + k * 0.1
                if s.active(t) and f.active(t):
                    sx = s.x_at(t, W)
                    fx = f.x_at(t, W)
                    if sx < fx + f.width and sx + s.width > fx:
                        hits += 1
                        break
    assert hits == 0


def test_rule_replies_fit_what_they_answer():
    assert rules.bucket_for({"intent": "reply", "reply_intent": "prophecy"}, "video") == "spoiler"
    assert rules.bucket_for({"intent": "reply", "reply_intent": "roast"}, "video") == "funny"
    generic = {t for t, _ in rules.templates()["reply"]["_"]}
    assert "前面的别剧透" not in generic and "笑死楼上" not in generic


def test_no_cute_kaomoji_on_angry_lines():
    rng = random.Random(5)
    slot = {"intent": "emotion", "persona": "clown", "mood": "angry", "beat": {"type": "angry"}}
    kaomoji = rules.templates()["kaomoji"]
    for _ in range(300):
        out = rules.rule_text(rng, slot, {"chars": ["兔子"]}, "video")
        assert not any(k in out for k in kaomoji), out


def test_replies_skip_bare_rule_replies_and_prefer_recent():
    slots = [
        {"id": "d1", "t": 1.0, "intent": "comment", "source": "rule"},
        {"id": "d2", "t": 9.0, "intent": "reply", "source": "rule"},
        {"id": "d3", "t": 10.0, "intent": "reply", "source": "rule"},
    ]
    planner._assign_replies(random.Random(0), slots, "s")
    assert slots[2]["reply_to"] == "d1"


def test_dark_colors_get_light_outline():
    assert is_dark(0x4266BE) and is_dark(0x000000)
    assert not is_dark(0xFFFFFF) and not is_dark(0xFFD302)


def test_format_arithmetic():
    assert parse_formats("+gif", "video")[-1] == "gif"
    assert "ass" not in parse_formats("+gif,-ass", "video")
    assert parse_formats("xml,html", "video") == ["xml", "html"]
    assert "gif" not in parse_formats("+gif", "text")


def test_shots_land_just_after_beats():
    recs = [{"t": t * 0.5, "text": "哈哈哈", "mode": 1} for t in range(240)]  # flat density over 2 minutes
    placed = layout(recs, 1280, 720, 36)
    beats = [{"t": 30.0, "type": "funny", "intensity": 3}, {"t": 80.0, "type": "sad", "intensity": 2}]
    times = pick_moments(recs, placed, 120.0, 2, beats=beats)
    assert all(any(0.8 <= t - b["t"] <= 3.0 for b in beats) for t in times)
    start = best_gif_start(recs, 120.0, 6.0, beats=beats)
    assert start + 0.5 <= 30.0 <= start + 3.6 or start + 0.5 <= 80.0 <= start + 3.6
