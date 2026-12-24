"""Library mode with a scripted fake model (no network)."""

import json
import re

import pytest

from conftest import FAKE_TEXTS
from danmakugen import LLMConfig, generate
from danmakugen.llm import LLM, LLMError, create


class FakeLLM(LLM):
    def __init__(self, vision=True):
        self.config = LLMConfig(provider="custom", base_url="http://fake", model="fake", api_key="k", vision=vision, concurrency=2)
        self.calls = []

    def complete(self, system, text, images=None, *, json_mode=False):
        self.calls.append((system[:20], len(images or [])))
        if "作品理解" in system:
            m = re.search(r"P(\d+) – P(\d+)", text) or re.search(r"(\d\d:\d\d) – (\d\d:\d\d)", text)
            a, b = m.group(1), m.group(2)
            if ":" not in a:
                a, b = int(a), int(b)
            return "```json\n" + json.dumps({"segments": [{"start": a, "end": b, "summary": "测试片段", "mood": "funny",
                                                           "beats": [{"t": a, "type": "funny", "note": "笑点", "intensity": 3}]}]},
                                           ensure_ascii=False) + "\n```"
        if "整理作品信息" in system:
            return json.dumps({"title": "假作品", "genre": "测试", "synopsis": "略", "circles": ["通用"],
                               "characters": [{"name": "小满", "nicks": ["满满"]}]}, ensure_ascii=False)
        if "流行梗" in system:
            return '{"text": "测试热梗A", "meaning": "测试", "use": "随便用", "intents": ["meme"], "moods": ["funny"], "heat": 5}\n' \
                   '{"text": "测试热梗B", "meaning": "测试"}'
        ids = re.findall(r"^→ (d\d{5})", text, flags=re.M)
        return "\n".join(json.dumps({"id": i, "text": FAKE_TEXTS[n % len(FAKE_TEXTS)] + str(n)}, ensure_ascii=False) for n, i in enumerate(ids))


def test_generate_novel(novel, tmp_path):
    llm = FakeLLM(vision=False)
    res = generate(novel, llm=llm, work_dir=tmp_path / "w", density="dense", refresh_memes=True, formats="json,html")
    assert res.danmaku and "html" in res.files
    stages = {c[0] for c in llm.calls}
    assert any("作品理解" in s for s in stages)
    fresh = (tmp_path / "w" / "memes.fresh.jsonl").read_text(encoding="utf-8")
    assert "测试热梗A" in fresh
    # second run reuses understanding: no new understanding calls
    n_understand = sum(1 for c in llm.calls if "作品理解" in c[0])
    generate(novel, llm=llm, work_dir=tmp_path / "w", density="normal", refresh_memes=False, formats="json")
    assert sum(1 for c in llm.calls if "作品理解" in c[0]) == n_understand


def test_generate_video_sends_images(sample_video, tmp_path):
    llm = FakeLLM(vision=True)
    res = generate(sample_video, llm=llm, work_dir=tmp_path / "w", refresh_memes=False, formats="xml")
    assert res.danmaku
    assert any(n > 0 for s, n in llm.calls if "作品理解" in s)


def test_video_without_vision_uses_subtitles(sample_video, tmp_path):
    llm = FakeLLM(vision=False)
    res = generate(sample_video, llm=llm, work_dir=tmp_path / "w", refresh_memes=False, formats="json")
    assert res.danmaku
    assert any("字幕" in w for w in res.warnings)
    assert all(n == 0 for _, n in llm.calls)


def test_config_presets(monkeypatch):
    for env in ("DASHSCOPE_API_KEY", "DANMAKU_LLM_API_KEY", "DANMAKU_LLM_MODEL", "DANMAKU_LLM_BASE_URL", "DANMAKU_LLM_VISION_MODEL"):
        monkeypatch.delenv(env, raising=False)
    with pytest.raises(LLMError):
        LLMConfig(provider="qwen").resolved()  # no key
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-test")
    cfg = LLMConfig(provider="dashscope").resolved()
    assert cfg.provider == "qwen" and cfg.api_key == "sk-test" and cfg.has_vision
    with pytest.raises(LLMError):
        LLMConfig(provider="openai", api_key="k").resolved()  # model required
    assert LLMConfig(provider="deepseek", api_key="k").resolved().has_vision
    assert not LLMConfig(provider="kimi", api_key="k", model="m").resolved().has_vision  # no known image model
    with pytest.raises(LLMError):
        LLMConfig(provider="nope").resolved()
    llm = create(LLMConfig(provider="custom", base_url="http://localhost:1/v1", model="m", api_key="k"))
    assert llm.url.endswith("/chat/completions")
