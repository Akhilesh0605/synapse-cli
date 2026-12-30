"""Provider-agnostic LLM layer tests — hermetic.

No network, no real API calls, no real credentials.  All provider SDKs are
either never imported or replaced with fakes.
"""

import json
import sys
import types

import pytest

from synapsecli.llm.client import generate_command
from synapsecli.llm.errors import LLMConfigurationError, LLMProviderError
from synapsecli.llm.llm_config import (
    DEFAULT_PROVIDER,
    LLMConfig,
    available_providers,
    get_preset,
)
from synapsecli.llm.provider_factory import (
    create_provider,
    get_default_provider,
    reset_default_provider,
    set_default_provider,
)
from synapsecli.llm.providers.openai_compatible import OpenAICompatibleProvider
from synapsecli.llm.shell_generator import generate_shell_command
from synapsecli.schemas.intent_schema import IntentSchema

FAKE_KEY = "test-key-not-real"

VALID_INTENT = json.dumps(
    {
        "action_type": "system_command",
        "intent": "show_username",
        "capability": "runtime.info",
        "requires_shell": True,
        "shell_type": "powershell",
        "parameters": {},
        "risk_level": "LOW",
        "confidence": "HIGH",
        "explanation": "User wants the current username.",
    }
)

VALID_SHELL = json.dumps(
    {
        "shell_type": "powershell",
        "command": "whoami",
        "explanation": "Shows the current user.",
        "expected_risk": "LOW",
        "requires_confirmation": False,
        "requires_sudo": False,
        "confidence": "HIGH",
        "retry_attempt": 0,
        "error_context": None,
    }
)


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class _Completions:
    def __init__(self, recorder, response=None, error=None):
        self._recorder = recorder
        self._response = response
        self._error = error

    def create(self, **kwargs):
        self._recorder.update(kwargs)
        if self._error is not None:
            raise self._error
        return self._response


class _Chat:
    def __init__(self, completions):
        self.completions = completions


class FakeClient:
    def __init__(self, content="{}", error=None):
        self.recorder = {}
        message = types.SimpleNamespace(content=content)
        choice = types.SimpleNamespace(message=message)
        response = types.SimpleNamespace(choices=[choice])
        self.chat = _Chat(_Completions(self.recorder, response, error))


