"""CommandExecutor tests — hermetic.

``subprocess.run`` is monkeypatched so no real shell is ever spawned and no
host command is executed.
"""

import subprocess

import pytest

from synapsecli.execution.executor import CommandExecutor, PolicyViolationError
from synapsecli.execution import executor as executor_module
from synapsecli.schemas.command_schema import ShellCommandSchema
from synapsecli.schemas.execution_policy_schema import ExecutionMode, ExecutionPolicyResult


def _schema(command, *, shell_type="powershell", retry_attempt=0):
    return ShellCommandSchema(
        shell_type=shell_type,
        command=command,
        explanation="Executor test command.",
        expected_risk="LOW",
        requires_confirmation=False,
        requires_sudo=False,
        confidence="HIGH",
        retry_attempt=retry_attempt,
        error_context=None,
    )


def _policy(**overrides):
    data = dict(
        allowed=True,
        execution_mode=ExecutionMode.NORMAL,
        timeout_seconds=10,
        requires_confirmation=False,
        allow_network=False,
        allow_filesystem_write=False,
        allow_process_spawn=False,
        sandbox_required=False,
        dry_run=False,
    )
    data.update(overrides)
    return ExecutionPolicyResult(**data)


class _Completed:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


# ---------------------------------------------------------------------------
# Command construction
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "shell_type, expected_prefix",
    [
        ("powershell", ["powershell", "-NoProfile", "-Command"]),
        ("cmd", ["cmd", "/c"]),
        ("bash", ["bash", "-c"]),
    ],
)
def test_build_cmd_list(shell_type, expected_prefix):
    cmd = CommandExecutor._build_cmd_list(_schema("echo hi", shell_type=shell_type))
    assert cmd[: len(expected_prefix)] == expected_prefix
    assert cmd[-1] == "echo hi"


# ---------------------------------------------------------------------------
# Policy enforcement (no execution)
# ---------------------------------------------------------------------------

def test_enforce_policy_blocks_network_when_not_allowed():
    with pytest.raises(PolicyViolationError):
        CommandExecutor._enforce_policy(_schema("curl http://example.com"), _policy())


def test_enforce_policy_blocks_filesystem_write_when_not_allowed():
    with pytest.raises(PolicyViolationError):
        CommandExecutor._enforce_policy(_schema("Remove-Item foo"), _policy())


def test_enforce_policy_blocks_process_spawn_when_not_allowed():
    with pytest.raises(PolicyViolationError):
        CommandExecutor._enforce_policy(_schema("Start-Process notepad"), _policy())


def test_enforce_policy_allows_when_permitted():
    # Should not raise.
    CommandExecutor._enforce_policy(
        _schema("curl http://example.com"), _policy(allow_network=True)
    )


def test_execute_returns_policy_violation_without_running(monkeypatch):
    called = {"run": False}

    def _should_not_run(*args, **kwargs):
        called["run"] = True
        raise AssertionError("subprocess.run must not be called")

    monkeypatch.setattr(executor_module.subprocess, "run", _should_not_run)

    result = CommandExecutor.execute(_schema("curl http://example.com"), _policy())

    assert called["run"] is False
    assert result.success is False
    assert result.return_code == -1


# ---------------------------------------------------------------------------
# Result handling (subprocess stubbed)
# ---------------------------------------------------------------------------

def test_execute_success(monkeypatch):
    monkeypatch.setattr(
        executor_module.subprocess,
        "run",
        lambda *a, **k: _Completed(returncode=0, stdout="hello\n", stderr=""),
    )

    result = CommandExecutor.execute(_schema("echo hello"), _policy())

    assert result.success is True
    assert result.stdout == "hello"
    assert result.stderr == ""
    assert result.return_code == 0
    assert result.timed_out is False
    assert result.killed is False


def test_execute_failure(monkeypatch):
    monkeypatch.setattr(
        executor_module.subprocess,
        "run",
        lambda *a, **k: _Completed(returncode=1, stdout="", stderr="boom"),
    )

    result = CommandExecutor.execute(_schema("bad cmd"), _policy())

    assert result.success is False
    assert result.return_code == 1
    assert result.stderr == "boom"
    assert result.error_message == "boom"


def test_execute_timeout(monkeypatch):
    def _timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="x", timeout=10)

    monkeypatch.setattr(executor_module.subprocess, "run", _timeout)

    result = CommandExecutor.execute(_schema("sleep 99"), _policy())

    assert result.success is False
    assert result.timed_out is True
    assert result.return_code == -1
