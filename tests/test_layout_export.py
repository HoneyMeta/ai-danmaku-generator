import json
import xml.etree.ElementTree as ET

from danmakugen.exporters import ass as ass_mod
from danmakugen.exporters import bili_xml, web
from danmakugen.layout import layout


def _records(n=120):
    return [{"id": f"d{i:05d}", "t": i * 0.3, "text": "测试弹幕" * (1 + i % 3), "mode": 5 if i % 17 == 0 else 1, "size": 25,
             "color": 0xFFFFFF, "user": {"name": f"user{i}", "uid": i, "mid_hash": "abcd1234", "level": 3, "vip": False},
             "persona": "laugher", "intent": "laugh"} for i in range(n)]


def test_layout_drop_mode_never_collides():
    recs = _records()
    W, H, px = 1280, 720, 36
    placed = layout(recs, W, H, px, overlap="drop")
    by_lane = {}
    for p in placed:
        if p.mode == 1:
            by_lane.setdefault(p.lane, []).append(p)
    for lane in by_lane.values():
        lane.sort(key=lambda p: p.start)
        for a, b in zip(lane, lane[1:]):
            # sample the overlap window: the later one must never be left of the earlier one's tail
            for k in range(20):
                t = b.start + k * 0.4
                if a.active(t) and b.active(t):
                    assert b.x_at(t, W) >= a.x_at(t, W) + a.width - 1


def test_bili_xml_parses(tmp_path):
    p = bili_xml.write_bili_xml(_records(10) + [{**_records(1)[0], "text": "<&>\x01特殊"}], tmp_path / "a.xml")
    root = ET.parse(p).getroot()
    ds = root.findall("d")
    assert len(ds) == 11
    fields = ds[0].get("p").split(",")
    assert len(fields) == 9 and fields[1] == "5"
    assert ds[-1].text == "<&>特殊"


def test_ass_has_dialogues(tmp_path):
    p, n = ass_mod.write_ass(_records(40), tmp_path / "a.ass", width=1280, height=720)
    text = p.read_text(encoding="utf-8-sig")
    assert "PlayResX: 1280" in text
    assert text.count("Dialogue:") == n > 0
    assert "\\move(" in text


def test_web_players(tmp_path):
    recs = _records(5)
    art = json.loads(web.write_artplayer(recs, tmp_path / "a.json").read_text(encoding="utf-8"))
    assert art[0]["color"] == "#FFFFFF" and art[0]["mode"] == 1
    dp = json.loads(web.write_dplayer(recs, tmp_path / "d.json").read_text(encoding="utf-8"))
    assert dp["code"] == 0 and len(dp["data"][0]) == 5
