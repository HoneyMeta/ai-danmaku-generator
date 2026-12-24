"""Provider presets and the small interface every backend implements:
``complete(system, text, images) -> str``."""

from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..util import DanmakuError


class LLMError(DanmakuError):
    pass


@dataclass(frozen=True)
class Preset:
    base_url: str | None
    model: str | None
    vision_model: str | None
    key_envs: tuple[str, ...]
    api: str = "openai"  # "openai" (chat/completions) or "anthropic" (official SDK)
    note: str = ""
    extra_body: dict = field(default_factory=dict)  # extra request fields; dropped again if the API rejects them
    raw_base64: bool = False                        # images as bare base64 instead of a data: URL


# Writing one-line comments needs no long reasoning, and reasoning tokens eat
# into max_tokens, so thinking is switched off where the provider documents a switch.
_NO_THINKING = {"thinking": {"type": "disabled"}}

# Default model ids checked against each provider's own documentation on 2026-12-23.
# Model ids that are not pinned here must be passed with --model / DANMAKU_LLM_MODEL.
PRESETS: dict[str, Preset] = {
    "claude": Preset(None, "claude-opus-5-6", "claude-opus-5-6", ("ANTHROPIC_API_KEY",), api="anthropic",
                     note="官方 anthropic SDK；也支持 `ant auth login` 登录"),
    "deepseek": Preset("https://api.deepseek.com/v1", "deepseek-flash", "deepseek-flash", ("DEEPSEEK_API_KEY",), extra_body=_NO_THINKING),
    "qwen": Preset("https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus", "qwen3.7-plus", ("DASHSCOPE_API_KEY",),
                   extra_body={"enable_thinking": False}),
    "doubao": Preset("https://ark.cn-beijing.volces.com/api/v3", "doubao-seed-2-0-lite-260428", "doubao-seed-2-0-lite-260428", ("ARK_API_KEY",),
                     extra_body=_NO_THINKING),
    "glm": Preset("https://open.bigmodel.cn/api/paas/v4", "glm-4.7-flash", "glm-4.6v-flash", ("ZHIPUAI_API_KEY", "GLM_API_KEY"),
                  extra_body=_NO_THINKING, raw_base64=True),
    "gemini": Preset("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-3.5-flash-lite", "gemini-3.5-flash-lite",
                     ("GEMINI_API_KEY", "GOOGLE_API_KEY")),
    "kimi": Preset("https://api.moonshot.cn/v1", None, None, ("MOONSHOT_API_KEY", "KIMI_API_KEY")),
    "openai": Preset("https://api.openai.com/v1", None, None, ("OPENAI_API_KEY",)),
    "openrouter": Preset("https://openrouter.ai/api/v1", None, None, ("OPENROUTER_API_KEY",)),
    "siliconflow": Preset("https://api.siliconflow.cn/v1", None, None, ("SILICONFLOW_API_KEY",)),
    "ollama": Preset("http://localhost:11434/v1", None, None, (), note="本地模型，无需 key"),
    "custom": Preset(None, None, None, (), note="任意 OpenAI 兼容接口：给 --base-url 和 --model"),
}

ALIASES = {"anthropic": "claude", "dashscope": "qwen", "tongyi": "qwen", "volcengine": "doubao", "ark": "doubao",
           "zhipu": "glm", "moonshot": "kimi", "google": "gemini", "openai-compatible": "custom", "compatible": "custom"}


