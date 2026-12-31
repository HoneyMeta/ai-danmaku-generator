"""English and Japanese danmaku: the language files, whole runs, and what must not leak from one language into another."""

import json
import random
import re
from pathlib import Path

import pytest
from PIL import Image, ImageFont

import conftest
from danmakugen import LLMConfig, cli, generate, imaging, memes, nicknames, personas, planner, prompts, qc, rules, stats, textsrc
from danmakugen.assembler import assemble
from danmakugen.exporters import export
from danmakugen.ingest import MOODS, prepare
from danmakugen.lang import CODES, folder_lang, get_lang, plan_lang
from danmakugen.scenes import merge
from danmakugen.subtitles import find_sidecar
from danmakugen.util import DanmakuError, data_path, read_json, read_jsonl, reference_path
from test_llm import Server

HAN = re.compile(r"[㐀-鿿]")
KANA = re.compile(r"[ぁ-ゖァ-ヺ]")
CJK = re.compile(r"[　-ヿ㐀-鿿＀-￯]")
SIMPLIFIED = re.compile("[们这说吗呢么给对从时过发见问让谁边弹观剧别个为应该钱兰严东业丝两临丽举义乐买测试员]")  # never written in Japanese
OTHERS = ("en", "ja")

NOVELS = {
    "en": """The Night Courier of Low Marrow

Chapter 1: The Parcel That Ticked

Nobody in Low Marrow sent parcels after midnight. That was the first rule, and it was older than the clock tower, older than the bridge, and quite possibly older than midnight.

Wren Halloway broke it eleven times a week.

"It's ticking," she said.

"It is not ticking," said the man behind the counter. He had the kind of face that had never once been believed. "It's purring."

She put her ear to the box. It was definitely ticking. It was also, she realised with a sinking feeling, counting down.

"How much?" she asked.

"Triple."

"I'll take it."

Chapter 2: The Wrong Door

The address on the parcel was 14 Lantern Row. There were only thirteen houses on Lantern Row.

Then the fourteenth door opened in a wall that did not have one.

"You're late," said her mother, who had been dead for six years.

"Don't open it," said Wren.

"Darling," said her mother, and smiled with slightly too many teeth, "it was never for me."
""",
    "ja": """夜の配達人は時計を届けない

第一話　鳴る小包

真夜中を過ぎたら荷物を出してはいけない。それがこの町でいちばん古い決まりだった。

リンはその決まりを、週に十一回破っている。

「これ、鳴ってますよね」

「鳴ってない」カウンターの男は、一度も信じてもらったことのない顔で言った。「のどを鳴らしてるんだ」

リンは箱に耳を当てた。まちがいなく時計の音だった。しかも、数が減っている。

「いくらですか」

「三倍」

「やります」

第二話　十四番目の扉

宛先は灯籠通り十四番地。灯籠通りには家が十三軒しかない。

すると、何もない壁に十四番目の扉が開いた。

「遅かったわね」六年前に死んだ母が言った。

「開けないで」とリンは言った。

「ばかね」母は、少し多すぎる歯を見せて笑った。「最初から、あなた宛てよ」
""",
}
SEGMENTS = {
    "en": [("Wren takes a ticking parcel for triple pay", "funny", "Wren", "It's purring.", "she takes the job anyway", "funny"),
           ("Her dead mother opens a door that is not there", "scary", "Wren", "it was never for me", "too many teeth", "twist")],
    "ja": [("リンは三倍の料金につられて、鳴る小包を引き受ける", "funny", "リン", "のどを鳴らしてるんだ", "数が減っているのに引き受ける", "funny"),
           ("ないはずの扉が開き、死んだ母が笑う", "scary", "リン", "最初から、あなた宛てよ", "歯が多すぎる", "twist")],
}
META = {
    "en": {"title": "The Night Courier of Low Marrow", "genre": "urban fantasy", "synopsis": "A courier delivers what nobody should send.", "circles": ["novels"],
           "characters": [{"name": "Wren Halloway", "nicks": ["Wren"], "desc": "courier"}], "tone": "eerie", "source_material": "", "romance": False},
    "ja": {"title": "夜の配達人は時計を届けない", "genre": "ダークファンタジー", "synopsis": "出してはいけない荷物を届ける。", "circles": ["小説"],
           "characters": [{"name": "リン", "nicks": ["リンちゃん"], "desc": "配達人"}], "tone": "とぼけた怖さ", "source_material": "", "romance": False},
}
LINES = {
    "en": ["LMAO", "she really said triple", "nooo dont open it", "called it", "that box is NOT purring", "wait what", "i would simply go home", "first time reader here",
           "bro never been believed once", "the mom???", "ok this is good", "thanks for the chapter", "run girl"],
    "ja": ["草", "三倍で受けるなｗ", "やめとけって", "知ってた", "それ絶対猫じゃない", "えっ", "帰って寝ろ", "初見です", "顔で損してる", "母ちゃん…", "ここ好き", "更新ありがたい", "逃げてー"],
}


