"""Provider-agnostic LLM layer for SynapseCLI.

Importing this package must never require credentials or construct a
network client.  Providers are built lazily when an actual LLM operation is
performed.
"""

from synapsecli.llm.errors import LLMConfigurationError, LLMError, LLMProviderError
from synapsecli.llm.llm_config import (
    DEFAULT_PROVIDER,
    PROVIDER_PRESETS,
    LLMConfig,
    ProviderPreset,
    available_providers,
    get_preset,
)
from synapsecli.llm.provider_factory import (
    create_provider,
    get_default_provider,
    reset_default_provider,
    set_default_provider,
)
from synapsecli.llm.providers.base import LLMProvider
from synapsecli.llm.providers.openai_compatible import OpenAICompatibleProvider

__all__ = [
    "LLMError",
    "LLMConfigurationError",
    "LLMProviderError",
    "LLMConfig",
    "ProviderPreset",
    "PROVIDER_PRESETS",
    "DEFAULT_PROVIDER",
    "available_providers",
    "get_preset",
    "LLMProvider",
    "OpenAICompatibleProvider",
    "create_provider",
    "get_default_provider",
    "set_default_provider",
    "reset_default_provider",
]
