"""LLM configuration and provider presets.

This module is the single source of truth for *how* SynapseCLI selects an
LLM backend.  It is deliberately provider-agnostic:

* environment variables are read here (via :meth:`LLMConfig.from_env` and
  the ``resolve_*`` helpers)
* provider presets describe metadata (base URL, credential variable names,
  optional default model) — they are **not** claims of live integration
* no network client is constructed and no credentials are required here

Credential precedence (deterministic, never cross-provider):

    explicit ``LLMConfig.api_key``
        -> ``SYNAPSECLI_API_KEY``
        -> provider-specific variable(s) (e.g. ``GROQ_API_KEY_2``)
        -> missing

Base URL precedence:

    explicit ``LLMConfig.base_url``
        -> ``SYNAPSECLI_BASE_URL``
        -> provider-specific variable(s)
        -> preset default
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Mapping, Optional

from synapsecli.llm.errors import LLMConfigurationError

# ---------------------------------------------------------------------------
# Environment variable names
# ---------------------------------------------------------------------------

ENV_PROVIDER = "SYNAPSECLI_PROVIDER"
ENV_API_KEY = "SYNAPSECLI_API_KEY"
ENV_BASE_URL = "SYNAPSECLI_BASE_URL"
ENV_MODEL = "SYNAPSECLI_MODEL"
ENV_INTENT_MODEL = "SYNAPSECLI_INTENT_MODEL"
ENV_SHELL_MODEL = "SYNAPSECLI_SHELL_MODEL"

DEFAULT_PROVIDER = "groq"


def _env(env: Optional[Mapping[str, str]]) -> Mapping[str, str]:
    return os.environ if env is None else env


def _clean(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    return value or None


# ---------------------------------------------------------------------------
# Provider presets
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ProviderPreset:
    """Configuration metadata for a provider.

    ``requires_api_key=False`` is used for local endpoints (e.g. Ollama).
    Presets carry defaults only; they do not assert that a provider has been
    verified end-to-end.
    """

    name: str
    base_url: Optional[str] = None
    api_key_env_vars: tuple[str, ...] = ()
    base_url_env_vars: tuple[str, ...] = ()
    default_model: Optional[str] = None
    requires_api_key: bool = True
    description: str = ""


# NOTE: presets are configuration metadata. Only ``groq`` is continuously
# exercised by SynapseCLI today; the others describe OpenAI-compatible
# endpoints and are provided so users can select them via configuration.
PROVIDER_PRESETS: dict[str, ProviderPreset] = {
    "groq": ProviderPreset(
        name="groq",
        base_url="https://api.groq.com/openai/v1",
        api_key_env_vars=("GROQ_API_KEY_2", "GROQ_API_KEY"),
        base_url_env_vars=("GROQ_BASE_URL",),
        default_model="openai/gpt-oss-120b",
        description="Groq OpenAI-compatible API.",
    ),
    "openai": ProviderPreset(
        name="openai",
        base_url="https://api.openai.com/v1",
        api_key_env_vars=("OPENAI_API_KEY",),
        base_url_env_vars=("OPENAI_BASE_URL",),
        default_model="gpt-4o-mini",
        description="OpenAI API.",
    ),
    "openrouter": ProviderPreset(
        name="openrouter",
        base_url="https://openrouter.ai/api/v1",
        api_key_env_vars=("OPENROUTER_API_KEY",),
        base_url_env_vars=("OPENROUTER_BASE_URL",),
        default_model=None,
        description="OpenRouter aggregator (OpenAI-compatible). Model must be chosen by the user.",
    ),
    "together": ProviderPreset(
        name="together",
        base_url="https://api.together.xyz/v1",
        api_key_env_vars=("TOGETHER_API_KEY",),
        base_url_env_vars=("TOGETHER_BASE_URL",),
        default_model=None,
        description="Together AI (OpenAI-compatible). Model must be chosen by the user.",
    ),
    "fireworks": ProviderPreset(
        name="fireworks",
        base_url="https://api.fireworks.ai/inference/v1",
        api_key_env_vars=("FIREWORKS_API_KEY",),
        base_url_env_vars=("FIREWORKS_BASE_URL",),
        default_model=None,
        description="Fireworks AI (OpenAI-compatible). Model must be chosen by the user.",
    ),
    "mistral": ProviderPreset(
        name="mistral",
        base_url="https://api.mistral.ai/v1",
        api_key_env_vars=("MISTRAL_API_KEY",),
        base_url_env_vars=("MISTRAL_BASE_URL",),
        default_model=None,
        description="Mistral AI (OpenAI-compatible). Model must be chosen by the user.",
    ),
    "google": ProviderPreset(
        name="google",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        api_key_env_vars=("GOOGLE_API_KEY", "GEMINI_API_KEY"),
        base_url_env_vars=("GOOGLE_BASE_URL",),
        default_model=None,
        description="Google Gemini OpenAI-compatible endpoint. Model must be chosen by the user.",
    ),
    "ollama": ProviderPreset(
        name="ollama",
        base_url="http://localhost:11434/v1",
        api_key_env_vars=(),
        base_url_env_vars=("OLLAMA_BASE_URL",),
        default_model="llama3.1",
        requires_api_key=False,
        description="Local Ollama server (OpenAI-compatible /v1 endpoint).",
    ),
    "custom": ProviderPreset(
        name="custom",
        base_url=None,
        api_key_env_vars=(),
        base_url_env_vars=(),
        default_model=None,
        requires_api_key=True,
        description="Any OpenAI-compatible endpoint; base URL must be provided explicitly.",
    ),
}


def available_providers() -> list[str]:
    """Return the sorted names of known providers."""
    return sorted(PROVIDER_PRESETS)


def get_preset(name: str) -> ProviderPreset:
    """Look up a provider preset or raise an actionable error."""
    key = (name or "").strip().lower()
    preset = PROVIDER_PRESETS.get(key)
    if preset is None:
        raise LLMConfigurationError(
            f"Unknown LLM provider '{name}'. "
            f"Known providers: {', '.join(available_providers())}. "
            "Run `synapse config --help` for details."
        )
    return preset


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class LLMConfig:
    """User-supplied LLM configuration.

    ``api_key`` is excluded from ``repr`` so credentials do not leak into
    logs or tracebacks.
    """

    provider: Optional[str] = None
    api_key: Optional[str] = field(default=None, repr=False)
    base_url: Optional[str] = None
    model: Optional[str] = None
    intent_model: Optional[str] = None
    shell_model: Optional[str] = None
    timeout: float = 60.0

    # -- construction -------------------------------------------------------

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "LLMConfig":
        """Build a config from ``SYNAPSECLI_*`` environment variables."""
        e = _env(env)
        return cls(
            provider=_clean(e.get(ENV_PROVIDER)),
            api_key=_clean(e.get(ENV_API_KEY)),
            base_url=_clean(e.get(ENV_BASE_URL)),
            model=_clean(e.get(ENV_MODEL)),
            intent_model=_clean(e.get(ENV_INTENT_MODEL)),
            shell_model=_clean(e.get(ENV_SHELL_MODEL)),
        )

    # -- resolution ---------------------------------------------------------

    def provider_name(self, env: Optional[Mapping[str, str]] = None) -> str:
        explicit = _clean(self.provider)
        if explicit:
            return explicit.lower()
        from_env = _clean(_env(env).get(ENV_PROVIDER))
        if from_env:
            return from_env.lower()
        return DEFAULT_PROVIDER

    def preset(self, env: Optional[Mapping[str, str]] = None) -> ProviderPreset:
        return get_preset(self.provider_name(env))

    def resolve_api_key(self, env: Optional[Mapping[str, str]] = None) -> Optional[str]:
        if _clean(self.api_key):
            return self.api_key
        e = _env(env)
        shared = _clean(e.get(ENV_API_KEY))
        if shared:
            return shared
        for var in self.preset(e).api_key_env_vars:
            value = _clean(e.get(var))
            if value:
                return value
        return None

    def resolve_base_url(self, env: Optional[Mapping[str, str]] = None) -> Optional[str]:
        if _clean(self.base_url):
            return self.base_url
        e = _env(env)
        shared = _clean(e.get(ENV_BASE_URL))
        if shared:
            return shared
        preset = self.preset(e)
        for var in preset.base_url_env_vars:
            value = _clean(e.get(var))
            if value:
                return value
        return preset.base_url

    def resolve_model(self, env: Optional[Mapping[str, str]] = None) -> Optional[str]:
        if _clean(self.model):
            return self.model
        e = _env(env)
        shared = _clean(e.get(ENV_MODEL))
        if shared:
            return shared
        return self.preset(e).default_model

    def resolve_intent_model(self, env: Optional[Mapping[str, str]] = None) -> Optional[str]:
        if _clean(self.intent_model):
            return self.intent_model
        override = _clean(_env(env).get(ENV_INTENT_MODEL))
        return override or self.resolve_model(env)

    def resolve_shell_model(self, env: Optional[Mapping[str, str]] = None) -> Optional[str]:
        if _clean(self.shell_model):
            return self.shell_model
        override = _clean(_env(env).get(ENV_SHELL_MODEL))
        return override or self.resolve_model(env)

    # -- diagnostics --------------------------------------------------------

    def safe_summary(self, env: Optional[Mapping[str, str]] = None) -> dict:
        """A credential-free view of the resolved configuration."""
        return {
            "provider": self.provider_name(env),
            "base_url": self.resolve_base_url(env),
            "model": self.resolve_model(env),
            "intent_model": self.resolve_intent_model(env),
            "shell_model": self.resolve_shell_model(env),
            "api_key": "set" if self.resolve_api_key(env) else "missing",
        }
