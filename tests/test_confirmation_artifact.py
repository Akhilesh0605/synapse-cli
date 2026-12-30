"""Confirmation artifact reuse tests — hermetic.

Proves that approving a confirmation executes the *exact* validated artifact
that was shown, without re-running the intent or shell-synthesis LLMs, while
static/semantic/execution-policy validation and retry behavior are preserved.

Every external boundary is stubbed: LLMs, executor, persistence, memory.
No network, no database, no shell.
"""

import copy
import uuid
from datetime import datetime

import pytest
from typer.testing import CliRunner

from synapsecli.cli import main as cli_main
from synapsecli.core import orchestrator
from synapsecli.core.orchestrator import execute_confirmed, process_query
from synapsecli.schemas.command_schema import ShellCommandSchema
from synapsecli.schemas.execution_schema import ExecutionResult
from synapsecli.schemas.intent_schema import IntentSchema

pytestmark = pytest.mark.integration

runner = CliRunner()


# ---------------------------------------------------------------------------
# Test doubles
# ---------------------------------------------------------------------------

class RecordingExecutor:
    calls = 0
    commands = []
    # Each entry: (success, stderr, return_code); empty -> success.
    next_results = []

    @classmethod
    def execute(cls, schema, policy):
        cls.calls += 1
        cls.commands.append(schema.command)
        success, stderr, rc = (
            cls.next_results.pop(0) if cls.next_results else (True, "", 0)
        )
        return ExecutionResult(
            request_id=str(uuid.uuid4()),
            success=success,
            stdout="ok" if success else "",
            stderr=stderr,
            return_code=rc,
            execution_time_ms=1,
            timed_out=False,
            killed=False,
            command=schema.command,
            shell_type=schema.shell_type,
            retry_attempt=schema.retry_attempt,
            started_at=datetime.now(),
            completed_at=datetime.now(),
            error_message=None if success else stderr,
        )


class LLMStub:
    """Deterministic LLM boundary that can change output on a second call."""

    def __init__(self, intents, commands):
        self._intents = list(intents)
        self._commands = list(commands)
        self.intent_calls = 0
        self.shell_calls = 0
        self.shell_records = []

    def generate_command(self, query):
        idx = min(self.intent_calls, len(self._intents) - 1)
        self.intent_calls += 1
        return self._intents[idx]

    def generate_shell_command(self, intent, retry_attempt=0, stderr=None, exit_code=None):
        idx = min(self.shell_calls, len(self._commands) - 1)
        self.shell_calls += 1
        self.shell_records.append(
            {"retry_attempt": retry_attempt, "stderr": stderr, "exit_code": exit_code}
        )
        return self._commands[idx]


@pytest.fixture(autouse=True)
def _reset_state():
    RecordingExecutor.calls = 0
    RecordingExecutor.commands = []
    RecordingExecutor.next_results = []
    yield
    RecordingExecutor.calls = 0
    RecordingExecutor.commands = []
    RecordingExecutor.next_results = []


def _intent(**overrides):
    data = dict(
        action_type="system_command",
        intent="show_username",
        capability="runtime.info",
        requires_shell=True,
        shell_type="powershell",
        parameters={},
        risk_level="LOW",
        confidence="HIGH",
        explanation="Hermetic confirmation test intent.",
    )
    data.update(overrides)
    return IntentSchema(**data)


def _command(**overrides):
    data = dict(
        shell_type="powershell",
        command="whoami",
        explanation="Hermetic confirmation test command.",
        expected_risk="LOW",
        requires_confirmation=False,
        requires_sudo=False,
        confidence="HIGH",
        retry_attempt=0,
        error_context=None,
    )
    data.update(overrides)
    return ShellCommandSchema(**data)


def _install(monkeypatch, llm):
    monkeypatch.setattr(orchestrator, "generate_command", llm.generate_command)
    monkeypatch.setattr(orchestrator, "generate_shell_command", llm.generate_shell_command)
    monkeypatch.setattr(orchestrator, "get_memory_context", lambda: None)
    monkeypatch.setattr(orchestrator, "detect_os_context", lambda: "windows")
    monkeypatch.setattr(orchestrator, "CommandExecutor", RecordingExecutor)
    monkeypatch.setattr(orchestrator, "SandboxExecutor", RecordingExecutor)
    monkeypatch.setattr(
        orchestrator,
        "save_command_history",
        lambda response: response.get("request_id", "test-request"),
    )
    monkeypatch.setattr(orchestrator, "update_memory", lambda **kwargs: None)


