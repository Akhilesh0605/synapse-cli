"""Token-usage metadata for LLM completions.

Providers that expose usage metadata return it through
:meth:`~synapsecli.llm.providers.base.LLMProvider.complete_with_usage`.
Providers that do not expose it return ``usage=None`` — usage is never
estimated from character counts.

``complete_with_usage`` (the helper) keeps backward compatibility with
duck-typed providers that only implement ``complete()``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional, Sequence


@dataclass(frozen=True)
class TokenUsage:
    """Provider-reported token usage. Any field may be unavailable (None)."""

    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None

    def as_dict(self) -> dict:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }


@dataclass(frozen=True)
class CompletionResult:
    """Generated text plus optional, provider-reported metadata."""

    text: str
    usage: Optional[TokenUsage] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    stage: Optional[str] = None


def complete_with_usage(
    provider: Any,
    messages: Sequence[dict],
    *,
    stage: Optional[str] = None,
    **kwargs: Any,
) -> CompletionResult:
    """Call ``provider`` and return text + usage when the provider supports it.

    Falls back to ``provider.complete()`` for duck-typed providers that do not
    implement ``complete_with_usage`` (usage is then ``None``).
    """
    method = getattr(provider, "complete_with_usage", None)
    if callable(method):
        return method(messages, stage=stage, **kwargs)

    text = provider.complete(messages, **kwargs)
    return CompletionResult(
        text=text,
        usage=None,
        provider=getattr(provider, "name", None),
        model=kwargs.get("model"),
        stage=stage,
    )
