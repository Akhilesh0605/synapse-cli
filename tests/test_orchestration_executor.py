"""Orchestrator contract tests — hermetic.

Every external boundary is stubbed:

* intent LLM      -> ``generate_command``
* shell LLM       -> ``generate_shell_command``
* executor        -> ``CommandExecutor`` / ``SandboxExecutor``
* persistence     -> ``save_command_history`` / ``update_memory``
* memory context  -> ``get_memory_context``

No network, no database, no shell.

The key safety contract under test (P0-6):

    execution policy requires_confirmation -> executor must NOT run
    policy/validation BLOCK                -> executor must NOT run
    allowed                                -> executor runs exactly once
"""

import uuid
from datetime import datetime

import pytest

from synapsecli.core import orchestrator
from synapsecli.core.orchestrator import process_query
from synapsecli.schemas.command_schema import ShellCommandSchema
from synapsecli.schemas.execution_schema import ExecutionResult
from synapsecli.schemas.intent_schema import IntentSchema

pytestmark = pytest.mark.integration


class FakeExecutor:
    calls = 0
    last = None

    @classmethod
    def execute(cls, schema, policy):
        cls.calls += 1
        cls.last = (schema, policy)
        return ExecutionResult(
            request_id=str(uuid.uuid4()),
            success=True,
            stdout="ok",
            stderr="",
            return_code=0,
            execution_time_ms=1,
            timed_out=False,
            killed=False,
            command=schema.command,
            shell_type=schema.shell_type,
            retry_attempt=0,
            started_at=datetime.now(),
            completed_at=datetime.now(),
        )


@pytest.fixture(autouse=True)
def _reset_fake_executor():
    FakeExecutor.calls = 0
    FakeExecutor.last = None
    yield
    FakeExecutor.calls = 0
    FakeExecutor.last = None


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
        explanation="Hermetic orchestrator test intent.",
    )
    data.update(overrides)
    return IntentSchema(**data)


def _command(**overrides):
    data = dict(
        shell_type="powershell",
        command="whoami",
        explanation="Hermetic orchestrator test command.",
        expected_risk="LOW",
        requires_confirmation=False,
        requires_sudo=False,
        confidence="HIGH",
        retry_attempt=0,
        error_context=None,
    )
    data.update(overrides)
    return ShellCommandSchema(**data)


def _install(monkeypatch, intent, command, shell_calls=None):
    monkeypatch.setattr(orchestrator, "generate_command", lambda query: intent)

    def _generate_shell(*args, **kwargs):
        if shell_calls is not None:
            shell_calls.append(1)
        return command

    monkeypatch.setattr(orchestrator, "generate_shell_command", _generate_shell)
    monkeypatch.setattr(orchestrator, "get_memory_context", lambda: None)
    monkeypatch.setattr(orchestrator, "detect_os_context", lambda: "windows")
    monkeypatch.setattr(orchestrator, "CommandExecutor", FakeExecutor)
    monkeypatch.setattr(orchestrator, "SandboxExecutor", FakeExecutor)
    monkeypatch.setattr(
        orchestrator,
        "save_command_history",
        lambda response: response.get("request_id", "test-request"),
    )
    monkeypatch.setattr(orchestrator, "update_memory", lambda **kwargs: None)


# ---------------------------------------------------------------------------
# ALLOW
# ---------------------------------------------------------------------------

def test_allow_runs_executor_once(monkeypatch):
    _install(monkeypatch, _intent(), _command())

    result = process_query("whoami")

    assert result["status"] == "success"
    assert FakeExecutor.calls == 1


def test_force_confirm_allows_execution(monkeypatch):
    _install(
        monkeypatch,
        _intent(risk_level="LOW"),
        _command(expected_risk="MEDIUM", requires_confirmation=True),
    )

    result = process_query("whoami", force_confirm=True)

    assert result["status"] == "success"
    assert FakeExecutor.calls == 1


# ---------------------------------------------------------------------------
# REQUIRE_CONFIRMATION (execution policy)
# ---------------------------------------------------------------------------

def test_execution_policy_confirmation_blocks_executor(monkeypatch):
    # PolicyEngine allows (intent risk LOW) but the execution policy requires
    # confirmation because the synthesized command is MEDIUM risk.
    _install(
        monkeypatch,
        _intent(risk_level="LOW", capability="runtime.info"),
        _command(expected_risk="MEDIUM", requires_confirmation=True),
    )

    result = process_query("whoami")

    assert result["status"] == "require_confirmation"
    assert FakeExecutor.calls == 0
    assert result["execution_policy"]["requires_confirmation"] is True
    stage_names = [s["stage_name"] for s in result["trace"]["stages"]]
    assert "execution" not in stage_names


# ---------------------------------------------------------------------------
# BLOCK
# ---------------------------------------------------------------------------

def test_blocked_intent_never_reaches_shell_or_executor(monkeypatch):
    shell_calls = []
    _install(
        monkeypatch,
        _intent(
            intent="format_drive",
            capability="filesystem.write",
            risk_level="HIGH",
        ),
        _command(),
        shell_calls=shell_calls,
    )

    result = process_query("format the drive")

    assert result["status"] == "blocked"
    assert FakeExecutor.calls == 0
    assert shell_calls == []


def test_semantic_mismatch_blocks_executor(monkeypatch):
    _install(
        monkeypatch,
        _intent(intent="list_files", capability="filesystem.read", risk_level="LOW"),
        _command(command="git status", expected_risk="LOW"),
    )

    result = process_query("list files")

    assert result["status"] == "blocked"
    assert FakeExecutor.calls == 0


# ---------------------------------------------------------------------------
# Persistence surfacing
# ---------------------------------------------------------------------------

def test_persistence_failure_is_surfaced(monkeypatch):
    _install(monkeypatch, _intent(), _command())

    def _boom(response):
        raise RuntimeError("db down")

    monkeypatch.setattr(orchestrator, "save_command_history", _boom)

    result = process_query("whoami")

    assert result["audit_persistence"]["persisted"] is False
    assert "db down" in result["audit_persistence"]["error"]