def novel_in(lang: str, folder: Path) -> Path:
    src = folder / f"{lang}.txt"
    src.write_text(NOVELS[lang], encoding="utf-8")
    return src


def write_notes(work: Path, lang: str) -> None:
    man = read_json(work / "manifest.json")
    a, b = map(int, man["span"])
    mid = man["chapters"][1]["start"]
    segs = [{"start": x, "end": y, "summary": s, "mood": m, "characters": [c], "quotes": [q], "beats": [{"t": (x + y) // 2, "type": bt, "note": note, "intensity": 3}]}
            for (s, m, c, q, note, bt), (x, y) in zip(SEGMENTS[lang], ((a, mid - 1), (mid, b)))]
    (work / "scenes").mkdir(exist_ok=True)
    (work / man["packs"][0]["part"]).write_text(json.dumps({"segments": segs}, ensure_ascii=False), encoding="utf-8")
    (work / "scenes" / "meta.json").write_text(json.dumps(META[lang], ensure_ascii=False), encoding="utf-8")


def fill(work: Path, lang: str, pattern: str = "pack-*.md") -> list[str]:
    done = []
    for md in sorted((work / "fill").glob(pattern)):
        ids = re.findall(r"^→ (d\d{5})", md.read_text(encoding="utf-8"), flags=re.M)
        texts = LINES[lang]
        md.with_suffix(".jsonl").write_text("\n".join(json.dumps({"id": i, "text": texts[n % len(texts)] + ("" if n < len(texts) else f" {n}")}, ensure_ascii=False)
                                                      for n, i in enumerate(ids)), encoding="utf-8")
        done += ids
    return done


def ready_novel(lang: str, tmp_path: Path) -> Path:
    work = tmp_path / f"work-{lang}"
    prepare(novel_in(lang, tmp_path), work, lang=lang)
    write_notes(work, lang)
    assert merge(work)["warnings"] == []
    return work


def ready_video(lang: str | None, video: Path, tmp_path: Path) -> Path:
    work = tmp_path / f"video-{lang}"
    prepare(video, work, lang=lang)
    conftest.fake_parts(work)  # Chinese story notes and Chinese subtitles: the comments are in `lang` all the same
    merge(work)
    return work


def comments(work: Path) -> list[dict]:
    return read_jsonl(work / "danmaku.jsonl")


def right_language(texts: list[str], lang: str) -> None:
    assert texts
    if lang == "en":
        assert not [t for t in texts if CJK.search(t)]
    else:
        assert not [t for t in texts if SIMPLIFIED.search(t)]
        assert sum(bool(KANA.search(t)) for t in texts) > len(texts) * 0.4


# ------------------------------------------------------------ language files

def test_codes():
    assert [get_lang(x).code for x in (None, "", "zh", "zh-CN", "EN", "en_US", "english", "jp", "ja-JP", "日本語", "英文")] == ["zh"] * 4 + ["en"] * 3 + ["ja"] * 3 + ["en"]
    with pytest.raises(DanmakuError, match="zh / en / ja"):
        get_lang("fr")


def _fields(value) -> list:
    if isinstance(value, str):
        return sorted(set(re.findall(r"(?<!\{)\{([a-z_]+)(?::[^{}]*)?\}", value)))
    return [_fields(v) for v in value] if isinstance(value, (tuple, list)) else [type(value).__name__]


@pytest.mark.parametrize("code", OTHERS)
def test_every_string_exists_with_the_same_fields(code):
    zh, own = get_lang("zh"), get_lang(code)
    assert list(own.text) and set(own.text) == set(zh.text)
    assert set(own.intents) == set(zh.intents)
    assert sorted(own.circles.values()) == sorted(zh.circles.values())
    for key, value in zh.text.items():
        if key.startswith("s_") and isinstance(value, tuple):
            assert len(own.text[key]) == len(value), key
        else:
            assert _fields(own.text[key]) == _fields(value), key
    for key, value in own.text.items():  # the report puts these into JavaScript strings
        assert not key.startswith("h_") or not re.search(r"['\\\n<]", value), key
    strings = json.dumps([own.text, own.intents], ensure_ascii=False)
    assert not (CJK if code == "en" else SIMPLIFIED).search(strings)


@pytest.mark.parametrize("code", OTHERS)
def test_data_files(code):
    folder = data_path(code)
    everything = "".join(p.read_text(encoding="utf-8") for p in sorted(folder.iterdir()))
    if code == "ja":
        assert not SIMPLIFIED.findall(everything)
    assert {p.name for p in folder.iterdir()} == {"memes_evergreen.jsonl", "nick_pools.json", "personas.json", "templates.json"}
    zh, own = ({p["id"]: p for p in personas.load_personas(c)["personas"]} for c in ("zh", code))
    assert list(own) == list(zh)
    for pid, p in own.items():
        assert p["voice"] != zh[pid]["voice"] and set(p["intents"]) == set(zh[pid]["intents"])
        right_language([p["voice"], p["name"]] if code == "en" else [p["voice"]], code)

    tpl = rules.templates(code)
    assert {k for k in rules.templates() if k in planner.BASE_MIX["video"]} <= set(tpl)
    lib = memes.load_library(lang=code)
    assert len(lib) >= 120 and len({m["text"].lower() for m in lib}) == len(lib)
    circles = set(get_lang("zh").circles.values())
    for m in lib:
        assert m["lang"] == code and m["meaning"] and m["freshness"] != "fresh" and m["risk"] in ("none", "mild")
        assert set(m["moods"]) <= set(MOODS) and set(m["circles"]) <= circles and set(m["intents"]) <= set(planner.BASE_MIX["video"]), m["text"]
    right_language([m["meaning"] for m in lib], code)


@pytest.mark.parametrize("code", OTHERS)
def test_nicknames(code):
    rng, taken = random.Random(4), set()
    names = [nicknames.make_audience_member(rng, taken, code)["name"] for _ in range(400)]
    assert len(set(names)) == 400 and max(map(len, names)) <= get_lang(code).nick_max
    if code == "en":
        assert not [n for n in names if CJK.search(n)]
    else:
        assert not [n for n in names if SIMPLIFIED.search(n)] and sum(bool(KANA.search(n)) for n in names) > 100


@pytest.mark.parametrize("code", OTHERS)
def test_guides_and_system_prompts(code):
    zh = [f("zh") for f in (prompts.understand_system, prompts.meta_system, prompts.fill_system, prompts.memes_system)]
    own = [f(code) for f in (prompts.understand_system, prompts.meta_system, prompts.fill_system, prompts.memes_system)]
    for a, b in zip(zh, own):
        assert a != b and not SIMPLIFIED.search(b)
        assert code == "ja" or not HAN.search(b)
    style = reference_path(f"{code}/danmaku_style.md").read_text(encoding="utf-8")
    assert style.strip() in own[2]
    named = {"en": ("testament to", "heartwarming", "masterfully", "beautifully captures"), "ja": ("描かれてい", "表現されてい", "心温まる", "と言えるでしょう")}[code]
    assert all(w in style and w in get_lang(code).bookish for w in named)  # the guide names what QC rejects


# ------------------------------------------------------------ rules and QC

GOOD = {
    "en": ["LMAO", "bro is NOT okay", "first time watching", "called it", "wait... thats her brother??", "nooo not the dog", "W", "?", "that soundtrack though",
           "I was today years old when I noticed the clock", "okay who gave him a sword", "10/10 would cry again", "me at 3am", "the way he just LEFT",
           "it's giving final boss", "In my defense I was also fooled", "this is beautiful", "scene of the year"],
    "ja": ["草", "wwwwww", "888888", "初見", "ここ好き", "神回", "え、待って", "伏線きた", "作画やば", "かわいい", "ネタバレやめて", "これは泣く", "お前だったのか…",
           "うp主の趣味が出てる", "そうはならんやろ", "なっとるやろがい！", "明日仕事なんだが", "ありがとうございます！", "この場面何回見ても笑う"],
}
BAD = {
    "en": ["A testament to the power of friendship", "In this scene the rabbit wakes up", "The scene shows a rabbit", "such a heartwarming moment", "Here are the comments:",
           "The rabbit slowly wakes up. He stretches his arms. The butterfly is flying around him.", " ".join(["word"] * 40), "when you XX and it works"],
    "ja": ["友情の大切さが描かれている", "この場面では、うさぎが目を覚まします。", "視聴者の心を温める感動的なシーンです。", "以下がコメントです", "あ" * 80, "XXが止まらない"],
}


@pytest.mark.parametrize("code", OTHERS)
def test_qc_knows_the_language(code):
    slot = {"intent": "comment", "len": 4 if code == "en" else 9}
    assert [t for t in GOOD[code] if qc.check(qc.autofix(t, code), slot, "", code)] == []
    assert [t for t in BAD[code] if not qc.check(qc.autofix(t, code), slot, "", code)] == []
    assert qc.check("", slot, "", code) == get_lang(code).t("q_empty")


@pytest.mark.parametrize("code", OTHERS)
def test_library_and_rule_texts_pass_qc(code):
    lang = get_lang(code)
    slot = {"intent": "meme", "len": 6 if code == "en" else 14}
    for m in memes.load_library(lang=code):
        if not re.search(lang.slot_left, m["text"]):
            assert qc.check(m["text"], slot, "", code) in (None, lang.t("q_long", n=lang.size(m["text"]), hint=slot["len"])), m["text"]
    rng = random.Random(2)
    ctx = {"chars": ["Wren" if code == "en" else "リン"], "quote": "it was never for me" if code == "en" else "あなた宛てよ", "viewers": 200, "title": "", "t": 60}
    for kind in ("video", "text", "comic"):
        for mood in MOODS:
            for intent in rules.templates(code):
                if intent in planner.BASE_MIX["video"]:
                    for _ in range(4):
                        t = rules.rule_text(rng, {"intent": intent, "mood": mood, "persona": "laugher", "len": 5}, ctx, kind, code)
                        if t:
                            t = rules.apply_style(rng, t, "laugher", intent, lang=code)
                            assert "{" not in t and not SIMPLIFIED.search(t) and (code == "ja" or not HAN.search(t)), t


def test_lengths_are_words_in_english():
    en = get_lang("en")
    assert en.size("that is not how gravity works") == 6 and get_lang("ja").size("重力どうした") == 6
    rng = random.Random(3)
    lens = [personas.sample_len(rng, "rep", "knowledge", "en") for _ in range(200)]
    assert min(lens) >= en.knowledge_min and max(lens) <= en.len_cap
    assert max(personas.sample_len(rng, "laugher", "laugh", "en") for _ in range(200)) <= en.short_max
    assert planner._short_name("Wren Halloway", en) and not planner._short_name("Wren Halloway", get_lang("zh"))
    assert qc.dedupe_key("Nooo, he DIDN'T!!", "en") == qc.dedupe_key("nooo he didnt", "en")


def test_writer_output_is_cleaned():
    assert rules.clean_llm_text("he knew the whole time.", "en") == "he knew the whole time"
    assert rules.clean_llm_text("wait...", "en") == "wait..."
    assert qc.autofix("no way \U0001F602", "en") == "no way"
    assert qc.autofix("これは泣く。", "ja") == "これは泣く"


# --------------------------------------------------------------- whole runs

@pytest.mark.parametrize("code", OTHERS)
def test_rules_only_novel(code, tmp_path):
    work = ready_novel(code, tmp_path)
    man = read_json(work / "manifest.json")
    assert man["lang"] == code and len(man["chapters"]) == 2 and man["title"] == META[code]["title"]
    pack = (work / man["packs"][0]["file"]).read_text(encoding="utf-8")
    assert not (HAN if code == "en" else SIMPLIFIED).search(pack.replace(str(work), ""))
    planner.plan(work, density=5, seed=3, llm_share=0)
    assert read_json(work / "plan.json")["lang"] == code
    res = assemble(work)  # nobody writes anything
    recs = comments(work)
    assert res["missing"] == 0 and len(recs) > 60
    right_language([r["text"] for r in recs], code)
    files = export(work)["files"]
    html = Path(files["html"]).read_text(encoding="utf-8")
    assert f'lang="{code}"' in html and get_lang(code).t("h_density") in html
    assert Path(files["wall"]).stat().st_size > 10_000
    labels = html.split("<script", 1)[0]
    assert not (HAN if code == "en" else SIMPLIFIED).search(re.sub(r"<style.*?</style>", "", labels, flags=re.S))


@pytest.mark.parametrize("code", OTHERS)
def test_rules_only_video(code, sample_video, tmp_path):
    work = ready_video(code, sample_video, tmp_path)
    planner.plan(work, density="flood", seed=3, llm_share=0)
    assert assemble(work)["missing"] == 0
    texts = [r["text"] for r in comments(work)]
    right_language(texts, code)  # neither the Chinese subtitles nor the Chinese names of the notes are quoted
    files = export(work, "xml,ass,json,artplayer,dplayer,shots,wall,gif,html")["files"]
    ass = Path(files["ass"]).read_text(encoding="utf-8-sig")
    assert "Style:" in ass and (code == "ja" or ",Arial," in ass)


@pytest.mark.parametrize("code", OTHERS)
def test_rules_only_comic(code, tmp_path):
    (tmp_path / "comic").mkdir()
    for i in range(1, 4):
        Image.new("RGB", (400, 560), (230, 230, 80 * i)).save(tmp_path / "comic" / f"{i}.png")
    work = tmp_path / "w"
    prepare(tmp_path / "comic", work, lang=code)
    conftest.fake_parts(work)
    merge(work)
    planner.plan(work, density=9, seed=3, llm_share=0)
    assemble(work)
    right_language([r["text"] for r in comments(work)], code)
    assert Path(export(work, "json,shots,wall,html")["files"]["wall"]).exists()


class FakeModel(Server):
    """Answers like a model and keeps every request."""

    def __init__(self, code: str):
        self.code, self.systems = code, []
        super().__init__(self._reply)

    def _reply(self, body, _server):
        system, user = (m["content"] if isinstance(m["content"], str) else m["content"][-1]["text"] for m in body["messages"])
        self.systems.append(system)
        lang = get_lang(self.code)
        if system.startswith(lang.t("p_understand")):
            a, b = map(int, re.search(r"P(\d+) – P(\d+)", user).groups())
            s, m, c, q, note, bt = SEGMENTS[self.code][0]
            return json.dumps({"segments": [{"start": a, "end": b, "summary": s, "mood": m, "characters": [c], "quotes": [q],
                                             "beats": [{"t": a + 6, "type": bt, "note": note, "intensity": 3}]}]}, ensure_ascii=False)
        if system.startswith(lang.t("p_meta")):
            return json.dumps(META[self.code], ensure_ascii=False)
        if system.startswith(lang.t("p_memes")):
            return "\n".join(json.dumps({"text": t, "meaning": "test", "intents": ["meme"], "heat": 4}, ensure_ascii=False)
                             for t in (("certified test meme", "we do a little testing") if self.code == "en" else ("テストしか勝たん", "検証班はよ")))
        assert system.startswith(lang.t("p_fill"))
        ids = re.findall(r"^→ (d\d{5})", user, flags=re.M)
        texts = LINES[self.code]
        return "\n".join(json.dumps({"id": i, "text": BAD[self.code][1] if n % 9 == 5 else texts[n % 13] + (f" {n}" if n > 12 else "")}, ensure_ascii=False)
                         for n, i in enumerate(ids))


@pytest.mark.parametrize("code", OTHERS)
def test_model_run(code, tmp_path):
    server = FakeModel(code)
    try:
        res = generate(novel_in(code, tmp_path), llm=LLMConfig(provider="custom", api_key="k", base_url=server.url, model="m", retries=0, concurrency=2),
                       work_dir=tmp_path / "w", density=5, refresh_memes=True, formats="json,html", seed=5, lang=code)
    finally:
        server.close()
    right_language([r["text"] for r in res.danmaku], code)
    assert not {BAD[code][1]} & {r["text"] for r in res.danmaku}
    assert any((tmp_path / "w" / "fill").glob("fix-*.md"))  # the rejected lines came back once
    assert len({s[:60] for s in server.systems}) == 4
    asked = json.dumps(server.bodies, ensure_ascii=False)
    assert not SIMPLIFIED.search(asked) and (code == "ja" or not HAN.search(asked))
    assert (tmp_path / "w" / f"memes.fresh.{code}.jsonl").exists() and memes.load_fresh(lang=code) and not memes.load_fresh()


def test_a_part_of_a_novel_keeps_its_language(tmp_path):
    src = novel_in("en", tmp_path)
    src.write_text(NOVELS["en"].replace("Chapter 1: The", "Prologue: The"), encoding="utf-8")  # a heading only the English rules know
    first = prepare(src, chapters="1", lang="en")
    again = prepare(src, chapters="1")  # the folder next to the novel knows the language
    assert first["selected"] == again["selected"] and again["lang"] == "en" and "Prologue" in json.dumps(first["selected"])
    server = FakeModel("en")
    try:
        res = generate(src, llm=LLMConfig(provider="custom", api_key="k", base_url=server.url, model="m", retries=0), chapters="1", density=2,
                       refresh_memes=False, formats="json")
    finally:
        server.close()
    right_language([r["text"] for r in res.danmaku], "en")


@pytest.mark.parametrize("code", OTHERS)
def test_later_steps_follow_the_plan(code, tmp_path):
    work = ready_novel(code, tmp_path)
    planner.plan(work, density=5, seed=3)
    pack = next((work / "fill").glob("pack-*.md")).read_text(encoding="utf-8")
    assert not (HAN if code == "en" else SIMPLIFIED).search(pack)
    ids = fill(work, code)
    first = next((work / "fill").glob("pack-*.jsonl"))
    recs = read_jsonl(first)
    recs[0]["text"], recs[1]["text"] = BAD[code][1], ""
    first.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in recs), encoding="utf-8")
    res = assemble(work)
    assert res["missing"] == 0 and res["skipped"] == 1 and ids[0] in [x["id"] for x in res["rejectedSamples"]]
    fix = (work / "fill" / "fix-01.md").read_text(encoding="utf-8")
    assert ids[0] in fix and BAD[code][1].rstrip("。") in fix and get_lang(code).t("x_title", no="01", n=1)[:8] in fix
    assert not (HAN if code == "en" else SIMPLIFIED).search(fix)
    (work / "fill" / "fix-01.jsonl").write_text(json.dumps({"id": ids[0], "text": {"en": "ok who paid for this box", "ja": "箱の中身が気になる"}[code]}, ensure_ascii=False), encoding="utf-8")
    assert ids[0] not in [x["id"] for x in assemble(work)["rejectedSamples"]]
    out = stats.check(work)
    assert get_lang(code).t("m_count") in json.dumps(out, ensure_ascii=False)
    assert not (HAN if code == "en" else SIMPLIFIED).search(json.dumps({k: v for k, v in out.items() if k != "work"}, ensure_ascii=False))


# ------------------------------------------------------- choosing a language

def test_chinese_leaves_no_mark(sample_video, tmp_path):
    work = ready_video(None, sample_video, tmp_path)
    planner.plan(work, seed=1)
    assert "lang" not in read_json(work / "manifest.json") and "lang" not in read_json(work / "plan.json")
    assert "lang" not in prepare(sample_video, tmp_path / "again", lang="zh")
    assert all("lang" not in m for m in memes.load_library())


def test_plan_can_switch_the_language(sample_video, tmp_path):
    work = ready_video("en", sample_video, tmp_path)
    planner.plan(work, seed=1, llm_share=0)
    assemble(work)
    prepare(sample_video, work)  # preparing again keeps the choice
    assert folder_lang(work).code == "en"
    planner.plan(work, seed=1, llm_share=0, lang="ja")
    assert folder_lang(work).code == plan_lang(work).code == "ja"
    assemble(work)
    right_language([r["text"] for r in comments(work)], "ja")
    planner.plan(work, seed=1, llm_share=0, lang="zh")
    assert "lang" not in read_json(work / "manifest.json") and "lang" not in read_json(work / "plan.json")


def test_command_line(tmp_path, capsys):
    def run(*argv):
        assert cli.main([str(a) for a in argv]) in (0, None)
        return json.loads(capsys.readouterr().out)

    src, work = novel_in("en", tmp_path), tmp_path / "w"
    assert len(run("chapters", src, "--lang", "en")["chapters"]) == 2
    assert run("prepare", src, "--out", work, "--lang", "en")["lang"] == "en"
    write_notes(work, "en")
    run("scenes", work)
    run("plan", work, "--density", "3", "--rules-only")
    run("assemble", work)
    right_language([r["text"] for r in comments(work)], "en")
    assert run("status", work)["lang"] == "en"
    assert "novels" in run("memes", "stats", work)["circles"]
    assert run("memes", "search", "cooking", "--lang", "en")["hits"] and not run("memes", "search", "let him cook")["hits"]
    assert cli.main(["prepare", str(src), "--out", str(tmp_path / "x"), "--lang", "fr"]) == 1


def test_existing_comments_in_another_language(sample_video, tmp_path):
    real = tmp_path / "real.xml"
    real.write_text('<?xml version="1.0" encoding="UTF-8"?><i>' + "".join(
        f'<d p="{t},1,25,16777215,1700000000,0,abc{t},{t},10">{x}</d>' for t, x in enumerate(["这彩条也太亮了", "测试员好可爱", "前面的你说得对"] * 8, 2)) + "</i>", encoding="utf-8")
    work = ready_video("en", sample_video, tmp_path)
    planner.plan(work, density="flood", seed=2, existing=str(real))
    pack = "".join(p.read_text(encoding="utf-8") for p in (work / "fill").glob("pack-*.md"))
    assert "这彩条也太亮了" in pack and "answer in English" in pack
    fill(work, "en")
    assemble(work)
    recs = comments(work)
    right_language([r["text"] for r in recs], "en")
    merged = Path(export(work, "json", emit="merged")["files"]["json"]).read_text(encoding="utf-8")
    assert "测试员好可爱" in merged
    out = stats.check(work, reference=str(real))
    assert get_lang("en").t("c_other_language") in json.dumps(out, ensure_ascii=False)


def test_fresh_memes_do_not_mix(tmp_path):
    memes.add_fresh([{"text": "新梗一号", "meaning": "测试"}])
    memes.add_fresh([{"text": "brand new bit", "meaning": "test"}, {"text": "新しいネタ", "meaning": "テスト", "lang": "ja"}], lang="en")
    assert [[m["text"] for m in memes.load_fresh(lang=c)] for c in CODES] == [["新梗一号"], ["brand new bit"], ["新しいネタ"]]
    assert len({memes.cache_file(c) for c in CODES}) == 3 and memes.cache_file().name == "memes.fresh.jsonl"
    texts = {c: {m["text"] for m in memes.load_library(lang=c)} for c in CODES}
    assert "brand new bit" in texts["en"] and "brand new bit" not in texts["zh"] | texts["ja"]
    # a line of another language that got into a file is left alone, and one without a language is Chinese
    with memes.cache_file("en").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"text": "混进来的梗", "meaning": "x", "lang": "zh", "collected_at": "2026-12-30"}, ensure_ascii=False) + "\n")
    assert "混进来的梗" not in {m["text"] for m in memes.load_library(lang="en")}


