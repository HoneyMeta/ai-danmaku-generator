"""Claude through the official ``anthropic`` SDK (pip install anthropic).

Credentials: ANTHROPIC_API_KEY, or a profile from ``ant auth login`` – the
zero-argument client resolves either. Refusal fallbacks are enabled by default
(server-side, routed by refusal category)."""

from __future__ import annotations

import base64
from pathlib import Path

from .base import LLM, LLMConfig, LLMError

# Models that accept the server-side `fallbacks` parameter.
FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-6", "claude-opus-5-5", "claude-opus-5",
                   "claude-sonnet-5-6", "claude-sonnet-5-5"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"
_NO_LOGIN = "Claude 认证失败：设置 ANTHROPIC_API_KEY，或运行 `ant auth login`"


def _media_type(path: Path) -> str:
    ext = path.suffix.lower()
    return {".png": "image/png", ".webp": "image/webp", ".gif": "image/gif"}.get(ext, "image/jpeg")


class AnthropicLLM(LLM):
    def __init__(self, config: LLMConfig):
        try:
            import anthropic
        except ImportError as e:
            raise LLMError("使用 Claude 需要先安装官方 SDK：pip install anthropic") from e
        self._anthropic = anthropic
        self.config = config
        kwargs = {"max_retries": config.retries, "timeout": config.timeout}
        if config.api_key:
            kwargs["api_key"] = config.api_key
        if config.base_url:
            kwargs["base_url"] = config.base_url
        self.client = anthropic.Anthropic(**kwargs)

    def list_models(self) -> list[str]:
        try:
            return [m.id for m in self.client.models.list(limit=100)]
        except self._anthropic.APIError:
            return []

    def complete(self, system: str, text: str, images: list[Path] | None = None, *, json_mode: bool = False) -> str:
        a = self._anthropic
        c = self.config
        content: list[dict] = []
        for p in images or []:
            p = Path(p)
            content.append({"type": "image", "source": {"type": "base64", "media_type": _media_type(p),
                                                        "data": base64.standard_b64encode(p.read_bytes()).decode("ascii")}})
        content.append({"type": "text", "text": text})
        model = c.image_model if images else c.text_model
        params: dict = {
            "model": model,
            "max_tokens": max(c.max_tokens, 16000),
            "system": system,
            "messages": [{"role": "user", "content": content}],
            "output_config": {"effort": c.effort},
        }
        if model in FALLBACK_MODELS:
            params["betas"] = [FALLBACK_BETA]
            params["fallbacks"] = "default"
        try:
            with self.client.beta.messages.stream(**params) as stream:
                msg = stream.get_final_message()
        except TypeError as e:
            if "keyword argument" in str(e):  # SDKs before 0.120 do not know the `fallbacks` option
                raise LLMError(f"anthropic SDK {a.__version__} 太旧（需要 0.120 以上）：pip install -U anthropic") from e
            if "authentication" in str(e):  # the SDK found no credentials at all
                raise LLMError(_NO_LOGIN) from e
            raise
        except a.BadRequestError as e:
            raise LLMError(f"Claude 请求无效：{e.message}") from e
        except a.NotFoundError as e:
            raise LLMError(self.model_help(model, bool(images))) from e
        except a.AuthenticationError as e:
            raise LLMError(_NO_LOGIN) from e
        except a.RateLimitError as e:
            raise LLMError("Claude 触发限流，稍后再试或调低并发（--concurrency）") from e
        except a.APIStatusError as e:
            raise LLMError(f"Claude 接口错误 {e.status_code}：{e.message}") from e
        except a.APIConnectionError as e:
            raise LLMError(f"连不上 Claude 接口：{e}") from e
        if msg.stop_reason == "refusal":
            cat = getattr(getattr(msg, "stop_details", None), "category", None)
            raise LLMError(f"Claude 拒绝了这次请求（类别：{cat or '未知'}）")
        out = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        if not out.strip():
            raise LLMError(f"Claude 没有返回文本（stop_reason={msg.stop_reason}）")
        return out.strip()