def _confirming_llm(command_a=None, command_b=None):
    return LLMStub(
        [_intent(risk_level="LOW")],
        [
            command_a
            or _command(command="whoami", expected_risk="MEDIUM", requires_confirmation=True),
            command_b
            or _command(command="python --version", expected_risk="LOW", requires_confirmation=False),
        ],
    )


# ---------------------------------------------------------------------------
# ALLOW / BLOCK / CONFIRM-NO
# ---------------------------------------------------------------------------

def test_allow_executes_without_confirmation(monkeypatch):
    _install(monkeypatch, LLMStub([_intent(risk_level="LOW")], [_command(expected_risk="LOW")]))

    result = process_query("whoami")

    assert result["status"] == "success"
    assert RecordingExecutor.calls == 1
    assert "pending" not in result


def test_block_never_executes(monkeypatch):
    llm = LLMStub(
        [_intent(intent="format_drive", capability="filesystem.write", risk_level="HIGH")],
        [_command()],
    )
    _install(monkeypatch, llm)

    result = process_query("format the drive")

    assert result["status"] == "blocked"
    assert RecordingExecutor.calls == 0
    assert llm.shell_calls == 0


def test_confirm_no_does_not_execute(monkeypatch):
    _install(monkeypatch, _confirming_llm())

    result = process_query("whoami")

    assert result["status"] == "require_confirmation"
    assert result["pending"] == {"kind": "command"}
    # User declines: nothing is resumed/executed.
    assert RecordingExecutor.calls == 0


# ---------------------------------------------------------------------------
# Acceptance: approval executes the exact original artifact, no re-generation
# ---------------------------------------------------------------------------

def test_confirm_yes_executes_original_artifact(monkeypatch):
    command_a = _command(command="whoami", expected_risk="MEDIUM", requires_confirmation=True)
    command_b = _command(command="python --version", expected_risk="LOW")
    llm = LLMStub([_intent(risk_level="LOW")], [command_a, command_b])
    _install(monkeypatch, llm)

    pending = process_query("whoami")

    assert pending["status"] == "require_confirmation"
    assert pending["command"]["command"] == "whoami"
    assert llm.intent_calls == 1
    assert llm.shell_calls == 1

    executed = execute_confirmed(pending)

    assert executed["status"] == "success"
    assert RecordingExecutor.calls == 1
    # COMMAND_A executed; COMMAND_B was neither generated nor executed.
    assert RecordingExecutor.commands == ["whoami"]
    assert llm.intent_calls == 1
    assert llm.shell_calls == 1

    # The original validation audit is preserved without duplicate stages.
    stage_names = [s["stage_name"] for s in executed["trace"]["stages"]]
    assert stage_names == [
        "intent_generation",
        "policy_evaluation",
        "shell_generation",
        "command_validation",
        "semantic_validation",
        "execution_policy",
        "execution",
    ]


def test_policy_level_confirmation_carries_command_artifact(monkeypatch):
    # A MEDIUM-risk intent triggers a policy-level REQUIRE_CONFIRMATION.  The
    # command is still synthesized/validated first and carried as the artifact.
    llm = LLMStub(
        [_intent(risk_level="MEDIUM")],
        [_command(command="whoami", expected_risk="LOW")],
    )
    _install(monkeypatch, llm)

    pending = process_query("whoami")

    assert pending["status"] == "require_confirmation"
    assert pending["command"]["command"] == "whoami"
    assert pending["pending"] == {"kind": "command"}

    executed = execute_confirmed(pending)

    assert executed["status"] == "success"
    assert RecordingExecutor.commands == ["whoami"]
    assert llm.shell_calls == 1


def test_second_generation_would_differ_but_is_never_used(monkeypatch):
    # Even if a second shell generation WOULD return a different command, the
    # approved artifact is still the original one.
    llm = _confirming_llm()
    _install(monkeypatch, llm)

    pending = process_query("whoami")
    approved = pending["command"]["command"]

    execute_confirmed(pending)

    assert approved == "whoami"
    assert RecordingExecutor.commands == ["whoami"]
    assert llm.shell_calls == 1  # no second generation happened


def test_confirmation_does_not_rerun_intent_llm(monkeypatch):
    llm = _confirming_llm()
    _install(monkeypatch, llm)

    pending = process_query("whoami")
    execute_confirmed(pending)

    assert llm.intent_calls == 1


# ---------------------------------------------------------------------------
# Validation still protects the approved artifact
# ---------------------------------------------------------------------------

def test_confirmed_run_revalidates_static(monkeypatch):
    _install(monkeypatch, _confirming_llm())

    pending = process_query("whoami")
    tampered = copy.deepcopy(pending)
    tampered["command"]["command"] = "rm -rf /"
    tampered["command"]["shell_type"] = "bash"

    result = execute_confirmed(tampered)

    assert result["status"] == "blocked"
    assert RecordingExecutor.calls == 0