def test_a_chinese_hot_list_is_not_used(monkeypatch, tmp_path):
    from danmakugen import auto
    monkeypatch.setattr(auto, "_fetch_hot_titles", lambda url: ["某明星官宣结婚", "这个冬天第一场雪"])
    server = FakeModel("en")
    try:
        res = generate(novel_in("en", tmp_path), llm=LLMConfig(provider="custom", api_key="k", base_url=server.url, model="m", retries=0),
                       work_dir=tmp_path / "w", density=2, hot_url="http://fake/hot", formats="json", lang="en")
    finally:
        server.close()
    assert not HAN.search(json.dumps(server.bodies, ensure_ascii=False))
    assert any("热榜" in w for w in res.warnings)


# --------------------------------------------------------- reading the source

def test_old_encodings(tmp_path):
    for code, enc in (("ja", "cp932"), ("ja", "euc_jp"), ("ja", "utf-16"), ("en", "cp1252"), ("en", "utf-8-sig")):
        f = tmp_path / f"{enc}.txt"
        text = NOVELS[code].replace("'", "’") if enc == "cp1252" else NOVELS[code]
        f.write_bytes(text.encode(enc))
        assert get_lang(code).read_text(f).replace("\r\n", "\n") == text, enc


def test_headings_and_wrapped_lines(tmp_path):
    f = tmp_path / "b.txt"
    f.write_text("My Book\n\nPrologue\n\nIt was a dark and stormy night, the kind that people in books\nnever have an umbrella for, and Wren had read a lot of books.\n\nChapter One\n\nThe rain stopped.\n\nPart of the roof was missing.\n\n"
                 "Chapter II: The Roof\n\nIt came back.\n\nEpilogue\n\nThe end.\n", encoding="utf-8")
    doc = textsrc.load_text(f, "en")
    assert [c["title"] for c in textsrc.chapter_sizes(doc)] == ["Prologue", "Chapter One", "Chapter II: The Roof", "Epilogue"]
    assert "It was a dark and stormy night, the kind that people in books never have an umbrella for, and Wren had read a lot of books." in [p["text"] for p in doc["paragraphs"]]
    f.write_text("本の題名\n\nプロローグ\n\n雨だった。\n\n第１話　傘\n\n傘がない。\n\nエピローグ\n\nおわり。\n", encoding="utf-8")
    assert [c["title"] for c in textsrc.chapter_sizes(textsrc.load_text(f, "ja"))] == ["プロローグ", "第１話 傘", "エピローグ"]


