"""Any OpenAI-compatible chat/completions endpoint (DeepSeek, Qwen, Doubao,
GLM, Gemini, Kimi, OpenRouter, SiliconFlow, Ollama …) with stdlib urllib."""

from __future__ import annotations

import base64
import json
import random
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .base import LLM, LLMConfig, LLMError

_THINK = re.compile(r"<think>.*?</think>", re.S)

# Every provider words it differently: "Model Not Exist", "model_not_found", "models/x is not found",
# "Not found the model x", "x is not a valid model ID", "ModelNotOpen", "模型不存在" …
_NO_MODEL = re.compile(
    r"model[^。{}\n]{0,160}?(not[ _]?(exist|found|open)|does not exist|no longer available|has been (shut ?down|retired|deprecated))"
    r"|not[ _]found the model|(not a valid|invalid|unknown|no such) model|InvalidEndpointOrModel|not activated the model"
    r"|模型[^。{}]{0,60}?(不存在|已下线|未开通|没有开通)", re.I)


def _image_url(path: Path, raw_base64: bool = False) -> str:
    if raw_base64:
        return base64.b64encode(path.read_bytes()).decode("ascii")
    ext = path.suffix.lower().lstrip(".")
    mime = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "webp": "webp", "gif": "gif"}.get(ext, "jpeg")
    return f"data:image/{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


class OpenAICompatLLM(LLM):
    def __init__(self, config: LLMConfig):
        self.config = config
        self.base = config.base_url.rstrip("/")
        self.url = self.base + "/chat/completions"
        self._rejected: set[str] = set()  # optional fields this service refused; not sent again
        self._models: list[str] | None = None
        self._lock = threading.Lock()

    def complete(self, system: str, text: str, images: list[Path] | None = None, *, json_mode: bool = False) -> str:
        c = self.config
        if images and not c.has_vision:
            raise LLMError("当前模型不支持看图")
        if images:
            content: list[dict] | str = [{"type": "image_url", "image_url": {"url": _image_url(Path(p), c.preset.raw_base64)}} for p in images]
            content.append({"type": "text", "text": text})
            model = c.image_model
        else:
            content, model = text, c.text_model
        body: dict = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
                      "max_tokens": c.max_tokens, "stream": False}
        if c.temperature is not None:
            body["temperature"] = c.temperature
        body.update(c.extra_body or {})
        return self._post(body, for_images=bool(images))

    def _headers(self) -> dict:
        c = self.config
        headers = {"Content-Type": "application/json", "User-Agent": "ai-danmaku-generator"}
        if c.api_key:
            headers["Authorization"] = f"Bearer {c.api_key}"
        headers.update(c.extra_headers or {})
        return headers

    def list_models(self) -> list[str]:
        with self._lock:  # many requests can fail at once; ask only once
            if self._models is None:
                req = urllib.request.Request(self.base + "/models", headers=self._headers())
                try:
                    with urllib.request.urlopen(req, timeout=min(15.0, self.config.timeout)) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    items = data.get("data") if isinstance(data, dict) else data
                    ids = [str(m["id"]) for m in items or [] if isinstance(m, dict) and m.get("id")]
                    self._models = [i.removeprefix("models/") for i in ids]
                except (OSError, ValueError):  # no such endpoint, no network, not JSON
                    self._models = []
            return self._models

    def _without_rejected(self, body: dict) -> dict:
        body = {k: v for k, v in body.items() if k not in self._rejected}
        if "max_tokens" in self._rejected:
            body["max_completion_tokens"] = self.config.max_tokens
        return body

    def _reject(self, body: dict, detail: str) -> bool:
        """Remember an optional field the service complained about. True = worth sending again without it."""
        low = detail.lower()
        found = {k for k in ("temperature", *(self.config.extra_body or {}))
                 if k in body and (k.lower() in low or ("thinking" in k and "thinking" in low))}
        if "max_tokens" in body and "max_completion_tokens" in low:  # newer OpenAI models renamed it
            found.add("max_tokens")
        self._rejected |= found
        return bool(found)

    def _post(self, body: dict, for_images: bool = False) -> str:
        c = self.config
        headers = self._headers()
        last: Exception | None = None
        attempt = 0
        while attempt <= c.retries:
            body = self._without_rejected(body)
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(self.url, data=data, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=c.timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                return self._text(payload)
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", "replace")[:500]
                last = LLMError(f"HTTP {e.code}：{detail}")
                if e.code in (400, 401, 403, 404, 422):
                    if e.code in (400, 422) and self._reject(body, detail):
                        continue  # not a failed attempt: the same request with one field less
                    if e.code == 401:
                        raise LLMError(f"API Key 不对或已过期（HTTP 401：{detail[:200]}）") from None
                    if _NO_MODEL.search(detail):
                        raise LLMError(f"{self.model_help(body['model'], for_images)}（HTTP {e.code}：{detail[:200]}）") from None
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
            attempt += 1
        raise last or LLMError("请求失败")

    @staticmethod
    def _text(payload: dict) -> str:
        if "error" in payload and not payload.get("choices"):
            raise LLMError(f"接口报错：{payload['error']}")
        try:
            choice = payload["choices"][0]
            msg = choice["message"]
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"返回格式不认识：{str(payload)[:300]}")
        content = msg.get("content") or ""
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        content = _THINK.sub("", content).strip()
        if not content and choice.get("finish_reason") == "length":
            raise LLMError("模型还没写出正文，输出额度就用完了（多半花在思考上）：换一个不思考的模型，或在代码里调大 LLMConfig.max_tokens")
        return content


def _retry_after(e: urllib.error.HTTPError) -> float | None:
    v = e.headers.get("Retry-After") if e.headers else None
    try:
        return float(v) if v else None
    except ValueError:
        return None
