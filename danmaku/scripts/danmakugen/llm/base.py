"""Provider presets and the small interface every backend implements:
``complete(system, text, images) -> str``."""

from __future__ import annotations

import os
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


# Model ids that are not pinned here must be passed with --model / DANMAKU_LLM_MODEL.
PRESETS: dict[str, Preset] = {
    "claude": Preset(None, "claude-opus-5-5", "claude-opus-5-5", ("ANTHROPIC_API_KEY",), api="anthropic",
                     note="官方 anthropic SDK；也支持 `ant auth login` 登录"),
    "deepseek": Preset("https://api.deepseek.com/v1", "deepseek-chat", None, ("DEEPSEEK_API_KEY",), note="无视觉：理解阶段只用字幕/正文"),
    "qwen": Preset("https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus", "qwen-vl-max", ("DASHSCOPE_API_KEY",)),
    "doubao": Preset("https://ark.cn-beijing.volces.com/api/v3", "doubao-seed-1-6-251015", "doubao-seed-1-6-251015", ("ARK_API_KEY",)),
    "glm": Preset("https://open.bigmodel.cn/api/paas/v4", "glm-4-flash", "glm-4v-flash", ("ZHIPUAI_API_KEY", "GLM_API_KEY")),
    "gemini": Preset("https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash", "gemini-2.5-flash", ("GEMINI_API_KEY", "GOOGLE_API_KEY")),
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
        cfg = replace(self, provider=p, api_key=key, base_url=base, model=model, vision_model=vmodel)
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

    def describe(self) -> dict:
        c = self.config
        return {"provider": c.provider, "model": c.text_model, "visionModel": c.image_model if c.has_vision else None}


def create(config: LLMConfig | None = None, **kw) -> LLM:
    cfg = (config or LLMConfig.from_env(**kw)).resolved()
    if cfg.preset.api == "anthropic":
        from .anthropic_backend import AnthropicLLM
        return AnthropicLLM(cfg)
    from .openai_compat import OpenAICompatLLM
    return OpenAICompatLLM(cfg)
