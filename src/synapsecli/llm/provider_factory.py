"""Provider factory and lifecycle.

Translates a resolved :class:`~synapsecli.llm.llm_config.LLMConfig` into a concrete
:class:`~synapsecli.llm.providers.base.LLMProvider`.

This module owns *provider lifecycle*: it constructs providers and, for the
default application path, caches one provider per effective configuration so
that the intent and shell stages share a single HTTP client and connection
pool.  It is still construction, not routing/failover: exactly one provider
is built for the configured backend.

Provider-specific decisions live here and in the presets — never in the
orchestrator.
"""

from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict
from typing import Mapping, Optional

from synapsecli.llm.errors import LLMConfigurationError
from synapsecli.llm.llm_config import LLMConfig, ProviderPreset, get_preset
from synapsecli.llm.providers.base import LLMProvider
from synapsecli.llm.providers.openai_compatible import OpenAICompatibleProvider

# Explicitly injected provider (tests / embedding).  When set it always wins.
_default_provider: Optional[LLMProvider] = None

# Providers cached by a fingerprint of their client-affecting configuration.
# Bounded so a long-lived process that varies configuration cannot grow
# without limit.
_provider_cache: "OrderedDict[tuple, LLMProvider]" = OrderedDict()
_MAX_CACHED_PROVIDERS = 8

# Guards singleton creation, cache mutation, and reset.
_lock = threading.RLock()

# Placeholder passed to SDKs that insist on a non-empty key for local
# endpoints (e.g. Ollama).
_NO_KEY_PLACEHOLDER = "not-required"

_Resolved = tuple[LLMConfig, str, ProviderPreset, str, Optional[str], Optional[str]]


def _resolve(
    config: Optional[LLMConfig],
    env: Optional[Mapping[str, str]],
) -> _Resolved:
    """Resolve and validate provider settings without building a client."""
    config = config or LLMConfig.from_env(env)
    name = config.provider_name(env)
    preset = get_preset(name)  # raises for unknown providers

    base_url = config.resolve_base_url(env)
    if not base_url:
        raise LLMConfigurationError(
            "SynapseCLI LLM provider is not configured.\n\n"
            f"Provider '{name}' requires a base URL.\n"
            "Set SYNAPSECLI_BASE_URL (or config.base_url), then configure "
            "SYNAPSECLI_MODEL.\n\n"
            "Run `synapse config --help` for details."
        )

    api_key = config.resolve_api_key(env)
    if preset.requires_api_key and not api_key:
        variables = ", ".join(preset.api_key_env_vars) or "the provider-specific key variable"
        raise LLMConfigurationError(
            "SynapseCLI LLM provider is not configured.\n\n"
            f"Provider '{name}' has no API key.\n"
            f"Set SYNAPSECLI_API_KEY (or {variables}), then configure "
            "SYNAPSECLI_MODEL.\n\n"
            "Run `synapse config --help` for details."
        )

    return config, name, preset, base_url, api_key, config.resolve_model(env)


def _construct(resolved: _Resolved) -> LLMProvider:
    config, name, preset, base_url, api_key, model = resolved
    return OpenAICompatibleProvider(
        name=name,
        base_url=base_url,
        api_key=api_key or _NO_KEY_PLACEHOLDER,
        model=model,
        timeout=config.timeout,
        requires_api_key=preset.requires_api_key,
    )


def _fingerprint(resolved: _Resolved) -> tuple:
    """Identity of the *client-affecting* configuration.

    The API key is hashed, never stored in the key, so cache internals cannot
    leak credentials.  The per-stage intent/shell model is passed on every
    completion call and therefore does not need to split the client.
    """
    config, name, preset, base_url, api_key, model = resolved
    key_hash = hashlib.sha256((api_key or "").encode("utf-8")).hexdigest()[:16]
    return (
        name,
        base_url,
        key_hash,
        float(config.timeout),
        bool(preset.requires_api_key),
        model,
    )


def create_provider(
    config: Optional[LLMConfig] = None,
    env: Optional[Mapping[str, str]] = None,
) -> LLMProvider:
    """Build a *fresh* provider from configuration.

    Use this when an isolated instance is required (tests, embedding).
    Application code should call :func:`get_default_provider` so clients are
    reused.

    Raises:
        LLMConfigurationError: for unknown providers, a missing base URL, or
            a provider that requires credentials when none are configured.
    """
    return _construct(_resolve(config, env))


def get_default_provider(
    config: Optional[LLMConfig] = None,
    env: Optional[Mapping[str, str]] = None,
) -> LLMProvider:
    """Return a shared provider for the resolved configuration.

    Providers are cached by :func:`_fingerprint`, so repeated calls with an
    equivalent configuration return the same instance and share one client /
    connection pool.  A configuration change that affects the client
    (provider, base URL, credential, timeout, default model) produces a
    different provider instead of reusing an incompatible one.

    An explicitly injected provider (:func:`set_default_provider`) always
    takes precedence.
    """
    global _default_provider

    with _lock:
        if _default_provider is not None:
            return _default_provider

        resolved = _resolve(config, env)
        key = _fingerprint(resolved)

        cached = _provider_cache.get(key)
        if cached is not None:
            _provider_cache.move_to_end(key)
            return cached

        provider = _construct(resolved)
        _provider_cache[key] = provider
        while len(_provider_cache) > _MAX_CACHED_PROVIDERS:
            # Drop the least-recently-used reference without closing it:
            # another caller may still hold it.  Explicit cleanup is
            # available through :func:`close_all_providers`.
            _provider_cache.popitem(last=False)
        return provider


def set_default_provider(provider: LLMProvider) -> None:
    """Inject a provider that takes precedence over the cached default."""
    global _default_provider
    with _lock:
        _default_provider = provider


def reset_default_provider() -> None:
    """Forget the injected provider and every cached provider.

    Does not close clients: callers may still hold references.  Use
    :func:`close_all_providers` for explicit cleanup (tests/shutdown).
    """
    global _default_provider
    with _lock:
        _default_provider = None
        _provider_cache.clear()


def close_all_providers() -> None:
    """Close every cached/injected provider's client and clear the cache."""
    global _default_provider
    with _lock:
        providers = list(_provider_cache.values())
        if _default_provider is not None:
            providers.append(_default_provider)
        _provider_cache.clear()
        _default_provider = None

    for provider in providers:
        close = getattr(provider, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass
