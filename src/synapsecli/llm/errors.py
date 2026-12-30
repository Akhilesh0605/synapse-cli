"""Error types for the provider-agnostic LLM layer.

These are intentionally free of any provider SDK imports so the package can
be imported without credentials or third-party clients installed.
"""


class LLMError(RuntimeError):
    """Base class for all LLM-layer errors."""


class LLMConfigurationError(LLMError):
    """Raised when LLM configuration is missing or invalid.

    Messages must be actionable and must never contain credential values.
    """


class LLMProviderError(LLMError):
    """Raised when a provider request fails at runtime.

    Messages must be redacted of credential values.
    """
