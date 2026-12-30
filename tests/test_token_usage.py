"""Token-usage observability tests — hermetic.

Verifies that provider-reported usage is captured exactly, that unavailable
usage is reported as ``None`` (never estimated), and that duck-typed
providers without usage support keep working.
"""

import types

from synapsecli.llm.providers.openai_compatible import OpenAICompatibleProvider
from synapsecli.llm.usage import CompletionResult, TokenUsage, complete_with_usage


class _Completions:
    def __init__(self, response):
        self._response = response

    def create(self, **kwargs):
        return self._response


def _provider(response):
    client = types.SimpleNamespace(chat=types.SimpleNamespace(completions=_Completions(response)))
    return OpenAICompatibleProvider(
        base_url="https://example.invalid/v1", api_key="k", model="test-model", client=client
    )


def _response(content="ok", usage=None):
    message = types.SimpleNamespace(content=content)
    choice = types.SimpleNamespace(message=message)
    return types.SimpleNamespace(choices=[choice], usage=usage)


def test_provider_reported_usage_is_captured_exactly():
    usage = types.SimpleNamespace(prompt_tokens=11, completion_tokens=7, total_tokens=18)
    provider = _provider(_response("answer", usage))

    result = provider.complete_with_usage(
        [{"role": "user", "content": "hi"}], stage="intent"
    )

    assert result.text == "answer"
    assert result.usage == TokenUsage(prompt_tokens=11, completion_tokens=7, total_tokens=18)
    assert result.provider == provider.name
    assert result.stage == "intent"


def test_missing_usage_is_none_and_not_estimated():
    provider = _provider(_response("answer", usage=None))

    result = provider.complete_with_usage([{"role": "user", "content": "hi"}])

    assert result.usage is None


def test_partial_usage_keeps_unavailable_fields_null():
    usage = types.SimpleNamespace(total_tokens=9)
    provider = _provider(_response("answer", usage))

    result = provider.complete_with_usage([{"role": "user", "content": "hi"}])

    assert result.usage == TokenUsage(prompt_tokens=None, completion_tokens=None, total_tokens=9)


def test_complete_still_returns_plain_text():
    usage = types.SimpleNamespace(prompt_tokens=1, completion_tokens=1, total_tokens=2)
    provider = _provider(_response("plain", usage))

    assert provider.complete([{"role": "user", "content": "hi"}]) == "plain"


def test_duck_typed_provider_without_usage_support():
    class DuckProvider:
        name = "duck"

        def complete(self, messages, **kwargs):
            return "duck-text"

    result = complete_with_usage(
        DuckProvider(),
        [{"role": "user", "content": "hi"}],
        stage="shell",
        model="m",
    )

    assert result == CompletionResult(
        text="duck-text", usage=None, provider="duck", model="m", stage="shell"
    )


def test_usage_as_dict_has_explicit_nulls():
    usage = TokenUsage(prompt_tokens=3, completion_tokens=None, total_tokens=None)
    assert usage.as_dict() == {
        "prompt_tokens": 3,
        "completion_tokens": None,
        "total_tokens": None,
    }
