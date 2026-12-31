import pytest

from danmakugen import subtitles, textsrc
from danmakugen.util import fmt_pos, parse_json_loose, parse_jsonl_text, parse_time, text_width


def test_parse_time_forms():
    assert parse_time(12) == 12
    assert parse_time("01:05") == 65
    assert parse_time("1:02:03.5") == pytest.approx(3723.5)


def test_fmt_pos_units():
    assert fmt_pos(65, "s") == "01:05"
    assert fmt_pos(12, "para") == "P12"
    assert fmt_pos(3.4, "page") == "第3页"


def test_parse_json_loose_strips_fences_and_prose():
    assert parse_json_loose('好的：\n```json\n{"a": 1}\n```\n') == {"a": 1}
    assert parse_json_loose('结果是 [1, 2] 。') == [1, 2]


def test_parse_jsonl_tolerant():
    recs, errs = parse_jsonl_text('```jsonl\n{"id": "d1", "text": "哈哈"}\nnot json\n{"id": "d2", "text": "草"}\n```')
    assert [r["id"] for r in recs] == ["d1", "d2"]
    assert errs
    recs, _ = parse_jsonl_text('[{"id": "d3", "text": "x"}]')
    assert recs[0]["id"] == "d3"


def test_srt_vtt_ass(tmp_path):
    srt = tmp_path / "a.srt"
    srt.write_text("1\n00:00:01,000 --> 00:00:02,500\n<i>你好</i>\n\n2\n00:00:03,000 --> 00:00:04,000\n世界\n", encoding="utf-8")
    cues = subtitles.load_subtitles(srt)
    assert [c["text"] for c in cues] == ["你好", "世界"]
    assert cues[0]["start"] == pytest.approx(1.0) and cues[0]["end"] == pytest.approx(2.5)

    vtt = tmp_path / "a.vtt"
    vtt.write_text("WEBVTT\n\n00:01.000 --> 00:02.000\n第一句\n\n00:00:05.000 --> 00:00:06.000 align:start\n第二句\n", encoding="utf-8")
    assert [c["text"] for c in subtitles.load_subtitles(vtt)] == ["第一句", "第二句"]

    ass = tmp_path / "a.ass"
    ass.write_text("[Script Info]\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                   "Dialogue: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,{\\an8}台词，带逗号\\N第二行\n", encoding="utf-8")
    cues = subtitles.load_subtitles(ass)
    assert cues[0]["text"].startswith("台词，带逗号")


def test_sidecar_prefers_chinese(tmp_path):
    v = tmp_path / "movie.mkv"
    v.write_bytes(b"")
    (tmp_path / "movie.en.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nhi\n", encoding="utf-8")
    (tmp_path / "movie.zh.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\n嗨\n", encoding="utf-8")
    assert subtitles.find_sidecar(v).name == "movie.zh.srt"


def test_sidecar_of_a_name_with_brackets(tmp_path):
    v = tmp_path / "[Group] Title [01].mp4"
    for name in (v.name, "[Group] Title [01].zh.srt", "[Group] Title [01].ass", "G Title 0.zh.srt"):
        (tmp_path / name).write_text("", encoding="utf-8")
    assert subtitles.find_sidecar(v).name == "[Group] Title [01].zh.srt"


def test_novel_chapters_and_paragraphs(novel):
    doc = textsrc.load_text(novel)
    assert [c["title"] for c in doc["chapters"]] == ["第一章 差评是会要命的", "第二章 雷劫里的麻辣香锅"]
    assert doc["paragraphs"][0]["idx"] == 1
    assert all(p["text"].strip() for p in doc["paragraphs"])
    assert doc["chapters"][1]["start"] > doc["chapters"][0]["start"]


def test_text_width_counts_cjk_wide():
    assert text_width("哈哈") == pytest.approx(2.0)
    assert text_width("ab") < 1.2


def test_first_line_title_is_not_a_paragraph(novel):
    doc = textsrc.load_text(novel)
    assert doc["title"] == "修仙界外卖员"
    assert doc["paragraphs"][0]["text"].startswith("林小满送外卖的第三年")
