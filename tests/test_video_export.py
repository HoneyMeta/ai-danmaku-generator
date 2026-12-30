"""Finished videos: danmaku burned in (mp4) and danmaku alone on a transparent background (overlay)."""

import hashlib
import json
import re
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import pytest
from PIL import Image, ImageChops, ImageFont

from danmakugen import DanmakuError, generate, media
from danmakugen.cli import build_parser, main as cli_main
from danmakugen.exporters import export, parse_formats, video, video_request
from danmakugen.imaging import font_family
from test_auto import FakeLLM

VIDEO = {"kind": "video", "duration": 200.0}


def _lacking(fmt):
    try:
        media.ffmpeg_with(*video.NEEDS[fmt])
        return False
    except DanmakuError:
        return True


needs_mp4 = pytest.mark.skipif(_lacking("mp4"), reason="this ffmpeg has no libass or libx264")
needs_overlay = pytest.mark.skipif(_lacking("overlay"), reason="this ffmpeg has no libass or prores_ks")


# ------------------------------------------------------------------ helpers

def ff(*args) -> str:
    p = subprocess.run([media.ffmpeg_exe(), "-hide_banner", "-y", *map(str, args)], capture_output=True)
    err = p.stderr.decode("utf-8", "replace")
    assert p.returncode == 0, err[-800:]
    return err


@pytest.fixture(scope="session")
def font(tmp_path_factory) -> str:
    """Pillow's own Latin font as a file: the tests need no installed fonts, and --font is tested along the way."""
    p = tmp_path_factory.mktemp("font") / "my font.ttf"
    p.write_bytes(ImageFont.load_default(20).font_bytes)
    return str(p)


