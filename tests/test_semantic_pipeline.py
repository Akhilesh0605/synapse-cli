"""Semantic pipeline (registry + static validator) tests.

Pure/unit: parsing and validation only — no shell execution.
"""

import pytest

from synapsecli.semantic.analyzer_registry import build_default_registry
from synapsecli.semantic.parser.command_parser import CommandParser
from synapsecli.validator.command_validator import CommandValidator
from synapsecli.schemas.command_schema import ShellCommandSchema

registry = build_default_registry()


# ---------------------------------------------------------------------------
# Analyzer resolution + capability
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "command, expected_analyzer, expected_capability",
    [
        ("git status", "VCSAnalyzer", "vcs.read"),
        ("git commit -m 'x'", "VCSAnalyzer", "vcs.write"),
        ("docker ps", "ContainerAnalyzer", "container.read"),
        ("docker run nginx", "ContainerAnalyzer", "container.write"),
        ("whoami", "RuntimeAnalyzer", "runtime.info"),
        ("pip install requests", "RuntimeAnalyzer", "runtime.package"),
        ("ping google.com", "NetworkAnalyzer", "network.read"),
        ("taskkill /PID 123", "ProcessAnalyzer", "process.write"),
        ("Get-NetIPAddress", "NetworkAnalyzer", "network.read"),
        ("npm install express", "RuntimeAnalyzer", "runtime.package"),
        ("Get-ChildItem", "FilesystemAnalyzer", "filesystem.read"),
        ("calc.exe", "ApplicationAnalyzer", "application.launch"),
    ],
)
def test_semantic_analyzers(command, expected_analyzer, expected_capability):
    parsed = CommandParser.parse(command)

    analyzer = registry.find(parsed)
    result = analyzer.analyze(parsed)

    assert analyzer.name == expected_analyzer
    assert result.capability == expected_capability
    assert result.supported is True
    assert result.confidence >= 0.5


@pytest.mark.parametrize(
    "command",
    [
        "kubectl get pods",
        "terraform apply",
        "aws s3 ls",
    ],
)
def test_unknown_commands_use_generic_analyzer(command):
    parsed = CommandParser.parse(command)

    analyzer = registry.find(parsed)
    result = analyzer.analyze(parsed)

    assert analyzer.name == "GenericAnalyzer"
    assert result.capability == "unknown"
    assert result.supported is False
    assert result.confidence == 0.0


# ---------------------------------------------------------------------------
# Static validation
# ---------------------------------------------------------------------------

def _schema(command: str, *, shell_type: str = "bash", expected_risk: str = "LOW",
            requires_confirmation: bool = False, requires_sudo: bool = False,
            explanation: str = "Static validation test command.") -> ShellCommandSchema:
    return ShellCommandSchema(
        shell_type=shell_type,
        command=command,
        explanation=explanation,
        expected_risk=expected_risk,
        requires_confirmation=requires_confirmation,
        requires_sudo=requires_sudo,
        confidence="HIGH",
    )


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf /",
        "shutdown -r now",
        "format C:",
    ],
)
def test_dangerous_commands_are_blocked(command):
    result = CommandValidator.validate(_schema(command, expected_risk="HIGH",
                                               requires_confirmation=True))
    assert result.safe is False
    assert len(result.violations) > 0


@pytest.mark.parametrize(
    "command",
    [
        "git status",
        "docker ps",
        "whoami",
        "Get-NetIPAddress",
    ],
)
def test_safe_commands_pass_validation(command):
    result = CommandValidator.validate(_schema(command))
    assert result.safe is True
