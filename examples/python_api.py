"""Library-mode examples. Run from the repo root after `pip install -e .`

    python examples/python_api.py novel   # the bundled sample novel
    python examples/python_api.py F:/video/demo.mp4
"""

import sys

from danmakugen import LLMConfig, generate


def progress(stage: str, info: dict) -> None:
    print(f"[{stage}] {info}")


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else "novel"
    if target == "novel":
        target = "examples/novel/修仙界外卖员.txt"

    # Pick a provider; the key can also come from its usual environment variable
    # (DASHSCOPE_API_KEY, DEEPSEEK_API_KEY, ANTHROPIC_API_KEY, ...).
    llm = LLMConfig(provider="qwen")            # videos, novels, comics
    # llm = LLMConfig(provider="kimi", model="...", vision_model="...")  # no default model: name one yourself
    # llm = LLMConfig(provider="claude")        # pip install anthropic
    # llm = LLMConfig(provider="custom", base_url="http://localhost:8000/v1", model="my-model", api_key="x")

    result = generate(
        target,
        llm=llm,
        density="dense",                       # sparse / normal / dense / flood, or a number
        formats="xml,ass,artplayer,shots,wall,html",   # add mp4 for a video with the danmaku burned in (slow)
        on_progress=progress,
    )
    print(f"{len(result.danmaku)} 条弹幕 → {result.work_dir}")
    for d in result.danmaku[:10]:
        print(f"{d['t']:>8}  {d['user']['name']:<16} {d['text']}")
    print("报告：", result.files.get("html"))


if __name__ == "__main__":
    main()
