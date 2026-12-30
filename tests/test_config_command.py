"""Provider configuration UX tests — hermetic.

No network, no shell.  Verifies the ``synapse config`` command and the argv
dispatcher, and that credentials are never printed.
"""

import pytest
from typer.testing import CliRunner

from synapsecli.cli.main import _normalize_argv, app

runner = CliRunner()
FAKE_KEY = "test-key-not-real"

ENV_VARS = [
    "SYNAPSECLI_PROVIDER",
    "SYNAPSECLI_API_KEY",
    "SYNAPSECLI_BASE_URL",
    "SYNAPSECLI_MODEL",
    "SYNAPSECLI_INTENT_MODEL",
    "SYNAPSECLI_SHELL_MODEL",
]


def _invoke(args):
    return runner.invoke(app, args)


def test_config_command_runs(monkeypatch):
    monkeypatch.setenv("SYNAPSECLI_PROVIDER", "groq")
    monkeypatch.setenv("SYNAPSECLI_API_KEY", FAKE_KEY)
    monkeypatch.setenv("SYNAPSECLI_MODEL", "test-model")

    result = _invoke(["config"])

    assert result.exit_code == 0
    assert "SynapseCLI LLM provider configuration" in result.output
    assert "SYNAPSECLI_PROVIDER" in result.output
    assert "test-model" in result.output


def test_config_command_never_prints_shared_api_key(monkeypatch):
    monkeypatch.setenv("SYNAPSECLI_PROVIDER", "groq")
    monkeypatch.setenv("SYNAPSECLI_API_KEY", FAKE_KEY)

    result = _invoke(["config"])

    assert result.exit_code == 0
    assert FAKE_KEY not in result.output
    assert "set (hidden)" in result.output


def test_config_command_never_prints_provider_specific_key(monkeypatch):
    monkeypatch.delenv("SYNAPSECLI_API_KEY", raising=False)
    monkeypatch.setenv("SYNAPSECLI_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY_2", FAKE_KEY)

    result = _invoke(["config"])

    assert result.exit_code == 0
    assert FAKE_KEY not in result.output


def test_config_help_mentions_environment_variables():
    result = _invoke(["config", "--help"])

    assert result.exit_code == 0
    for name in ENV_VARS:
        assert name in result.output


def test_config_command_reports_unknown_provider(monkeypatch):
    monkeypatch.setenv("SYNAPSECLI_PROVIDER", "does-not-exist")

    result = _invoke(["config"])

    assert result.exit_code == 0
    assert "Unknown LLM provider" in result.output


def test_config_command_lists_presets(monkeypatch):
    monkeypatch.setenv("SYNAPSECLI_PROVIDER", "groq")
    monkeypatch.setenv("SYNAPSECLI_API_KEY", FAKE_KEY)

    result = _invoke(["config"])

    for name in ("groq", "openai", "openrouter", "google", "ollama", "custom"):
        assert name in result.output


def test_cli_reports_provider_error_without_traceback(monkeypatch):
    from synapsecli.cli import main as cli_main
    from synapsecli.llm.errors import LLMProviderError

    def _raise(*args, **kwargs):
        raise LLMProviderError("LLM request failed (auth): ***")

    monkeypatch.setattr(cli_main, "create_tables", lambda: None)
    monkeypatch.setattr(cli_main, "process_query", _raise)

    result = runner.invoke(cli_main.app, ["run", "whoami"])

    assert result.exit_code == 3
    assert "LLM request failed" in result.output
    assert "Traceback" not in result.output


@pytest.mark.parametrize(
    "argv, expected",
    [
        (["open calculator"], ["run", "open calculator"]),
        (["run", "open calculator"], ["run", "open calculator"]),
        (["config"], ["config"]),
        (["config", "--help"], ["config", "--help"]),
        (["--help"], ["--help"]),
        (["-h"], ["-h"]),
        (["-d", "query"], ["run", "-d", "query"]),
        ([], []),
    ],
)
def test_normalize_argv_defaults_to_run(argv, expected):
    assert _normalize_argv(argv) == expected
