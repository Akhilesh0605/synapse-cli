"""Intent intelligence layer.

The LLM's only job here is to produce a structured JSON intent.  This module
depends on the provider-agnostic :class:`~synapsecli.llm.providers.base.LLMProvider`
rather than on any concrete SDK.
"""

import json
from typing import Mapping, Optional

from pydantic import ValidationError

from synapsecli.schemas.intent_schema import IntentSchema
from synapsecli.llm.llm_config import LLMConfig
from synapsecli.llm.provider_factory import get_default_provider
from synapsecli.llm.providers.base import LLMProvider
from synapsecli.llm.usage import complete_with_usage
from synapsecli.utils.json_utils import extract_json_object
from synapsecli.utils.os_detect import detect_os_context
from synapsecli.llm.intent_prompt import INTENT_SYSTEM_PROMPT


def _active_provider(
    provider: Optional[LLMProvider],
    config: Optional[LLMConfig],
    env: Optional[Mapping[str, str]],
):
    """Return ``(provider, config)``.

    ``config`` is ``None`` only when the caller injected a provider without
    configuration, in which case the provider's own default model is used.
    """
    if provider is not None:
        return provider, config
    if config is None:
        config = LLMConfig.from_env(env)
    return get_default_provider(config, env), config


def _model_for(config: Optional[LLMConfig], env, resolver_name: str) -> Optional[str]:
    if config is None:
        return None
    return getattr(config, resolver_name)(env)


def generate_ai_response(
    user_query: str,
    *,
    provider: Optional[LLMProvider] = None,
    config: Optional[LLMConfig] = None,
    env: Optional[Mapping[str, str]] = None,
) -> str:
    active, cfg = _active_provider(provider, config, env)

    return complete_with_usage(
        active,
        messages=[
            {
                "role": "system",
                "content": "You are a helpful assistant. Answer clearly and concisely.",
            },
            {"role": "user", "content": user_query},
        ],
        model=_model_for(cfg, env, "resolve_intent_model"),
        temperature=0.7,
        seed=42,
        stage="ai",
    ).text


def generate_command(
    user_query: str,
    *,
    provider: Optional[LLMProvider] = None,
    config: Optional[LLMConfig] = None,
    env: Optional[Mapping[str, str]] = None,
):
    active, cfg = _active_provider(provider, config, env)

    runtime_prompt = f"[OS: {detect_os_context()}]\n{user_query}"

    content = complete_with_usage(
        active,
        messages=[
            {"role": "system", "content": INTENT_SYSTEM_PROMPT},
            {"role": "user", "content": runtime_prompt},
        ],
        model=_model_for(cfg, env, "resolve_intent_model"),
        temperature=0.7,
        seed=42,
        response_format={"type": "json_object"},
        stage="intent",
    ).text

    parsed = None
    try:
        parsed = extract_json_object(content)
        return IntentSchema(**parsed)
    except (json.JSONDecodeError, ValueError) as e:
        print(f"JSON decode error/ValueError: {e}\nContent: {content}")
        return None
    except ValidationError as e:
        print(f"Validation error: {e}")
        print(f"Raw parsed output was:", parsed)
        return None
