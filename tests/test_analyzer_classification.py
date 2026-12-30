"""Semantic analyzer classification contracts.

Regression coverage for the P0 analyzer fixes:

* Runtime vs Filesystem collision (Get-ChildItem / Get-Item)
* Application launch vs process management (Start-Process vs Stop-Process)
* Container operation matching with positional arguments

These tests are pure: they parse and classify strings in-process and never
execute anything.
"""

import pytest

from synapsecli.semantic.analyzer_registry import build_default_registry
from synapsecli.semantic.parser.command_parser import CommandParser
from synapsecli.semantic.parser.parsed_command import ShellType

registry = build_default_registry()


def classify(command: str):
    parsed = CommandParser.parse(command, ShellType.UNKNOWN)
    analyzer = registry.find(parsed)
    return analyzer.name, analyzer.analyze(parsed).capability


# ---------------------------------------------------------------------------
# P0-1: Runtime must not steal filesystem commands
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "command, expected_capability",
    [
        ("Get-ChildItem", "filesystem.read"),
        ("Get-ChildItem -Path .", "filesystem.read"),
        (r"Get-Item C:\temp", "filesystem.read"),
        ("Get-Content notes.txt", "filesystem.read"),
    ],
)
def test_filesystem_commands_reach_filesystem_analyzer(command, expected_capability):
    analyzer_name, capability = classify(command)
    assert analyzer_name == "FilesystemAnalyzer"
    assert capability == expected_capability


@pytest.mark.parametrize(
    "command, expected_capability",
    [
        ("Get-ChildItem Env:", "runtime.info"),
        ("Get-Item Env:PATH", "runtime.info"),
        ("Get-Variable", "runtime.info"),
        ("Get-Alias", "runtime.info"),
        ("Get-Host", "runtime.info"),
    ],
)
def test_runtime_metadata_owned_by_runtime_analyzer(command, expected_capability):
    analyzer_name, capability = classify(command)
    assert analyzer_name == "RuntimeAnalyzer"
    assert capability == expected_capability


# ---------------------------------------------------------------------------
# P0-2: Application launch vs process management
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "command, expected_capability",
    [
        ("calc.exe", "application.launch"),
        ("Start-Process calc.exe", "application.launch"),
        ("notepad.exe", "application.launch"),
        ("Start-Process notepad.exe", "application.launch"),
        ("start notepad", "application.launch"),
    ],
)
def test_application_launch(command, expected_capability):
    analyzer_name, capability = classify(command)
    assert analyzer_name == "ApplicationAnalyzer"
    assert capability == expected_capability


@pytest.mark.parametrize(
    "command, expected_capability",
    [
        ("chrome.exe", "browser.launch"),
        ("Start-Process chrome.exe", "browser.launch"),
        ("firefox.exe", "browser.launch"),
    ],
)
def test_browser_launch(command, expected_capability):
    analyzer_name, capability = classify(command)
    assert analyzer_name == "ApplicationAnalyzer"
    assert capability == expected_capability


@pytest.mark.parametrize(
    "command, expected_capability",
    [
        ("Start-Process https://www.youtube.com", "browser.navigate"),
        (r'Start-Process "C:\app\doc.html"', "application.launch"),
    ],
)
def test_url_launch_is_browser_navigate(command, expected_capability):
    analyzer_name, capability = classify(command)
    assert analyzer_name == "ApplicationAnalyzer"
    assert capability == expected_capability


@pytest.mark.parametrize(
    "command, expected_capability",
    [
        ("Stop-Process -Name notepad", "process.write"),
        ("taskkill /IM notepad.exe", "process.write"),
        ("kill 1234", "process.write"),
        ("Get-Process", "process.read"),
        ("tasklist", "process.read"),
    ],
)
def test_process_management_is_not_application_launch(command, expected_capability):
    analyzer_name, capability = classify(command)
    assert analyzer_name == "ProcessAnalyzer"
    assert capability == expected_capability


# ---------------------------------------------------------------------------
# P0-3: Container operations with arguments
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "command, expected_capability",
    [
        ("docker ps", "container.read"),
        ("docker ps -a", "container.read"),
        ("docker images", "container.read"),
        ("docker image ls", "container.read"),
        ("docker inspect abc123", "container.read"),
        ("docker logs nginx", "container.read"),
        ("docker run nginx", "container.write"),
        ("docker run -d --name web nginx", "container.write"),
        ("docker stop nginx", "container.write"),
        ("docker rm nginx", "container.write"),
        ("docker build .", "container.write"),
        ("docker compose up service", "container.write"),
        ("docker compose ps", "container.read"),
    ],
)
def test_container_operations_with_arguments(command, expected_capability):
    analyzer_name, capability = classify(command)
    assert analyzer_name == "ContainerAnalyzer"
    assert capability == expected_capability


@pytest.mark.parametrize(
    "command",
    [
        "docker",
        "docker foo",
        "docker compose bogus",
    ],
)
def test_unsupported_docker_syntax_stays_unknown(command):
    analyzer_name, capability = classify(command)
    assert analyzer_name == "ContainerAnalyzer"
    assert capability == "unknown"
