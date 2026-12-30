"""Generic OpenAI-compatible provider.

Works with any endpoint that implements the OpenAI ``/chat/completions``
contract (Groq, OpenAI, OpenRouter, Together, Fireworks, Mistral, Google's
OpenAI-compatible endpoint, local Ollama, or a fully custom gateway).

The ``openai`` SDK is imported lazily so importing SynapseCLI never
requires the package or credentials.  A client may be injected for tests.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Optional, Sequence

from synapsecli.llm.errors import LLMConfigurationError, LLMProviderError
from synapsecli.llm.providers.base import LLMProvider
from synapsecli.llm.usage import CompletionResult, TokenUsage

logger = logging.getLogger(__name__)


def _extract_usage(response: Any) -> Optional[TokenUsage]:
    """Return provider-reported usage, or ``None`` when unavailable.

    Never estimates token counts from text length.
    """
    raw = getattr(response, "usage", None)
    if raw is None:
        return None

    def _int(name: str) -> Optional[int]:
        value = getattr(raw, name, None)
        if value is None and isinstance(raw, dict):
            value = raw.get(name)
        return value if isinstance(value, int) else None

    usage = TokenUsage(
        prompt_tokens=_int("prompt_tokens"),
        completion_tokens=_int("completion_tokens"),
        total_tokens=_int("total_tokens"),
    )
    if usage.prompt_tokens is None and usage.completion_tokens is None and usage.total_tokens is None:
        return None
    return usage


class OpenAICompatibleProvider(LLMProvider):
    def __init__(
        self,
        *,
        base_url: str,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        name: str = "openai-compatible",
        timeout: float = 60.0,
        default_headers: Optional[dict] = None,
        requires_api_key: bool = True,
        client: Any = None,
    ) -> None:
        self.name = name
        self._base_url = base_url
        self._api_key = api_key
        self._model = model
        self._timeout = timeout
        self._default_headers = dict(default_headers or {})
        self._requires_api_key = requires_api_key
        # Injected client (tests / embedding); built lazily otherwise.
        self._client = client
        self._client_lock = threading.Lock()

    # -- client lifecycle ---------------------------------------------------

    @property
    def client(self) -> Any:
        # Double-checked locking: concurrent callers must not build two
        # clients for the same provider instance.
        if self._client is None:
            with self._client_lock:
                if self._client is None:
                    self._client = self._build_client()
        return self._client

    def close(self) -> None:
        """Close the underlying SDK client, if any.

        Idempotent and safe to call on a provider that never built a client.
        A closed provider rebuilds lazily if it is used again.
        """
        with self._client_lock:
            client, self._client = self._client, None
        close = getattr(client, "close", None)
        if callable(close):
            close()

    def _build_client(self) -> Any:
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover - exercised only without SDK
            raise LLMConfigurationError(
                "The 'openai' package is required for OpenAI-compatible "
                "providers. Install it with: pip install openai"
            ) from exc

        return OpenAI(
            api_key=self._api_key or "not-required",
            base_url=self._base_url,
            timeout=self._timeout,
            default_headers=self._default_headers or None,
        )

    # -- completion ---------------------------------------------------------

    def complete(
        self,
        messages: Sequence[dict],
        *,
        model: Optional[str] = None,
        temperature: float = 0.0,
        top_p: Optional[float] = None,
        seed: Optional[int] = None,
        response_format: Optional[dict] = None,
    ) -> str:
        return self.complete_with_usage(
            messages,
            model=model,
            temperature=temperature,
            top_p=top_p,
            seed=seed,
            response_format=response_format,
        ).text

    def complete_with_usage(
        self,
        messages: Sequence[dict],
        *,
        model: Optional[str] = None,
        temperature: float = 0.0,
        top_p: Optional[float] = None,
        seed: Optional[int] = None,
        response_format: Optional[dict] = None,
        stage: Optional[str] = None,
    ) -> CompletionResult:
        chosen_model = model or self._model
        if not chosen_model:
            raise LLMConfigurationError(
                "SynapseCLI LLM provider is not configured.\n\n"
                f"No model configured for provider '{self.name}'.\n"
                "Set SYNAPSECLI_MODEL (or SYNAPSECLI_INTENT_MODEL / "
                "SYNAPSECLI_SHELL_MODEL).\n\n"
                "Run `synapse config --help` for details."
            )

        if self._requires_api_key and not self._api_key:
            raise LLMConfigurationError(
                "SynapseCLI LLM provider is not configured.\n\n"
                f"Provider '{self.name}' has no API key.\n"
                "Set SYNAPSECLI_API_KEY (or the provider-specific key "
                "variable), then configure SYNAPSECLI_MODEL.\n\n"
                "Run `synapse config --help` for details."
            )

        kwargs: dict = {
            "model": chosen_model,
            "messages": list(messages),
            "temperature": temperature,
        }
        if top_p is not None:
            kwargs["top_p"] = top_p
        if seed is not None:
            kwargs["seed"] = seed
        if response_format is not None:
            kwargs["response_format"] = response_format

        try:
            response = self.client.chat.completions.create(**kwargs)
        except LLMConfigurationError:
            raise
        except Exception as exc:
            # Never surface credentials from a provider exception.
            raise LLMProviderError(self._safe_error(exc)) from None

        return CompletionResult(
            text=response.choices[0].message.content,
            usage=_extract_usage(response),
            provider=self.name,
            model=chosen_model,
            stage=stage,
        )

    # -- helpers ------------------------------------------------------------

    def _safe_error(self, exc: Exception) -> str:
        detail = str(exc)
        if self._api_key:
            detail = detail.replace(self._api_key, "***")
        message = f"LLM request failed ({type(exc).__name__})"
        if detail:
            message += f": {detail}"
        return message
