"""Provider lifecycle regression tests — hermetic.

These tests lock in the Phase 2 fix: the intent and shell stages must resolve
the *same* provider instance (and therefore the same HTTP client / connection
pool) for an equivalent configuration, while explicit injection, reset, and
cleanup keep working.

No network, no real API calls, no real credentials: ``openai.OpenAI`` is
replaced with a counting fake.
"""

import json
import threading
import time
import types

import openai
import pytest

from synapsecli.llm import provider_factory
from synapsecli.llm.client import generate_command
from synapsecli.llm.llm_config import LLMConfig
from synapsecli.llm.provider_factory import (
    close_all_providers,
    create_provider,
    get_default_provider,
    reset_default_provider,
    set_default_provider,
)
from synapsecli.llm.providers.openai_compatible import OpenAICompatibleProvider
from synapsecli.llm.shell_generator import generate_shell_command

FAKE_KEY = "phase2-test-key-not-real"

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


class CountingOpenAI:
    """Minimal stand-in for ``openai.OpenAI`` that records construction."""

    instances: list = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.calls = 0
        self.closed = False
        CountingOpenAI.instances.append(self)
        self.chat = types.SimpleNamespace(completions=self)

    def create(self, **kwargs):
        self.calls += 1
        system = kwargs["messages"][0]["content"]
        content = VALID_INTENT if "Intent Intelligence" in system else VALID_SHELL
        message = types.SimpleNamespace(content=content)
        return types.SimpleNamespace(choices=[types.SimpleNamespace(message=message)])

    def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def _isolate_provider_state():
    reset_default_provider()
    CountingOpenAI.instances = []
    yield
    reset_default_provider()
    CountingOpenAI.instances = []


@pytest.fixture()
def fake_openai(monkeypatch):
    monkeypatch.setattr(openai, "OpenAI", CountingOpenAI)
    return CountingOpenAI


def _cfg(**overrides) -> LLMConfig:
    data = {"provider": "groq", "api_key": FAKE_KEY}
    data.update(overrides)
    return LLMConfig(**data)


# ---------------------------------------------------------------------------
# Shared provider / client across the two stages
# ---------------------------------------------------------------------------

def test_two_stage_request_reuses_one_provider_and_one_client(fake_openai):
    cfg = _cfg()

    intent = generate_command("who am i", config=cfg, env={})
    shell = generate_shell_command(intent, config=cfg, env={})

    assert intent is not None
    assert shell is not None
    assert shell.command == "whoami"

    # One provider cached, one SDK client, used by both stages.
    assert len(provider_factory._provider_cache) == 1
    assert len(fake_openai.instances) == 1
    assert fake_openai.instances[0].calls == 2


def test_same_effective_configuration_returns_same_provider():
    first = get_default_provider(_cfg(), {})
    second = get_default_provider(_cfg(), {})

    assert first is second
    assert len(provider_factory._provider_cache) == 1


def test_provider_client_is_built_once_and_reused(fake_openai):
    provider = get_default_provider(_cfg(), {})

    client_a = provider.client
    client_b = provider.client

    assert client_a is client_b
    assert len(fake_openai.instances) == 1


# ---------------------------------------------------------------------------
# Explicit injection and isolation
# ---------------------------------------------------------------------------

def test_explicit_provider_injection_takes_precedence(monkeypatch):
    class InjectedProvider:
        name = "injected"

        def __init__(self):
            self.calls = 0

        def complete(self, messages, **kwargs):
            self.calls += 1
            return VALID_INTENT

    injected = InjectedProvider()

    def _fail(*args, **kwargs):
        raise AssertionError("factory must not be used when a provider is injected")

    monkeypatch.setattr(provider_factory, "_construct", _fail)

    intent = generate_command("who am i", provider=injected)

    assert intent is not None
    assert injected.calls == 1


def test_set_default_provider_wins_over_configuration():
    injected = object()
    set_default_provider(injected)

    assert get_default_provider(_cfg(), {}) is injected


@pytest.mark.parametrize(
    "other",
    [
        LLMConfig(provider="groq", api_key=FAKE_KEY, base_url="https://other.invalid/v1"),
        LLMConfig(provider="groq", api_key="a-different-key"),
        LLMConfig(provider="groq", api_key=FAKE_KEY, timeout=5.0),
        LLMConfig(provider="openai", api_key=FAKE_KEY),
        LLMConfig(provider="groq", api_key=FAKE_KEY, model="another-model"),
    ],
    ids=["base_url", "api_key", "timeout", "provider", "model"],
)
def test_different_configuration_does_not_share_a_provider(other):
    base = get_default_provider(_cfg(), {})
    changed = get_default_provider(other, {})

    assert changed is not base
    assert len(provider_factory._provider_cache) == 2


def test_create_provider_remains_fresh():
    first = create_provider(_cfg(), {})
    second = create_provider(_cfg(), {})

    assert first is not second


# ---------------------------------------------------------------------------
# Lifecycle: reset, close, cleanup
# ---------------------------------------------------------------------------

def test_reset_forgets_provider_and_builds_fresh(fake_openai):
    first = get_default_provider(_cfg(), {})
    _ = first.client

    reset_default_provider()
    second = get_default_provider(_cfg(), {})

    assert second is not first
    assert len(provider_factory._provider_cache) == 1
    assert len(fake_openai.instances) == 1  # second client is still lazy

    _ = second.client
    assert len(fake_openai.instances) == 2


def test_provider_close_closes_client_and_is_idempotent():
    client = CountingOpenAI()
    provider = OpenAICompatibleProvider(base_url="https://example.invalid/v1", client=client)

    provider.close()
    assert client.closed is True
    assert provider._client is None

    provider.close()  # must not raise


def test_close_all_providers_closes_cached_clients_and_clears_cache(fake_openai):
    provider = get_default_provider(_cfg(), {})
    _ = provider.client  # force client construction

    close_all_providers()

    assert fake_openai.instances[0].closed is True
    assert provider_factory._provider_cache == {}
    assert get_default_provider(_cfg(), {}) is not provider


def test_closed_provider_rebuilds_lazily(fake_openai):
    provider = get_default_provider(_cfg(), {})
    first_client = provider.client

    provider.close()
    second_client = provider.client

    assert second_client is not first_client
    assert len(fake_openai.instances) == 2


# ---------------------------------------------------------------------------
# Secret hygiene and thread safety
# ---------------------------------------------------------------------------

def test_cache_keys_never_contain_the_api_key():
    get_default_provider(_cfg(), {})

    rendered = repr(provider_factory._provider_cache.keys())

    assert FAKE_KEY not in rendered
    assert provider_factory._provider_cache


def test_concurrent_creation_builds_exactly_one_provider(monkeypatch):
    real_construct = provider_factory._construct
    constructed = []

    def slow_construct(resolved):
        constructed.append(1)
        time.sleep(0.01)  # widen the race window
        return real_construct(resolved)

    monkeypatch.setattr(provider_factory, "_construct", slow_construct)
    cfg = _cfg()
    results = []

    def worker():
        results.append(get_default_provider(cfg, {}))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(constructed) == 1
    assert len({id(result) for result in results}) == 1