@dataclass
class LLMConfig:
    provider: str = "custom"
    api_key: str | None = None
    base_url: str | None = None
    model: str | None = None
    vision_model: str | None = None   # None → reuse `model` when the provider has vision, else no vision
    vision: bool | None = None        # force vision on/off
    temperature: float | None = 0.9   # ignored by the Claude backend
    max_tokens: int = 8000
    timeout: float = 180.0
    retries: int = 3
    concurrency: int = 4
    effort: str = "medium"            # Claude only
    extra_headers: dict = field(default_factory=dict)
    extra_body: dict | None = None    # extra request fields (OpenAI-compatible only); None → the provider's preset, {} → none

    @property
    def preset(self) -> Preset:
        return PRESETS[self.provider]

    def resolved(self) -> "LLMConfig":
        p = ALIASES.get(self.provider.lower(), self.provider.lower())
        if p not in PRESETS:
            raise LLMError(f"未知的模型服务：{self.provider}（可选：{', '.join(PRESETS)}）")
        preset = PRESETS[p]
        key = self.api_key or os.environ.get("DANMAKU_LLM_API_KEY")
        if not key:
            for env in preset.key_envs:
                if os.environ.get(env):
                    key = os.environ[env]
                    break
        base = self.base_url or os.environ.get("DANMAKU_LLM_BASE_URL") or preset.base_url
        model = self.model or os.environ.get("DANMAKU_LLM_MODEL") or preset.model
        vmodel = self.vision_model or os.environ.get("DANMAKU_LLM_VISION_MODEL") or preset.vision_model
        extra = dict(preset.extra_body if self.extra_body is None else self.extra_body)
        cfg = replace(self, provider=p, api_key=key, base_url=base, model=model, vision_model=vmodel, extra_body=extra)
        if preset.api == "openai":
            if not base:
                raise LLMError("需要 --base-url（或环境变量 DANMAKU_LLM_BASE_URL）")
            if not model:
                raise LLMError(f"{p} 需要指定模型：--model（或环境变量 DANMAKU_LLM_MODEL）")
            if not key and p != "ollama":
                envs = " / ".join(preset.key_envs) or "DANMAKU_LLM_API_KEY"
                raise LLMError(f"没有找到 API Key：--api-key，或设置环境变量 {envs}")
        return cfg

    @property
    def has_vision(self) -> bool:
        if self.vision is not None:
            return self.vision
        return bool(self.vision_model)

    @property
    def text_model(self) -> str:
        return self.model or ""

    @property
    def image_model(self) -> str:
        return self.vision_model or self.model or ""

    @classmethod
    def from_env(cls, **overrides) -> "LLMConfig":
        provider = overrides.pop("provider", None) or os.environ.get("DANMAKU_LLM_PROVIDER")
        if not provider:
            provider = _guess_provider()
        return cls(provider=provider, **{k: v for k, v in overrides.items() if v is not None})


def _guess_provider() -> str:
    if os.environ.get("DANMAKU_LLM_BASE_URL"):
        return "custom"
    for name, p in PRESETS.items():
        if any(os.environ.get(e) for e in p.key_envs):
            return name
    return "custom"


class LLM:
    """Backend interface."""

    config: LLMConfig

    def complete(self, system: str, text: str, images: list[Path] | None = None, *, json_mode: bool = False) -> str:
        raise NotImplementedError

    def list_models(self) -> list[str]:
        """Model ids this key can use, or [] when the service does not say."""
        return []

    def model_help(self, model: str, for_images: bool) -> str:
        """What to try when the service does not know `model`."""
        flag = "--vision-model" if for_images else "--model"
        near = similar_models(model, self.list_models())
        if near:
            return f"模型 {model} 不存在、已下线或没有开通。这个 Key 能用的相近模型：{'、'.join(near)}。用 {flag} 换一个"
        return f"模型 {model} 不存在、已下线或没有开通。到服务商控制台查可用的模型名，用 {flag} 换一个"

    def describe(self) -> dict:
        c = self.config
        return {"provider": c.provider, "model": c.text_model, "visionModel": c.image_model if c.has_vision else None}


def similar_models(model: str, available: list[str], limit: int = 5) -> list[str]:
    """Closest ids first: same family (first word of the name), then similar spelling."""
    want = model.lower()
    family = re.split(r"[-_.:/\d]", want.rsplit("/", 1)[-1], maxsplit=1)[0]

    def score(mid: str) -> float:
        name = mid.lower()
        s = difflib.SequenceMatcher(None, want, name).ratio()
        return s + (0.5 if family and family in name else 0.0)

    ranked = sorted(((score(m), m) for m in dict.fromkeys(available)), key=lambda x: (-x[0], x[1]))
    return [m for s, m in ranked if s >= 0.6][:limit]


def create(config: LLMConfig | None = None, **kw) -> LLM:
    cfg = (config or LLMConfig.from_env(**kw)).resolved()
    if cfg.preset.api == "anthropic":
        from .anthropic_backend import AnthropicLLM
        return AnthropicLLM(cfg)
    from .openai_compat import OpenAICompatLLM
    return OpenAICompatLLM(cfg)
