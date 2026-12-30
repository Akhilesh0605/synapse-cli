"""CommandParser contract tests.

The parser extracts structure only.  The first positional token after the
executable is stored as ``subcommand``; remaining positionals go to
``arguments``.  These tests document that contract, including empty/whitespace
input which must not raise.
"""

import pytest

from synapsecli.semantic.parser.command_parser import CommandParser
from synapsecli.semantic.parser.parsed_command import ShellType


# ---------------------------------------------------------------------------
# Empty / whitespace input (P0-4A)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw", ["", "   ", "\t", "  \t  ", "\n"])
def test_empty_and_whitespace_input_does_not_raise(raw):
    parsed = CommandParser.parse(raw, ShellType.UNKNOWN)

    assert parsed.executable == ""
    assert parsed.subcommand is None
    assert parsed.arguments == []
    assert parsed.flags == {}
    assert parsed.environment_variables == {}
    assert parsed.command_path == ()


# ---------------------------------------------------------------------------
# Basic commands
# ---------------------------------------------------------------------------

def test_parse_python_version():
    parsed = CommandParser.parse("python --version", ShellType.POWERSHELL)

    assert parsed.executable == "python"
    assert parsed.subcommand is None
    assert parsed.arguments == []
    assert parsed.flags == {"--version": True}
    assert parsed.shell_type == ShellType.POWERSHELL


def test_parse_git_status():
    parsed = CommandParser.parse("git status", ShellType.BASH)

    assert parsed.executable == "git"
    assert parsed.subcommand == "status"
    assert parsed.arguments == []
    assert parsed.command_path == ("status",)
    assert parsed.flags == {}


def test_parse_git_commit():
    parsed = CommandParser.parse('git commit -m "Initial Commit"', ShellType.BASH)

    assert parsed.executable == "git"
    assert parsed.subcommand == "commit"
    assert parsed.arguments == []
    assert parsed.flags == {"-m": "Initial Commit"}


def test_parse_long_flag():
    parsed = CommandParser.parse("python --verbose", ShellType.BASH)

    assert parsed.executable == "python"
    assert parsed.flags == {"--verbose": True}


def test_parse_equals_flag():
    parsed = CommandParser.parse("python --port=8080", ShellType.BASH)

    assert parsed.flags == {"--port": "8080"}


def test_parse_environment_variables():
    parsed = CommandParser.parse("FOO=bar python app.py", ShellType.BASH)

    assert parsed.environment_variables == {"FOO": "bar"}
    assert parsed.executable == "python"
    assert parsed.subcommand == "app.py"
    assert parsed.arguments == []


def test_parse_powershell_command():
    parsed = CommandParser.parse("Write-Output $env:USERNAME", ShellType.POWERSHELL)

    assert parsed.executable == "Write-Output"
    assert parsed.subcommand == "$env:USERNAME"
    assert parsed.arguments == []


def test_multiple_flags():
    parsed = CommandParser.parse(
        "docker run -d --name=mycontainer ubuntu", ShellType.BASH
    )

    assert parsed.executable == "docker"
    assert parsed.subcommand == "run"
    assert parsed.arguments == ["ubuntu"]
    assert parsed.flags == {"-d": True, "--name": "mycontainer"}


# ---------------------------------------------------------------------------
# Quoting / paths with spaces
# ---------------------------------------------------------------------------

def test_quoted_argument():
    parsed = CommandParser.parse('echo "Hello World"', ShellType.BASH)

    assert parsed.executable == "echo"
    assert parsed.subcommand == "Hello World"
    assert parsed.arguments == []


def test_path_with_spaces_is_preserved():
    parsed = CommandParser.parse(r'dir "C:\Program Files"', ShellType.POWERSHELL)

    assert parsed.executable == "dir"
    assert parsed.subcommand == r"C:\Program Files"


def test_unterminated_quote_falls_back_without_raising():
    parsed = CommandParser.parse('echo "unterminated', ShellType.BASH)

    assert parsed.executable == "echo"
    # Naive split keeps the opening quote in the token; the important
    # contract is that no exception escapes.
    assert parsed.subcommand is not None


# ---------------------------------------------------------------------------
# Pipelines / expressions (structural preservation)
# ---------------------------------------------------------------------------

def test_pipeline_stages_are_preserved():
    parsed = CommandParser.parse("docker ps | Measure-Object", ShellType.POWERSHELL)

    assert parsed.executable == "docker"
    assert parsed.pipeline_commands == ["Measure-Object"]


def test_expression_property_access_is_preserved():
    parsed = CommandParser.parse("(Get-ChildItem).Count", ShellType.POWERSHELL)

    assert parsed.is_expression is True
    assert parsed.property_access == "Count"
    assert parsed.executable == "Get-ChildItem"
