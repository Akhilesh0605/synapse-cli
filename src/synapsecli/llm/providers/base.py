"""Provider interface for the LLM layer.

Core SynapseCLI code depends only on :class:`LLMProvider`; concrete
provider implementations (currently the generic OpenAI-compatible client)
live alongside this module and are selected by configuration.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional, Sequence

from synapsecli.llm.usage import CompletionResult


class LLMProvider(ABC):
    """Minimal chat-completion interface used by SynapseCLI.

    Implementations translate an OpenAI-style ``messages`` list into a
    provider request and return the assistant message content as a string.
    """

    name: str = "provider"

    @abstractmethod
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
        """Return the assistant content for ``messages``.

        Raises:
            LLMConfigurationError: if required configuration (key/model) is missing.
            LLMProviderError: if the provider request fails.
        """
        raise NotImplementedError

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
        """Return the completion plus provider usage when available.

        The default implementation preserves compatibility with providers
        that only implement :meth:`complete`; usage is reported as ``None``
        rather than estimated.
        """
        text = self.complete(
            messages,
            model=model,
            temperature=temperature,
            top_p=top_p,
            seed=seed,
            response_format=response_format,
        )
        return CompletionResult(
            text=text,
            usage=None,
            provider=getattr(self, "name", None),
            model=model,
            stage=stage,
        )

    def close(self) -> None:
        """Release provider resources (default: nothing to release).

        Implementations that own an HTTP client should override this.
        Calling it must be safe more than once.
        """
        return None
