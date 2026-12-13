import random

from danmakugen import memes, nicknames, personas, qc, rules


SLOT = {"intent": "comment", "len": 8, "persona": "roaster"}


def test_qc_blocks_describing_and_bookish():
    assert qc.check("画面中出现了一只兔子", SLOT)
    assert qc.check("然而这一幕令人感动不已", SLOT)
    assert qc.check("他怎么敢的", SLOT) is None


def test_qc_length_limit():
    assert qc.check("这" * 60, SLOT)


def test_autofix():
    assert qc.autofix("- 好家伙。") == "好家伙"
    assert qc.autofix("真的吗？？？？？？？？？？") == "真的吗？？？？？？"
    assert qc.autofix("冲啊！！！！！！") == "冲啊！！！"
    assert qc.check("张力拉满", SLOT) is None and qc.check("不得不说这BGM绝了", SLOT) is None


def test_rule_texts_for_every_rule_intent():
    rng = random.Random(0)
    for intent in rules.RULE_CAPABLE:
        slot = {"intent": intent, "persona": "laugher", "mood": "funny", "position": None, "quote": "我还会回来的",
                "beat": {"type": "funny", "note": "", "k": 2, "t": 1}, "len": 4}
        txt = rules.rule_text(rng, slot, {"chars": ["小满"], "quote": "我还会回来的", "year": 2026}, "video")
        assert txt, intent


def test_quote_is_copied_verbatim():
    rng = random.Random(1)
    for _ in range(50):
        out = rules.apply_style(rng, "我还会回来的", "echo", "quote")
        assert out.startswith("我还会回来的") and "的的" not in out


def test_nicknames_unique_and_short():
    rng = random.Random(5)
    taken = set()
    names = [nicknames.make_audience_member(rng, taken)["name"] for _ in range(300)]
    assert len(set(names)) == len(names)
    assert all(1 <= len(n) <= 16 for n in names)


def test_persona_lengths_and_intents():
    rng = random.Random(2)
    for pid in personas.load_personas()["by_id"]:
        for intent in personas.INTENTS:
            n = personas.sample_len(rng, pid, intent)
            assert 1 <= n <= 40


def test_meme_library_and_fresh_ttl(tmp_path):
    lib = memes.load_library(None)
    assert len(lib) > 100
    res = memes.add_fresh([{"text": "测试新梗", "meaning": "测试", "heat": 5, "ttl_days": 30},
                           {"text": "过期梗", "collected_at": "2000-01-01", "ttl_days": 1}], tmp_path)
    assert res["added"] == 2
    fresh = {m["text"] for m in memes.load_fresh(tmp_path)}
    assert "测试新梗" in fresh and "过期梗" not in fresh
    rng = random.Random(0)
    lib = memes.load_library(tmp_path)
    picked = memes.pick(rng, lib, mood="funny", intent="meme", circles=["通用"])
    assert picked and picked["text"]


def test_quote_fragment_never_cuts_mid_clause():
    rng = random.Random(4)
    para = "林小满的玉牌叮的一声：“紫霄真人给了您五星好评，并打赏‘雷劫灵火’一缕。”"
    for _ in range(30):
        q = rules.quote_fragment(rng, para)
        assert q and "‘" not in q and "’" not in q
        assert q in para


def test_quote_template_drops_trailing_period():
    rng = random.Random(0)
    out = rules.fill_placeholders(rng, "{quote}！！！", {"quote": "雷，把麻辣香锅又炒了一遍。"})
    assert out == "雷，把麻辣香锅又炒了一遍！！！"


def test_wrap_keeps_closing_punctuation_off_line_start():
    from PIL import Image, ImageDraw
    from danmakugen.exporters.shots import _NO_LINE_START, _wrap
    from danmakugen.imaging import load_font
    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    font = load_font(40, regular=True)
    text = "空气里先是一股焦味，然后是一股浓烈的、霸道的、带着花椒和辣椒的香味。" * 3
    lines = _wrap(d, text, font, 960)
    assert "".join(lines) == text
    assert all(ln[0] not in _NO_LINE_START for ln in lines[1:])
