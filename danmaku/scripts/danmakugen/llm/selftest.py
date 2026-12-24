"""One tiny text request and one tiny image request, to find a wrong key, a
retired model id or a model that cannot see before a long run starts."""

from __future__ import annotations

import random
import tempfile
import time
from dataclasses import replace
from pathlib import Path

from ..util import DanmakuError
from .base import LLM, LLMConfig, create

_COLORS = {"红": ((220, 30, 30), "red"), "绿": ((30, 160, 60), "green"), "蓝": ((30, 80, 220), "blue"),
           "黄": ((250, 210, 30), "yellow"), "黑": ((0, 0, 0), "black")}


def check(config: LLMConfig, llm: LLM | None = None) -> dict:
    """{"ok", "provider", "model", "visionModel", "text": {...}, "image": {...}}; never raises on a service error."""
    try:
        llm = llm or create(replace(config, retries=min(config.retries, 1), timeout=min(config.timeout, 60.0), effort="low"))
    except DanmakuError as e:
        return {"ok": False, "provider": config.provider, "error": str(e)}
    out: dict = {"ok": False, **llm.describe()}

    text, _ = _ask(llm, "只回复两个字：收到", None)
    out["text"] = text
    if not llm.config.has_vision:
        out["image"] = {"ok": None, "note": "没有配置看图模型：只能处理小说和有字幕的视频。需要看画面就加 --vision-model"}
        out["ok"] = text["ok"]
        return _lift_error(out)

    from PIL import Image
    name = random.choice(list(_COLORS))
    rgb, english = _COLORS[name]
    with tempfile.TemporaryDirectory(prefix="danmaku-") as tmp:
        path = Path(tmp) / "color.png"
        Image.new("RGB", (256, 256), rgb).save(path)
        image, answer = _ask(llm, "这张纯色图片是什么颜色？从 红、绿、蓝、黄、黑 里选一个，只回答一个字。", [path])
    if image["ok"] and name not in answer and english not in answer.lower():
        image["ok"] = False
        image["error"] = f"接口通了，但模型没认出测试图片（图是{name}色，它答「{answer[:30]}」）：这个模型可能看不了图，用 --vision-model 换一个"
    out["image"] = image
    out["ok"] = text["ok"] and image["ok"]
    return _lift_error(out)


def _ask(llm: LLM, question: str, images: list[Path] | None) -> tuple[dict, str]:
    start = time.monotonic()
    try:
        answer = llm.complete("这是一次连通性测试，按要求简短回答。", question, images).strip()
    except DanmakuError as e:
        return {"ok": False, "seconds": round(time.monotonic() - start, 1), "error": str(e)}, ""
    res: dict = {"ok": bool(answer), "seconds": round(time.monotonic() - start, 1), "reply": answer[:60]}
    if not answer:
        res["error"] = "接口通了，但模型返回了空内容"
    return res, answer


def _lift_error(out: dict) -> dict:
    for part in ("text", "image"):
        err = out[part].get("error")
        if err:
            out["error"] = err
            break
    return out
