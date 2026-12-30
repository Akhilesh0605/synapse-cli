"""SemanticValidator contract tests.

Exercises the validator end-to-end (parse -> analyzer -> capability match)
without executing anything.
"""

from synapsecli.schemas.command_schema import ShellCommandSchema
from synapsecli.schemas.intent_schema import IntentSchema
from synapsecli.semantic.semantic_validator import SemanticValidator

validator = SemanticValidator()


def _intent(capability: str, *, intent: str = "open_application") -> IntentSchema:
    return IntentSchema(
        action_type="system_command",
        intent=intent,
        capability=capability,
        requires_shell=True,
        shell_type="powershell",
        parameters={},
        risk_level="LOW",
        confidence="HIGH",
        explanation="Semantic validator test intent.",
    )


def _command(command: str) -> ShellCommandSchema:
    return ShellCommandSchema(
        shell_type="powershell",
        command=command,
        explanation="Semantic validator test command.",
        expected_risk="LOW",
        requires_confirmation=False,
        requires_sudo=False,
        confidence="HIGH",
        retry_attempt=0,
        error_context=None,
    )


def test_calculator_launch_is_accepted():
    result = validator.validate(_intent("application.launch"), _command("calc.exe"))

    assert result.safe is True
    assert result.capability == "application.launch"
    assert result.analyzer == "ApplicationAnalyzer"


def test_start_process_calculator_is_application_launch():
    result = validator.validate(
        _intent("application.launch"), _command("Start-Process calc.exe")
    )

    assert result.safe is True
    assert result.capability == "application.launch"


def test_browser_launch_is_accepted():
    result = validator.validate(_intent("browser.launch"), _command("chrome.exe"))

    assert result.safe is True
    assert result.capability == "browser.launch"


def test_capability_mismatch_is_rejected():
    result = validator.validate(
        _intent("filesystem.read", intent="list_files"), _command("git status")
    )

    assert result.safe is False
    assert any(v.rule == "CAPABILITY_MISMATCH" for v in result.violations)
    assert result.capability == "vcs.read"


def test_unknown_command_is_rejected():
    result = validator.validate(
        _intent("filesystem.read", intent="list_files"),
        _command("kubectl get pods"),
    )

    assert result.safe is False
    assert result.capability == "unknown"
    rules = {v.rule for v in result.violations}
    assert "LOW_CONFIDENCE" in rules
    assert "CAPABILITY_MISMATCH" in rules
