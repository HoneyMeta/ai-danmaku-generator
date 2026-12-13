import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "danmaku" / "scripts"))

NOVEL = ROOT / "examples" / "novel" / "修仙界外卖员.txt"


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    """Never touch the real ~/.ai-danmaku-generator meme cache."""
    monkeypatch.setenv("DANMAKU_HOME", str(tmp_path / "_home"))


@pytest.fixture(scope="session")
def sample_video(tmp_path_factory) -> Path:
    """A 40 s colour-bars clip with a sidecar .srt (generated with the bundled ffmpeg)."""
    from danmakugen import media
    d = tmp_path_factory.mktemp("video")
    out = d / "clip.mp4"
    subprocess.run([media.ffmpeg_exe(), "-y", "-loglevel", "error",
                    "-f", "lavfi", "-i", "testsrc2=size=480x270:rate=15:duration=40",
                    "-f", "lavfi", "-i", "sine=frequency=330:duration=40",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)], check=True)
    (d / "clip.srt").write_text(
        "1\n00:00:02,000 --> 00:00:04,000\n你好，我是测试员\n\n2\n00:00:15,000 --> 00:00:18,000\n这就是彩条的力量！\n\n"
        "3\n00:00:30,000 --> 00:00:33,000\n我还会回来的\n", encoding="utf-8")
    return out


@pytest.fixture
def novel(tmp_path) -> Path:
    p = tmp_path / NOVEL.name
    shutil.copyfile(NOVEL, p)
    return p


# ----------------------------------------------------------------- helpers

def fake_parts(work: Path) -> None:
    """Write scenes/part-XX.json covering each understanding pack, plus meta.json."""
    man = json.loads((work / "manifest.json").read_text(encoding="utf-8"))
    for pk in man["packs"]:
        a, b = pk["t0"], pk["t1"]
        if man["unit"] == "s":
            mid = (a + b) / 2
            segs = [
                {"start": a, "end": mid, "summary": "测试员登场打招呼", "mood": "funny", "characters": ["测试员"],
                 "quotes": ["你好，我是测试员"], "beats": [{"t": a + 2, "type": "quote", "note": "一本正经地打招呼", "intensity": 3}]},
                {"start": mid, "end": b, "summary": "彩条全屏闪烁，测试员发表中二宣言", "mood": "hype", "characters": ["测试员"],
                 "quotes": [], "beats": [{"t": mid + 3, "type": "hype", "note": "中二台词", "intensity": 3}]},
            ]
        else:
            a, b = int(a), int(b)
            mid = max(a, (a + b) // 2)
            segs = [
                {"start": a, "end": mid, "summary": "主角被撞进修仙界，成了外卖员", "mood": "funny", "characters": ["林小满"],
                 "quotes": ["就是把你从剑上踹下去。"], "beats": [{"t": a, "type": "funny", "note": "开局就要被踹下剑", "intensity": 2}]},
                {"start": mid, "end": b, "summary": "天雷把麻辣香锅又炒了一遍", "mood": "absurd", "characters": ["紫霄真人"],
                 "quotes": [], "beats": [{"t": b, "type": "climax", "note": "五星好评", "intensity": 3}]},
            ]
        (work / pk["part"]).parent.mkdir(exist_ok=True)
        (work / pk["part"]).write_text(json.dumps({"segments": segs}, ensure_ascii=False), encoding="utf-8")
    meta = {"title": "测试作品", "genre": "沙雕", "synopsis": "一部测试作品。", "circles": ["通用", "小说"],
            "characters": [{"name": "林小满", "nicks": ["小满"], "desc": "外卖员"}, {"name": "测试员", "nicks": ["彩条侠"], "desc": "中二"}]}
    (work / "scenes" / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


FAKE_TEXTS = ["他怎么敢的", "笑死我了这什么啊", "前面的别跑", "这剪辑师加鸡腿", "我室友以为我疯了", "绝了", "好家伙",
              "这才第一集吧", "有一说一挺好看", "救命啊啊啊", "我宣布这是我老公", "细节：他换手了", "这配乐谁选的 太对了"]


def fake_fill_texts(ids: list[str]) -> list[dict]:
    return [{"id": i, "text": FAKE_TEXTS[n % len(FAKE_TEXTS)] + ("" if n < len(FAKE_TEXTS) else str(n))} for n, i in enumerate(ids)]


def fill_all(work: Path, pattern: str = "pack-*.md") -> int:
    n = 0
    for md in sorted((work / "fill").glob(pattern)):
        ids = re.findall(r"^→ (d\d{5})", md.read_text(encoding="utf-8"), flags=re.M)
        md.with_suffix(".jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in fake_fill_texts(ids)), encoding="utf-8")
        n += len(ids)
    return n