def test_confirmed_run_revalidates_semantic(monkeypatch):
    _install(monkeypatch, _confirming_llm())

    pending = process_query("whoami")
    tampered = copy.deepcopy(pending)
    # vcs.read command against a runtime.info intent -> capability mismatch.
    tampered["command"]["command"] = "git status"

    result = execute_confirmed(tampered)

    assert result["status"] == "blocked"
    assert RecordingExecutor.calls == 0


def test_confirmed_run_revalidates_execution_policy(monkeypatch):
    _install(monkeypatch, _confirming_llm())

    pending = process_query("whoami")
    tampered = copy.deepcopy(pending)
    # runtime.write is emitted by RuntimeAnalyzer but has no capability policy.
    tampered["intent"]["capability"] = "runtime.write"
    tampered["command"]["command"] = "Set-Item Env:FOO bar"
    tampered["command"]["expected_risk"] = "LOW"

    result = execute_confirmed(tampered)

    assert result["status"] == "blocked"
    assert "Unknown capability" in result["reason"]
    assert RecordingExecutor.calls == 0


# ---------------------------------------------------------------------------
# Retry behavior is preserved
# ---------------------------------------------------------------------------

def test_confirmed_run_retry_generates_new_command_with_context(monkeypatch):
    command_a = _command(command="whoami", expected_risk="MEDIUM", requires_confirmation=True)
    command_b = _command(command="python --version", expected_risk="LOW")
    llm = LLMStub([_intent(risk_level="LOW")], [command_a, command_b])
    _install(monkeypatch, llm)
    RecordingExecutor.next_results = [(False, "command not found", 127), (True, "", 0)]

    pending = process_query("whoami")
    assert pending["status"] == "require_confirmation"

    executed = execute_confirmed(pending)

    assert executed["status"] == "success"
    assert RecordingExecutor.commands == ["whoami", "python --version"]
    # A retry synthesis happened, with retry context.
    assert llm.shell_calls == 2
    retry_record = llm.shell_records[-1]
    assert retry_record["retry_attempt"] == 1
    assert retry_record["stderr"] == "command not found"
    assert retry_record["exit_code"] == 127


# ---------------------------------------------------------------------------
# CLI wiring: approval calls execute_confirmed, rejection does not
# ---------------------------------------------------------------------------

def _fake_pending():
    return {
        "status": "require_confirmation",
        "intent": {"intent": "open_application", "risk_level": "MEDIUM"},
        "command": {"command": "calc.exe"},
        "reason": "Confirmation required.",
        "trace": {"stages": []},
    }


def _fake_success():
    return {
        "status": "success",
        "intent": {"intent": "open_application"},
        "command": {"command": "calc.exe"},
        "execution": {"stdout": "", "execution_time_ms": 1},
        "trace": {"stages": []},
    }


def test_cli_confirmation_yes_uses_execute_confirmed(monkeypatch):
    calls = {"process": 0, "resume": 0}

    def _process(query, force_confirm=False):
        calls["process"] += 1
        return _fake_pending()

    def _resume(pending_response):
        calls["resume"] += 1
        assert pending_response["command"]["command"] == "calc.exe"
        return _fake_success()

    monkeypatch.setattr(cli_main, "create_tables", lambda: None)
    monkeypatch.setattr(cli_main, "process_query", _process)
    monkeypatch.setattr(cli_main, "execute_confirmed", _resume)
    monkeypatch.setattr(cli_main.Confirm, "ask", lambda *a, **k: True)

    result = runner.invoke(cli_main.app, ["run", "calc"])

    assert result.exit_code == 0
    assert calls == {"process": 1, "resume": 1}


def test_cli_confirmation_no_does_not_resume(monkeypatch):
    calls = {"process": 0, "resume": 0}

    def _process(query, force_confirm=False):
        calls["process"] += 1
        return _fake_pending()

    def _resume(pending_response):
        calls["resume"] += 1
        return _fake_success()

    monkeypatch.setattr(cli_main, "create_tables", lambda: None)
    monkeypatch.setattr(cli_main, "process_query", _process)
    monkeypatch.setattr(cli_main, "execute_confirmed", _resume)
    monkeypatch.setattr(cli_main.Confirm, "ask", lambda *a, **k: False)

    result = runner.invoke(cli_main.app, ["run", "calc"])

    assert result.exit_code == 0
    assert calls == {"process": 1, "resume": 0}