@pytest.fixture(scope="session")
def clip4(tmp_path_factory) -> Path:
    """4 s, plain blue, with sound, and a name that would break a filter argument."""
    out = tmp_path_factory.mktemp("it's 我的 视频") / "a,b;c [1]='100%'.mp4"
    ff("-f", "lavfi", "-i", "color=c=0x103060:s=320x180:r=10:d=4", "-f", "lavfi", "-i", "sine=frequency=330:duration=4",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", out)
    return out


def make_work(src: Path, work: Path, title: str = "demo", texts=((0.0, 1, "HELLO"), (1.0, 5, "TOP"))) -> Path:
    info = media.probe(src)
    work.mkdir(parents=True)
    man = {"kind": "video", "source": str(src), "title": title, "unit": "s", "packs": [], "frames": [], "sheets": [],
           **{k: info[k] for k in ("duration", "width", "height", "fps")}}
    (work / "manifest.json").write_text(json.dumps(man, ensure_ascii=False), encoding="utf-8")
    (work / "scenes.json").write_text('{"segments": [], "meta": {}}', encoding="utf-8")
    write_records(work / "danmaku.jsonl", texts)
    return work


def write_records(path: Path, texts, **more) -> None:
    path.write_text("\n".join(json.dumps({"id": f"d{n:05d}", "t": t, "mode": mode, "text": text, "size": 25, "color": 0xFFFFFF,
                                          "user": {"name": "x", "uid": n, "mid_hash": "aidm0001", "level": 3, "vip": False},
                                          "persona": "laugher", "intent": "laugh", **more}) for n, (t, mode, text) in enumerate(texts, 1)), encoding="utf-8")


def frame(path, t: float, out: Path, mode: str = "RGB") -> Image.Image:
    ff("-ss", f"{t:.3f}", "-i", path, "-frames:v", "1", "-pix_fmt", "rgba" if mode == "RGBA" else "rgb24", out)
    with Image.open(out) as im:
        return im.convert(mode)


def bright(im: Image.Image):
    """Bounding box of the white text."""
    return im.convert("L").point(lambda v: 255 if v > 150 else 0).getbbox()


# ------------------------------------------------------------- without ffmpeg

def test_clip_is_read_in_every_form():
    assert video.parse_clip("01:20-01:50") == (80, 110)
    assert video.parse_clip("80 - 110.5") == (80, 110.5)
    assert video.parse_clip("1:00:05-1:00:10") == (3605, 3610)
    assert video.parse_clip("01:20-", 200) == (80, 200)
    assert video.parse_clip((80, 110)) == (80, 110)
    assert video.parse_clip("01:20-09:00", 200) == (80, 200)
    assert video.parse_clip(None) is None
    for bad in ("01:20", "abc-def", "01:50-01:20", "-5", "10-10"):
        with pytest.raises(DanmakuError):
            video.parse_clip(bad, 200)
    with pytest.raises(DanmakuError, match="视频只有 03:20"):
        video.parse_clip("05:00-06:00", 200)
    assert video._clip_tag((80, 110)) == "01m20s-01m50s"
    assert video._clip_tag((2.5, 3605.25)) == "00m02.5s-1h00m05.25s"


def test_videos_have_to_be_named():
    assert not {"mp4", "overlay"} & set(parse_formats(None, "video") + parse_formats("all", "video") + parse_formats("+gif", "video"))
    assert parse_formats("+mp4", "video") == parse_formats(None, "video") + ["mp4"]
    assert {"gif", "dplayer", "mp4"} <= set(parse_formats("all,mp4", "video"))
    assert parse_formats("mp4,overlay", "video") == ["mp4", "overlay"]


def test_novels_and_comics_get_a_message():
    videos, span, notes = video_request("+mp4", "00:10-00:20", {"kind": "text"})
    assert not videos and span is None and "只用于视频" in notes[0] and "小说" in notes[0]
    with pytest.raises(DanmakuError, match="漫画"):
        video_request("mp4,overlay", None, {"kind": "comic"})
    assert video_request("all", None, {"kind": "text"}) == ([], None, [])


def test_clip_without_a_video_says_so():
    videos, span, notes = video_request("xml", "00:10-00:20", VIDEO)
    assert not videos and "没有用上" in notes[0]
    assert video_request("+overlay,+mp4", "00:10-00:20", VIDEO) == (["mp4", "overlay"], (10, 20), [])


def test_frame_rates_are_exact():
    def rate(fps, tbr=None):
        return video.frame_rate({"fps": fps, "tbr": fps if tbr is None else tbr})
    assert rate(29.97) == Fraction(30000, 1001) and rate(23.98) == Fraction(24000, 1001) and rate(59.94) == Fraction(60000, 1001)
    assert rate(25) == 25 and rate(12.5) == Fraction(25, 2)
    assert rate(29.83, 30) == 30     # a phone's variable frame rate
    assert rate(14.2, 0) == 14       # "1k tbr": no usable base rate
    assert rate(0, 0) == 30


PROBE = """Input #0, mov,mp4, from 'x':
  Duration: 00:00:10.00, start: 0.000000, bitrate: 900 kb/s
  Stream #0:0[0x1](und): Video: {video}
      Side data:
        {side}
  Stream #0:1[0x2](jpn): Audio: opus, 48000 Hz, 5.1, fltp (default)
  Stream #0:2: Video: mjpeg, yuvj420p, 600x900, 90k tbr (attached pic)
"""


@pytest.mark.parametrize("line, side, size, stored", [
    ("h264 (High), yuv420p(tv, bt709), 1920x1080 [SAR 1:1 DAR 16:9], 8 kb/s, 30 fps, 30 tbr, 600 tbn", "Display Matrix: rotation of -90.00 degrees", (1080, 1920), [1080, 1920]),
    ("h264, yuv420p, 1920x1080, 30 fps, 30 tbr, 600 tbn", "displaymatrix: rotation of 180.00 degrees", (1920, 1080), [1920, 1080]),
    ("mpeg2video, yuv420p(tv), 720x576 [SAR 16:15 DAR 4:3], SAR 64:45 DAR 16:9, 25 fps, 25 tbr, 90k tbn", "cpb: bitrate max", (1024, 576), [720, 576]),
    ("h264, yuv420p, 720x576 [SAR 64:45 DAR 16:9], 25 fps, 25 tbr, 90k tbn", "displaymatrix: rotation of 90.00 degrees", (404, 720), [576, 720]),
])
def test_probe_tells_the_shown_size(monkeypatch, tmp_path, line, side, size, stored):
    text = PROBE.format(video=line, side=side).encode()
    monkeypatch.setattr(media, "_run", lambda *a, **k: subprocess.CompletedProcess(a, 1, b"", text))
    (tmp_path / "x").write_bytes(b"")
    info = media.probe(tmp_path / "x")
    assert (info["width"], info["height"]) == size and info["stored"] == stored
    assert info["audio_streams"] == [{"order": 0, "codec": "opus", "default": True, "wide": True}]


def test_font_family_prefers_simplified_chinese(tmp_path):
    """A collection like Noto Sans CJK: the first face is Japanese."""
    def face(at: int, name: str) -> bytes:
        raw = name.encode("utf-16-be")
        table = (0).to_bytes(2, "big") + (1).to_bytes(2, "big") + (18).to_bytes(2, "big")
        table += b"".join(n.to_bytes(2, "big") for n in (3, 1, 0x409, 1, len(raw), 0)) + raw
        head = b"\0\1\0\0" + (1).to_bytes(2, "big") + bytes(6)
        return head + b"name" + bytes(4) + (at + 28).to_bytes(4, "big") + len(table).to_bytes(4, "big") + table
    first = face(20, "Some Sans CJK JP")
    second = face(20 + len(first), "Some Sans CJK SC")
    ttc = b"ttcf" + (0x10000).to_bytes(4, "big") + (2).to_bytes(4, "big") + (20).to_bytes(4, "big") + (20 + len(first)).to_bytes(4, "big")
    (tmp_path / "a.ttc").write_bytes(ttc + first + second)
    assert font_family(tmp_path / "a.ttc") == "Some Sans CJK SC"
    (tmp_path / "b.ttf").write_bytes(b"not a font")
    assert font_family(tmp_path / "b.ttf") is None


def test_missing_parts_are_explained(monkeypatch, clip4, tmp_path):
    monkeypatch.setattr(media, "_parts_of", lambda exe: frozenset({"libx264"}))
    res = export(make_work(clip4, tmp_path / "w"), "ass,mp4,overlay")
    assert "ass" in res["files"] and "mp4" not in res["files"]
    assert any("mp4" in w and "libass" in w and "IMAGEIO_FFMPEG_EXE" in w for w in res["warnings"])
    assert any("overlay" in w and "prores_ks" in w for w in res["warnings"])


def test_run_takes_the_same_options():
    a = build_parser().parse_args(["run", "x.mp4", "--formats", "+mp4,+overlay", "--clip", "01:20-01:50"])
    assert a.clip == "01:20-01:50" and a.formats == "+mp4,+overlay"


# ---------------------------------------------------------------- real videos

@needs_mp4
def test_mp4_has_the_danmaku_and_the_sound(clip4, font, tmp_path):
    before = hashlib.sha256(clip4.read_bytes()).hexdigest()
    said = []
    work = make_work(clip4, tmp_path / "工作 目录" / "w")
    res = export(work, "ass,mp4", font=font, on_progress=lambda stage, info: said.append((stage, info["percent"])))
    assert not res["warnings"]
    out = Path(res["files"]["mp4"])
    assert out.name == "demo.with-danmaku.mp4"
    info = media.probe(out)
    assert info["stored"] == [320, 180] and info["fps"] == 10 and abs(info["duration"] - 4) < 0.15
    text = ff("-i", out, "-f", "null", "-")
    assert re.search(r"Video: h264 .*yuv420p", text) and info["audio_streams"][0]["codec"] == "aac"
    # HELLO scrolls: it enters at the right edge and keeps moving left; TOP stands in the middle from 1 s to 5 s
    a, b = bright(frame(out, 0.5, tmp_path / "a.png")), bright(frame(out, 0.9, tmp_path / "b.png"))
    assert a and b and 200 < b[0] < a[0] < 320 and a[1] < 30
    top = bright(frame(out, 2.0, tmp_path / "c.png").crop((120, 0, 200, 180)))
    assert top and abs((top[0] + top[2]) / 2 - 40) < 4
    assert said[0] == ("mp4", 0) and said[-1] == ("mp4", 100)
    assert hashlib.sha256(clip4.read_bytes()).hexdigest() == before
    assert not list(out.parent.glob("*.part")) and not (work / "tmp").exists()
    assert json.loads((work / "out" / "export.json").read_text(encoding="utf-8"))["files"]["mp4"] == str(out)


@needs_overlay
def test_overlay_is_transparent(clip4, font, tmp_path):
    res = export(make_work(clip4, tmp_path / "w"), "overlay", font=font)
    out = Path(res["files"]["overlay"])
    assert out.name == "demo.overlay.mov" and not res["warnings"]
    info = media.probe(out)
    assert info["stored"] == [320, 180] and info["fps"] == 10 and abs(info["duration"] - 4) < 0.11 and not info["has_audio"]
    im = frame(out, 2.0, tmp_path / "a.png", "RGBA")
    alpha = im.getchannel("A")
    assert alpha.getpixel((5, 170)) == 0
    assert 205 <= alpha.getextrema()[1] <= 225  # 85 % like the ASS file
    # straight alpha: the letters are white, not white already darkened by their own transparency
    raw = im.tobytes()
    assert max(min(raw[i:i + 3]) for i in range(0, len(raw), 4) if raw[i + 3] > 200) > 245


@needs_mp4
def test_clip_shows_what_the_whole_video_shows(clip4, font, tmp_path):
    work = make_work(clip4, tmp_path / "w")
    whole = export(work, "mp4", font=font)["files"]["mp4"]
    res = export(work, "mp4", font=font, clip="00:02-00:03.5")
    part = Path(res["files"]["mp4"])
    assert part.name == "demo.with-danmaku.00m02s-00m03.5s.mp4" and Path(whole).exists()
    assert abs(media.probe(part)["duration"] - 1.5) < 0.1 and media.probe(part)["has_audio"]
    a, b = frame(whole, 2.0, tmp_path / "a.png"), frame(part, 0.0, tmp_path / "b.png")
    assert bright(a) and max(hi for _, hi in ImageChops.difference(a, b).getextrema()) < 60


@needs_mp4
def test_clip_of_a_file_that_is_hard_to_seek(font, tmp_path):
    """ffmpeg enters a .ts at the next key frame: a plain -ss would lose the picture up to there."""
    ff("-f", "lavfi", "-i", "testsrc2=s=160x90:r=10:d=14", "-f", "lavfi", "-i", "sine=d=14", "-c:v", "libx264", "-g", "40", "-sc_threshold", "0",
       "-pix_fmt", "yuv420p", "-c:a", "aac", tmp_path / "a.mp4")
    ff("-i", tmp_path / "a.mp4", "-c", "copy", tmp_path / "a.ts")
    work = make_work(tmp_path / "a.ts", tmp_path / "w", texts=((13.9, 1, "LATE"),))
    part = export(work, "mp4", font=font, clip="11.5-12.5")["files"]["mp4"]
    assert abs(media.probe(part)["duration"] - 1) < 0.1
    a, b = frame(tmp_path / "a.mp4", 11.5, tmp_path / "a.png"), frame(part, 0.0, tmp_path / "b.png")
    assert sum(ImageChops.difference(a, b).convert("L").histogram()[60:]) < 100


@needs_overlay
def test_overlay_clip(clip4, font, tmp_path):
    work = make_work(clip4, tmp_path / "w")
    whole = export(work, "overlay", font=font)["files"]["overlay"]
    part = export(work, "overlay", font=font, clip=(2, 3))["files"]["overlay"]
    assert abs(media.probe(part)["duration"] - 1) < 0.05
    a, b = frame(whole, 2.0, tmp_path / "a.png", "RGBA"), frame(part, 0.0, tmp_path / "b.png", "RGBA")
    assert a.getbbox() and max(hi for _, hi in ImageChops.difference(a, b).getextrema()) < 8


@needs_mp4
def test_phone_video_odd_size_and_other_sound(clip4, font, tmp_path):
    turned = tmp_path / "turned.mp4"
    ff("-display_rotation", "90", "-i", clip4, "-c", "copy", turned)
    work = make_work(turned, tmp_path / "w1")
    man = json.loads((work / "manifest.json").read_text(encoding="utf-8"))
    (work / "manifest.json").write_text(json.dumps({**man, "width": 320, "height": 180}), encoding="utf-8")  # as 0.4.0 wrote it
    res = export(work, "ass,mp4", font=font)
    assert "PlayResX: 180\nPlayResY: 320" in Path(res["files"]["ass"]).read_text(encoding="utf-8-sig")
    out = media.probe(res["files"]["mp4"])
    assert out["stored"] == [180, 320]
    top = bright(frame(res["files"]["mp4"], 3.0, tmp_path / "a.png"))
    assert top[3] < 60

    odd = tmp_path / "odd.mkv"  # odd size, and sound that is not copied
    ff("-f", "lavfi", "-i", "color=c=navy:s=161x121:r=10:d=1,format=yuv444p", "-f", "lavfi", "-i", "sine=d=1", "-c:v", "libx264", "-c:a", "flac", odd)
    info = media.probe(export(make_work(odd, tmp_path / "w2"), "mp4", font=font)["files"]["mp4"])
    assert info["stored"] == [160, 120] and info["audio_streams"][0]["codec"] == "aac"


@needs_mp4
def test_merged_set(clip4, font, tmp_path):
    work = make_work(clip4, tmp_path / "w", texts=((0.0, 1, "NEW"),))
    (work / "plan.json").write_text('{"existing": {"kept": 1}}', encoding="utf-8")
    write_records(work / "existing.jsonl", ((0.0, 5, "REAL"),), source="existing")
    res = export(work, "mp4", emit="merged", font=font)
    out = Path(res["files"]["mp4"])
    assert out.parent == work / "out" / "merged" and res["existing"] == 1
    assert bright(frame(out, 0.3, tmp_path / "a.png").crop((120, 0, 200, 60)))  # the real one, in the middle


@needs_mp4
def test_failure_leaves_the_rest_alone(clip4, tmp_path, monkeypatch):
    work = make_work(clip4, tmp_path / "w")
    good = Path(export(work, "mp4")["files"]["mp4"]).read_bytes()
    monkeypatch.setattr(video, "_burn_args", lambda *a: ["-i", "nowhere.mp4", "-f", "mp4"])
    res = export(work, "ass,xml,mp4")
    assert {"ass", "xml"} <= set(res["files"]) and "mp4" not in res["files"]
    assert any(w.startswith("mp4 导出失败") for w in res["warnings"])
    assert not list((work / "out").glob("*.part"))
    assert (work / "out" / "demo.with-danmaku.mp4").read_bytes() == good


@needs_mp4
def test_interrupt_stops_ffmpeg_and_cleans_up(clip4, tmp_path):
    work = make_work(clip4, tmp_path / "w")
    procs = []

    def stop(stage, info):
        if info["percent"]:
            raise KeyboardInterrupt

    real = subprocess.Popen

    class Spy(real):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            procs.append(self)

    video.subprocess.Popen = Spy
    try:
        with pytest.raises(KeyboardInterrupt):
            export(work, "ass,mp4", on_progress=stop)
    finally:
        video.subprocess.Popen = real
    assert procs[-1].returncode is not None
    assert (work / "out" / "export.json").exists() and (work / "out" / "demo.danmaku.ass").exists()
    assert not list((work / "out").glob("*mp4*")) and not (work / "tmp").exists()


@needs_mp4
def test_never_replaces_the_source_or_an_open_file(clip4, tmp_path):
    src = tmp_path / "demo.with-danmaku.mp4"
    src.write_bytes(clip4.read_bytes())
    res = export(make_work(src, tmp_path / "w"), "mp4", out_dir=tmp_path)
    assert src.read_bytes() == clip4.read_bytes()
    second = Path(res["files"]["mp4"])
    assert second.name == "demo.with-danmaku-2.mp4" and any("没有覆盖" in w for w in res["warnings"])
    if sys.platform == "win32":
        with second.open("rb"):  # as when it is playing
            assert export(tmp_path / "w", "mp4", out_dir=tmp_path)["files"]["mp4"].endswith("-3.mp4")


@needs_mp4
def test_generate_and_cli(clip4, tmp_path, capsys):
    llm = FakeLLM()
    with pytest.raises(DanmakuError):
        generate(clip4, llm=llm, work_dir=tmp_path / "w", refresh_memes=False, formats="+mp4", export_options={"clip": "09:00-09:30"})
    assert not llm.calls  # a typo costs nothing
    stages = []
    res = generate(clip4, llm=llm, work_dir=tmp_path / "w", density=120, refresh_memes=False, formats="mp4",
                   export_options={"clip": "00:01-00:02"}, on_progress=lambda stage, info: stages.append(stage))
    assert res.files["mp4"].endswith(".00m01s-00m02s.mp4") and "mp4" in stages
    capsys.readouterr()
    assert cli_main(["export", str(tmp_path / "w"), "--formats", "mp4", "--clip", "00:01-00:02"]) == 0
    got = capsys.readouterr()
    assert json.loads(got.out)["files"]["mp4"] == res.files["mp4"]
    assert "[danmaku] 压制 mp4 100%（00:01 / 00:01）" in got.err
    assert cli_main(["export", str(tmp_path / "w"), "--formats", "mp4", "--clip", "banana"]) == 1
    assert "01:20-01:50" in json.loads(capsys.readouterr().out)["error"]
