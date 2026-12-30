"""Shell synthesis layer.

Translates a structured intent into a single shell command using the
provider-agnostic LLM interface.  No provider SDK is imported here.
"""

import json
import logging
from typing import Mapping, Optional

from pydantic import ValidationError

from synapsecli.schemas.intent_schema import IntentSchema
from synapsecli.schemas.command_schema import ShellCommandSchema
from synapsecli.llm.errors import LLMConfigurationError
from synapsecli.llm.llm_config import LLMConfig
from synapsecli.llm.provider_factory import get_default_provider
from synapsecli.llm.providers.base import LLMProvider
from synapsecli.llm.usage import complete_with_usage
from synapsecli.llm.shell_prompt import SHELL_SYSTEM_PROMPT
from synapsecli.utils.os_detect import detect_os_context
from synapsecli.utils.json_utils import strip_json_fences

logger = logging.getLogger(__name__)


def _active_provider(
    provider: Optional[LLMProvider],
    config: Optional[LLMConfig],
    env: Optional[Mapping[str, str]],
):
    if provider is not None:
        return provider, config
    if config is None:
        config = LLMConfig.from_env(env)
    return get_default_provider(config, env), config


def _model_for(config: Optional[LLMConfig], env) -> Optional[str]:
    if config is None:
        return None
    return config.resolve_shell_model(env)


def generate_shell_command(
    intent:        IntentSchema,
    retry_attempt: int           = 0,
    stderr:        Optional[str] = None,
    exit_code:     Optional[int] = None,
    *,
    provider:      Optional[LLMProvider] = None,
    config:        Optional[LLMConfig] = None,
    env:           Optional[Mapping[str, str]] = None,
) -> Optional[ShellCommandSchema]:

    active, cfg = _active_provider(provider, config, env)

    os_context = detect_os_context()

    # Build runtime prompt
    lines = [
        f"[OS: {os_context}]",
        f"[INTENT: {intent.model_dump_json()}]",
    ]
    if retry_attempt > 0 and stderr:
        lines.append(
            f'[RETRY: attempt={retry_attempt}, stderr="{stderr}", exit_code={exit_code}]'
        )
    runtime_prompt = "\n".join(lines)

    # LLM call.  Configuration errors must surface to the caller; runtime
    # provider failures keep the historical "return None" behavior.
    try:
        raw_output = complete_with_usage(
            active,
            messages=[
                {"role": "system", "content": SHELL_SYSTEM_PROMPT},
                {"role": "user", "content": runtime_prompt},
            ],
            model=_model_for(cfg, env),
            temperature=0.1,
            seed=42,
            top_p=0.9,
            stage="shell",
        ).text
    except LLMConfigurationError:
        raise
    except Exception as e:
        logger.error("Shell synthesis request failed: %s", e)
        return None

    # Parse
    try:
        parsed = json.loads(strip_json_fences(raw_output))
    except json.JSONDecodeError as e:
        logger.warning("JSON parse failed: %s | raw: %s", e, raw_output)
        return None

    # Null command = LLM flagged it unsafe
    if parsed.get("command") is None:
        logger.warning("LLM returned null command — %s", parsed.get("explanation"))
        return None

    # Schema validation
    try:
        if "shell_type" in parsed:
            parsed["shell_type"] = parsed["shell_type"].lower()

        if "expected_risk" in parsed:
            parsed["expected_risk"] = parsed["expected_risk"].upper()

        if "confidence" in parsed:
            parsed["confidence"] = parsed["confidence"].upper()
        return ShellCommandSchema(**parsed)
    except ValidationError as e:
        logger.warning("Schema validation failed: %s", e)
        return None
