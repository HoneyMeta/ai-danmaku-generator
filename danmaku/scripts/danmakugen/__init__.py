"""danmakugen – generate bullet comments (弹幕) for videos, novels and comics.

Library mode::

    from danmakugen import generate, LLMConfig

    result = generate("F:/video/demo.mp4", llm=LLMConfig(provider="qwen", api_key="sk-..."), density="dense")
    print(result.files["html"], len(result.danmaku))

Step by step (the same steps an AI assistant runs in agent mode)::

    from danmakugen import prepare, merge_scenes, plan, assemble, export
"""

__version__ = "0.4.0"

from .util import DanmakuError  # noqa: E402

__all__ = ["__version__", "DanmakuError", "generate", "GenerateResult", "LLMConfig", "LLMError", "create_llm",
           "prepare", "merge_scenes", "plan", "assemble", "export"]


def __getattr__(name):  # lazy imports keep `import danmakugen` light
    if name in ("generate", "GenerateResult"):
        from . import auto
        return getattr(auto, name)
    if name in ("LLMConfig", "LLMError"):
        from . import llm
        return getattr(llm, name)
    if name == "create_llm":
        from .llm import create
        return create
    if name == "prepare":
        from .ingest import prepare
        return prepare
    if name == "merge_scenes":
        from .scenes import merge
        return merge
    if name == "plan":
        from .planner import plan
        return plan
    if name == "assemble":
        from .assembler import assemble
        return assemble
    if name == "export":
        from .exporters import export
        return export
    raise AttributeError(name)