def test_subtitles_of_the_language_come_first(tmp_path):
    v = tmp_path / "v.mp4"
    v.write_bytes(b"")
    for tag in ("zh", "en", "ja"):
        (tmp_path / f"v.{tag}.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nx\n", encoding="utf-8")
    assert [find_sidecar(v, c).name for c in CODES] == ["v.zh.srt", "v.en.srt", "v.ja.srt"]


# --------------------------------------------------------------------- fonts

@pytest.mark.parametrize("code", CODES)
def test_fonts(code):
    """The family name goes into the .ass file and the burned-in video, so it has to come from the same font file."""
    path = imaging.find_cjk_font(lang=code)
    if not path:
        pytest.skip("no such font on this machine")
    family = imaging.font_family(path, code)
    assert family and "\x00" not in family
    font = imaging.load_font(40, lang=code)
    sample = {"zh": "这弹", "en": "Wq", "ja": "ぁゞ"}[code]
    boxes = {bytes(font.getmask(ch)) for ch in sample + "\uFFFE"}
    assert len(boxes) == 3  # two different glyphs, and neither is the box for a missing one


def test_latin_widths_keep_lines_apart():
    en = get_lang("en")
    assert en.width("WWWWWW") > en.width("aaaaaa") > en.width("iiiiii")
    fonts = [ImageFont.truetype(f, 100) for f in ("C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf") if Path(f).exists()]
    for font in fonts:
        for text in ("WWWWWW NOOOO", "the quick brown fox", "MMMM"):
            assert en.width(text) * 100 >= font.getlength(text) * 0.99, text


def test_packaged_files():
    """Everything a language needs is listed for the wheel."""
    root = Path(__file__).resolve().parents[1]
    toml = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert '"danmakugen.lang"' in toml
    for code in OTHERS:
        assert {p.name for p in (root / "danmaku" / "references" / code).iterdir()} == {"danmaku_style.md", "understanding.md", "meme_collect.md"}
    assert '"*/*.json"' in toml and '"*/*.jsonl"' in toml and '"*/*.md"' in toml
