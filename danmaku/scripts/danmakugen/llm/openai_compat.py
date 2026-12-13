"""Any OpenAI-compatible chat/completions endpoint (DeepSeek, Qwen, Doubao,
GLM, Gemini, Kimi, OpenRouter, SiliconFlow, Ollama …) with stdlib urllib."""

from __future__ import annotations

import base64
import json
import random
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from .base import LLM, LLMConfig, LLMError

_THINK = re.compile(r"<think>.*?</think>", re.S)


def _data_url(path: Path) -> str:
    ext = path.suffix.lower().lstrip(".")
    mime = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "webp": "webp", "gif": "gif"}.get(ext, "jpeg")
    return f"data:image/{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


class OpenAICompatLLM(LLM):
    def __init__(self, config: LLMConfig):
        self.config = config
        self.url = config.base_url.rstrip("/") + "/chat/completions"

    def complete(self, system: str, text: str, images: list[Path] | None = None, *, json_mode: bool = False) -> str:
        c = self.config
        if images and not c.has_vision:
            raise LLMError("当前模型不支持看图")
        if images:
            content: list[dict] | str = [{"type": "image_url", "image_url": {"url": _data_url(Path(p))}} for p in images]
            content.append({"type": "text", "text": text})
            model = c.image_model
        else:
            content, model = text, c.text_model
        body: dict = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
                      "max_tokens": c.max_tokens, "stream": False}
        if c.temperature is not None:
            body["temperature"] = c.temperature
        return self._post(body)

    def _post(self, body: dict) -> str:
        c = self.config
        headers = {"Content-Type": "application/json", "User-Agent": "ai-danmaku-generator"}
        if c.api_key:
            headers["Authorization"] = f"Bearer {c.api_key}"
        headers.update(c.extra_headers or {})
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        last: Exception | None = None
        for attempt in range(c.retries + 1):
            req = urllib.request.Request(self.url, data=data, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=c.timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                return self._text(payload)
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", "replace")[:500]
                last = LLMError(f"HTTP {e.code}：{detail}")
                if e.code in (400, 401, 403, 404, 422):
                    if e.code == 400 and "temperature" in detail and "temperature" in body:
                        body = {k: v for k, v in body.items() if k != "temperature"}
                        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                        continue
                    raise last
                wait = _retry_after(e) or (2 ** attempt + random.random())
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last = LLMError(f"网络错误：{e}")
                wait = 2 ** attempt + random.random()
            except json.JSONDecodeError as e:
                last = LLMError(f"返回的不是 JSON：{e}")
                wait = 1.0
            if attempt < c.retries:
                time.sleep(min(30.0, wait))
        raise last or LLMError("请求失败")

    @staticmethod
    def _text(payload: dict) -> str:
        if "error" in payload and not payload.get("choices"):
            raise LLMError(f"接口报错：{payload['error']}")
        try:
            msg = payload["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"返回格式不认识：{str(payload)[:300]}")
        content = msg.get("content") or ""
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        return _THINK.sub("", content).strip()


def _retry_after(e: urllib.error.HTTPError) -> float | None:
    v = e.headers.get("Retry-After") if e.headers else None
    try:
        return float(v) if v else None
    except ValueError:
        return None