class FakeProvider:
    name = "fake"

    def __init__(self, content):
        self.content = content
        self.calls = []

    def complete(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        return self.content


def _intent() -> IntentSchema:
    return IntentSchema(
        action_type="system_command",
        intent="show_username",
        capability="runtime.info",
        requires_shell=True,
        shell_type="powershell",
        parameters={},
        risk_level="LOW",
        confidence="HIGH",
        explanation="User wants the current username.",
    )


@pytest.fixture(autouse=True)
def _reset_provider():
    reset_default_provider()
    yield
    reset_default_provider()


# ---------------------------------------------------------------------------
# Provider registry / presets
# ---------------------------------------------------------------------------

def test_default_provider_is_groq():
    assert DEFAULT_PROVIDER == "groq"
    assert LLMConfig().provider_name({}) == "groq"


def test_all_expected_presets_present():
    assert set(available_providers()) == {
        "groq",
        "openai",
        "openrouter",
        "together",
        "fireworks",
        "mistral",
        "google",
        "ollama",
        "custom",
    }


def test_groq_preset_metadata():
    preset = get_preset("groq")
    assert preset.base_url == "https://api.groq.com/openai/v1"
    assert "GROQ_API_KEY_2" in preset.api_key_env_vars
    assert "GROQ_API_KEY" in preset.api_key_env_vars
    assert preset.default_model


def test_google_preset_uses_openai_compatible_endpoint():
    assert "openai" in get_preset("google").base_url


def test_ollama_preset_requires_no_api_key():
    assert get_preset("ollama").requires_api_key is False


def test_unknown_provider_raises_actionable_error():
    with pytest.raises(LLMConfigurationError) as exc:
        get_preset("does-not-exist")
    assert "Unknown LLM provider" in str(exc.value)
    assert "groq" in str(exc.value)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def test_config_from_env_reads_shared_variables():
    cfg = LLMConfig.from_env(
        {
            "SYNAPSECLI_PROVIDER": "openai",
            "SYNAPSECLI_API_KEY": FAKE_KEY,
            "SYNAPSECLI_BASE_URL": "https://example.invalid/v1",
            "SYNAPSECLI_MODEL": "m1",
            "SYNAPSECLI_INTENT_MODEL": "m2",
            "SYNAPSECLI_SHELL_MODEL": "m3",
        }
    )
    assert cfg.provider == "openai"
    assert cfg.resolve_api_key({}) == FAKE_KEY
    assert cfg.resolve_base_url({}) == "https://example.invalid/v1"
    assert cfg.resolve_model({}) == "m1"
    assert cfg.resolve_intent_model({}) == "m2"
    assert cfg.resolve_shell_model({}) == "m3"


def test_api_key_is_not_in_repr():
    assert FAKE_KEY not in repr(LLMConfig(provider="groq", api_key=FAKE_KEY))


def test_explicit_api_key_beats_environment():
    cfg = LLMConfig(provider="openai", api_key="explicit-key")
    env = {"SYNAPSECLI_API_KEY": "env-key", "OPENAI_API_KEY": "provider-key"}
    assert cfg.resolve_api_key(env) == "explicit-key"


def test_shared_api_key_beats_provider_specific():
    cfg = LLMConfig(provider="groq")
    env = {"SYNAPSECLI_API_KEY": "shared", "GROQ_API_KEY_2": "specific"}
    assert cfg.resolve_api_key(env) == "shared"


def test_provider_specific_key_used_when_no_shared_key():
    assert LLMConfig(provider="groq").resolve_api_key({"GROQ_API_KEY_2": "specific"}) == "specific"


def test_provider_specific_fallback_key():
    assert LLMConfig(provider="groq").resolve_api_key({"GROQ_API_KEY": "fallback"}) == "fallback"


def test_provider_does_not_reuse_another_providers_key():
    with pytest.raises(LLMConfigurationError):
        create_provider(
            LLMConfig(provider="openai"),
            env={"GROQ_API_KEY_2": FAKE_KEY},
        )


def test_explicit_base_url_beats_environment():
    cfg = LLMConfig(provider="groq", base_url="https://explicit/v1")
    env = {"SYNAPSECLI_BASE_URL": "https://shared/v1", "GROQ_BASE_URL": "https://provider/v1"}
    assert cfg.resolve_base_url(env) == "https://explicit/v1"


def test_shared_base_url_beats_provider_specific():
    cfg = LLMConfig(provider="groq")
    env = {"SYNAPSECLI_BASE_URL": "https://shared/v1", "GROQ_BASE_URL": "https://provider/v1"}
    assert cfg.resolve_base_url(env) == "https://shared/v1"


def test_provider_specific_base_url_beats_preset():
    cfg = LLMConfig(provider="groq")
    assert cfg.resolve_base_url({"GROQ_BASE_URL": "https://provider/v1"}) == "https://provider/v1"


def test_preset_base_url_used_by_default():
    assert LLMConfig(provider="groq").resolve_base_url({}) == "https://api.groq.com/openai/v1"


def test_model_resolution_precedence():
    assert (
        LLMConfig(provider="openai", model="explicit").resolve_model({"SYNAPSECLI_MODEL": "env"})
        == "explicit"
    )
    assert LLMConfig(provider="openai").resolve_model({"SYNAPSECLI_MODEL": "env"}) == "env"
    assert LLMConfig(provider="openai").resolve_model({}) == "gpt-4o-mini"


def test_intent_and_shell_models_inherit_general_model():
    cfg = LLMConfig(provider="openai", model="base")
    assert cfg.resolve_intent_model({}) == "base"
    assert cfg.resolve_shell_model({}) == "base"


def test_intent_and_shell_model_overrides():
    cfg = LLMConfig(provider="openai")
    env = {
        "SYNAPSECLI_MODEL": "base",
        "SYNAPSECLI_INTENT_MODEL": "intent-model",
        "SYNAPSECLI_SHELL_MODEL": "shell-model",
    }
    assert cfg.resolve_intent_model(env) == "intent-model"
    assert cfg.resolve_shell_model(env) == "shell-model"


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def test_create_provider_builds_openai_compatible_provider():
    provider = create_provider(LLMConfig(provider="groq", api_key=FAKE_KEY), env={})
    assert isinstance(provider, OpenAICompatibleProvider)
    assert provider.name == "groq"
    assert provider._base_url == "https://api.groq.com/openai/v1"
    assert provider._api_key == FAKE_KEY
    assert provider._model
    assert provider._client is None  # lazy — no client built


def test_custom_endpoint_configuration():
    provider = create_provider(
        LLMConfig(
            provider="custom",
            api_key=FAKE_KEY,
            base_url="https://example.invalid/v1",
            model="my-model",
        ),
        env={},
    )
    assert provider._base_url == "https://example.invalid/v1"
    assert provider._model == "my-model"


def test_custom_endpoint_requires_base_url():
    with pytest.raises(LLMConfigurationError):
        create_provider(LLMConfig(provider="custom", api_key=FAKE_KEY), env={})


def test_missing_api_key_raises_actionable_error():
    with pytest.raises(LLMConfigurationError) as exc:
        create_provider(LLMConfig(provider="groq"), env={})
    text = str(exc.value)
    assert "SYNAPSECLI_API_KEY" in text
    assert FAKE_KEY not in text


def test_unknown_provider_via_factory_raises():
    with pytest.raises(LLMConfigurationError):
        create_provider(LLMConfig(provider="mystery", api_key=FAKE_KEY), env={})


def test_ollama_provider_needs_no_api_key():
    provider = create_provider(LLMConfig(provider="ollama"), env={})
    assert provider._base_url.startswith("http://localhost")
    assert provider._requires_api_key is False


def test_create_provider_is_lazy_and_does_not_import_openai(monkeypatch):
    monkeypatch.delitem(sys.modules, "openai", raising=False)
    provider = create_provider(LLMConfig(provider="groq", api_key=FAKE_KEY), env={})
    assert "openai" not in sys.modules
    assert provider._client is None


def test_build_client_uses_openai_sdk_with_resolved_options(monkeypatch):
    captured = {}

    class _FakeOpenAI:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    fake_module = types.ModuleType("openai")
    fake_module.OpenAI = _FakeOpenAI
    monkeypatch.setitem(sys.modules, "openai", fake_module)

    provider = OpenAICompatibleProvider(
        base_url="https://example.invalid/v1",
        api_key=FAKE_KEY,
        model="m",
        timeout=12.0,
    )

    client = provider.client

    assert isinstance(client, _FakeOpenAI)
    assert captured["base_url"] == "https://example.invalid/v1"
    assert captured["api_key"] == FAKE_KEY
    assert captured["timeout"] == 12.0


# ---------------------------------------------------------------------------
# Provider.complete()
# ---------------------------------------------------------------------------

def test_complete_uses_injected_client_and_passes_options():
    client = FakeClient(content='{"ok": true}')
    provider = OpenAICompatibleProvider(
        base_url="https://example.invalid/v1",
        api_key=FAKE_KEY,
        model="m",
        client=client,
    )

    out = provider.complete(
        [{"role": "user", "content": "hi"}],
        temperature=0.5,
        top_p=0.9,
        seed=7,
        response_format={"type": "json_object"},
    )

    assert out == '{"ok": true}'
    assert client.recorder["model"] == "m"
    assert client.recorder["temperature"] == 0.5
    assert client.recorder["top_p"] == 0.9
    assert client.recorder["seed"] == 7
    assert client.recorder["response_format"] == {"type": "json_object"}


def test_complete_requires_api_key_when_required():
    provider = OpenAICompatibleProvider(
        base_url="https://example.invalid/v1",
        api_key=None,
        model="m",
        client=FakeClient(),
    )
    with pytest.raises(LLMConfigurationError):
        provider.complete([{"role": "user", "content": "hi"}])


def test_complete_requires_model():
    provider = OpenAICompatibleProvider(
        base_url="https://example.invalid/v1",
        api_key=FAKE_KEY,
        model=None,
        client=FakeClient(),
    )
    with pytest.raises(LLMConfigurationError):
        provider.complete([{"role": "user", "content": "hi"}])


def test_provider_errors_redact_api_key():
    client = FakeClient(error=RuntimeError(f"auth failed for {FAKE_KEY}"))
    provider = OpenAICompatibleProvider(
        base_url="https://example.invalid/v1",
        api_key=FAKE_KEY,
        model="m",
        client=client,
    )
    with pytest.raises(LLMProviderError) as exc:
        provider.complete([{"role": "user", "content": "hi"}])
    assert FAKE_KEY not in str(exc.value)
    assert "***" in str(exc.value)


# ---------------------------------------------------------------------------
# Intent / shell layers use the abstraction
# ---------------------------------------------------------------------------

def test_generate_command_uses_injected_provider():
    fake = FakeProvider(VALID_INTENT)
    config = LLMConfig(
        provider="custom",
        api_key=FAKE_KEY,
        base_url="https://example.invalid/v1",
        model="m",
    )

    result = generate_command("whoami", provider=fake, config=config)

    assert result is not None
    assert result.capability == "runtime.info"
    assert fake.calls
    assert fake.calls[0][1]["model"] == "m"
    assert fake.calls[0][1]["response_format"] == {"type": "json_object"}


def test_generate_command_invalid_json_returns_none():
    assert generate_command("whoami", provider=FakeProvider("not-json")) is None


def test_generate_command_missing_key_raises():
    with pytest.raises(LLMConfigurationError):
        generate_command("whoami", config=LLMConfig(provider="groq"), env={})


def test_generate_shell_command_uses_injected_provider():
    fake = FakeProvider(VALID_SHELL)
    config = LLMConfig(
        provider="custom",
        api_key=FAKE_KEY,
        base_url="https://example.invalid/v1",
        model="shell-m",
    )

    result = generate_shell_command(_intent(), provider=fake, config=config)

    assert result is not None
    assert result.command == "whoami"
    assert fake.calls[0][1]["model"] == "shell-m"


def test_generate_shell_command_missing_key_raises():
    with pytest.raises(LLMConfigurationError):
        generate_shell_command(_intent(), config=LLMConfig(provider="groq"), env={})


def test_default_provider_caching_and_injection():
    fake = FakeProvider(VALID_INTENT)
    set_default_provider(fake)
    assert get_default_provider() is fake


# ---------------------------------------------------------------------------
# Task 3: provider configuration contracts
# ---------------------------------------------------------------------------

def test_groq_configuration():
    provider = create_provider(
        LLMConfig(provider="groq", api_key=FAKE_KEY, model="test-model"), env={}
    )
    assert provider._base_url == "https://api.groq.com/openai/v1"
    assert provider._api_key == FAKE_KEY
    assert provider._model == "test-model"


def test_openrouter_configuration():
    provider = create_provider(
        LLMConfig(
            provider="openrouter",
            api_key=FAKE_KEY,
            model="openai/gpt-4o-mini",
        ),
        env={},
    )
    assert provider._base_url == "https://openrouter.ai/api/v1"
    assert provider._api_key == FAKE_KEY
    assert provider._model == "openai/gpt-4o-mini"


def test_openrouter_key_resolves_from_provider_specific_env():
    provider = create_provider(
        LLMConfig(provider="openrouter", model="m"),
        env={"OPENROUTER_API_KEY": FAKE_KEY},
    )
    assert provider._api_key == FAKE_KEY


def test_custom_endpoint_configuration_with_base_url_and_model():
    provider = create_provider(
        LLMConfig(
            provider="custom",
            base_url="https://example.test/v1",
            api_key=FAKE_KEY,
            model="test-model",
        ),
        env={},
    )
    assert provider._base_url == "https://example.test/v1"
    assert provider._api_key == FAKE_KEY
    assert provider._model == "test-model"


def test_missing_key_error_is_actionable_and_mentions_config():
    with pytest.raises(LLMConfigurationError) as exc:
        create_provider(LLMConfig(provider="groq"), env={})
    text = str(exc.value)
    assert "not configured" in text
    assert "SYNAPSECLI_API_KEY" in text
    assert "synapse config" in text
    assert FAKE_KEY not in text


def test_unknown_provider_error_mentions_config():
    with pytest.raises(LLMConfigurationError) as exc:
        create_provider(LLMConfig(provider="mystery", api_key=FAKE_KEY), env={})
    text = str(exc.value)
    assert "Unknown LLM provider" in text
    assert "synapse config" in text


def test_safe_summary_never_contains_key():
    cfg = LLMConfig(provider="groq", api_key=FAKE_KEY)
    summary = cfg.safe_summary({})
    assert summary["api_key"] == "set"
    assert FAKE_KEY not in repr(summary)


def test_safe_summary_reports_missing_key():
    cfg = LLMConfig(provider="groq")
    summary = cfg.safe_summary({})
    assert summary["api_key"] == "missing"
