"""End to end in agent mode: prepare → (fake) understanding → scenes → plan →
(fake) fills → assemble → export, for a video, a novel and a comic."""

import json
import xml.etree.ElementTree as ET

import pytest
from PIL import Image, ImageDraw

from conftest import fake_parts, fill_all
from danmakugen import DanmakuError
from danmakugen.assembler import assemble
from danmakugen.cli import main as cli_main
from danmakugen.exporters import export
from danmakugen.planner import plan
from danmakugen.ingest import prepare
from danmakugen.scenes import merge
from danmakugen.util import read_jsonl


def _run_rest(work, density, formats):
    merge(work)
    pl = plan(work, density=density, seed=7)
    assert pl["slots"] > 0
    fill_all(work)
    res = assemble(work)
    assert res["total"] > 0 and res["missing"] == 0
    return pl, res, export(work, formats)


def test_video_pipeline(sample_video, tmp_path):
    prep = prepare(sample_video, tmp_path / "w")
    assert prep["kind"] == "video" and prep["subtitles"]["source"] == "sidecar"
    work = tmp_path / "w"
    pack = (work / "understand" / "pack-01.md").read_text(encoding="utf-8")
    assert "你好，我是测试员" in pack and "图片：" in pack
    fake_parts(work)
    pl, res, ex = _run_rest(work, "dense", "xml,ass,artplayer,shots,wall,html")
    recs = read_jsonl(work / "danmaku.jsonl")
    assert all(0 <= r["t"] <= 40 for r in recs)
    assert {r["source"] for r in recs} >= {"rule", "llm"}
    assert any(r["intent"] == "quote" and "测试员" in r["text"] for r in recs)
    assert ET.parse(ex["files"]["xml"]).getroot().findall("d")
    assert (work / "out" / "shots" / "shot-01.jpg").exists()
    html = (work / "out" / "report.html").read_text(encoding="utf-8")
    assert "const DATA" in html and "clip.mp4" in html


def test_missing_fills_produce_fix_packs(sample_video, tmp_path):
    prepare(sample_video, tmp_path / "w")
    work = tmp_path / "w"
    fake_parts(work)
    merge(work)
    plan(work, density="normal", seed=1)
    with pytest.raises(DanmakuError):
        assemble(work)
    assert list((work / "fill").glob("fix-*.md"))
    fill_all(work, "pack-*.md")
    fill_all(work, "fix-*.md")
    assert assemble(work)["missing"] == 0


def test_replan_moves_old_fills_aside(sample_video, tmp_path):
    prepare(sample_video, tmp_path / "w")
    work = tmp_path / "w"
    fake_parts(work)
    merge(work)
    plan(work, density="normal", seed=1)
    fill_all(work)
    plan(work, density="dense", seed=2)
    assert not list((work / "fill").glob("pack-*.jsonl"))
    assert list((work / "fill" / "_old").rglob("pack-*.jsonl"))


def test_novel_pipeline(novel, tmp_path):
    prep = prepare(novel, tmp_path / "w")
    assert prep["kind"] == "text" and prep["chapters"] == 2
    work = tmp_path / "w"
    fake_parts(work)
    _, res, ex = _run_rest(work, "flood", None)
    recs = read_jsonl(work / "danmaku.jsonl")
    assert all(isinstance(r["t"], int) for r in recs)
    assert all("likes" in r for r in recs)
    assert "html" in ex["files"] and "xml" not in ex["files"]
    assert (work / "out" / "shots" / "shot-01.jpg").exists()


def test_comic_pipeline(tmp_path):
    src = tmp_path / "comic"
    src.mkdir()
    for i in range(1, 5):
        img = Image.new("RGB", (600, 850), (240, 240, 240))
        ImageDraw.Draw(img).rectangle([40, 40, 560, 810], outline=(0, 0, 0), width=6)
        img.save(src / f"{i}.png")
    prep = prepare(src, tmp_path / "w")
    assert prep["kind"] == "comic" and prep["pages"] == 4
    work = tmp_path / "w"
    fake_parts(work)
    _, res, ex = _run_rest(work, "dense", "json,shots,wall,html")
    recs = read_jsonl(work / "danmaku.jsonl")
    assert all(1 <= r["t"] < 5 for r in recs)
    assert (work / "out" / "wall.jpg").exists()


def test_cli_prints_json(novel, tmp_path, capsys):
    assert cli_main(["prepare", str(novel), "--out", str(tmp_path / "w")]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["kind"] == "text"
    assert cli_main(["status", str(tmp_path / "w")]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["partsWritten"] == 0 and "pack-01.md" in st["next"]
    assert cli_main(["scenes", str(tmp_path / "w")]) == 1
    assert "error" in json.loads(capsys.readouterr().out)


def test_packs_are_balanced(novel, tmp_path):
    prepare(novel, tmp_path / "w")
    work = tmp_path / "w"
    fake_parts(work)
    merge(work)
    res = plan(work, density="flood", seed=3, pack_size=20)
    sizes = [len(p["slots"]) for p in json.loads((work / "plan.json").read_text(encoding="utf-8"))["packs"]]
    assert max(sizes) - min(sizes) <= 1
