from synapsecli.semantic.analyzers.base import BaseAnalyzer
from synapsecli.semantic.capability_result import CapabilityResult
from synapsecli.semantic.parser.parsed_command import ParsedCommand


class ApplicationAnalyzer(BaseAnalyzer):
    """
    Semantic analyzer for application / browser launch commands.

    This analyzer owns the "launch something" domain:

        calc.exe                     -> application.launch
        Start-Process calc.exe       -> application.launch
        chrome.exe                   -> browser.launch
        Start-Process chrome.exe     -> browser.launch
        Start-Process https://x.com  -> browser.navigate

    Process termination/modification (Stop-Process, taskkill, ...) is owned
    by ProcessAnalyzer and is intentionally not matched here.
    """

    name = "ApplicationAnalyzer"

    # Known desktop applications (executable basenames without .exe).
    _APPLICATIONS = {
        "calc",
        "notepad",
        "mspaint",
        "explorer",
        "cmd",
        "powershell",
        "regedit",
        "taskmgr",
        "code",
    }

    # Known browsers (launching these is browser.launch, not application.launch).
    _BROWSERS = {
        "chrome",
        "google-chrome",
        "chromium",
        "msedge",
        "edge",
        "firefox",
        "brave",
        "opera",
        "iexplore",
        "safari",
    }

    # Shell cmdlets that launch a target.  The concrete capability depends on
    # the target (application vs browser vs URL), not on the cmdlet.
    _LAUNCH_COMMANDS = {"start-process", "start", "open"}

    @staticmethod
    def _basename(value: str) -> str:
        """Return the final path component for both POSIX and Windows paths."""
        if not value:
            return ""
        return value.replace("\\", "/").rsplit("/", 1)[-1]

    def _normalize_executable(self, executable: str) -> str:
        """
        Normalize an executable token: strip any directory component and a
        trailing ``.exe`` suffix, then lower-case it.
        """
        normalized = self._basename(executable).lower()
        if normalized.endswith(".exe"):
            normalized = normalized[:-4]
        return normalized

    @staticmethod
    def _looks_like_url(value: str) -> bool:
        if not value:
            return False
        lowered = value.lower()
        return lowered.startswith(
            ("http://", "https://", "www.", "ftp://", "file://")
        )

    @staticmethod
    def _launch_target(command: ParsedCommand) -> str | None:
        """First positional token after the executable, if any."""
        if command.subcommand and command.subcommand.strip():
            return command.subcommand
        if command.arguments:
            return command.arguments[0]
        return None

    def matches(self, command: ParsedCommand) -> bool:
        executable = self._normalize_executable(command.executable)
        return (
            executable in self._APPLICATIONS
            or executable in self._BROWSERS
            or executable in self._LAUNCH_COMMANDS
        )

    def analyze(self, command: ParsedCommand) -> CapabilityResult:
        executable = self._normalize_executable(command.executable)

        if executable in self._LAUNCH_COMMANDS:
            target = self._launch_target(command)
            target_name = self._normalize_executable(target or "")
        else:
            target = command.executable
            target_name = executable

        if target and self._looks_like_url(target):
            return CapabilityResult(
                capability="browser.navigate",
                confidence=1.0,
                supported=True,
                reason=f"'{executable}' launches the URL '{target}'.",
            )

        if target_name and target_name in self._BROWSERS:
            return CapabilityResult(
                capability="browser.launch",
                confidence=1.0,
                supported=True,
                reason=f"'{executable}' launches the browser '{target_name}'.",
            )

        return CapabilityResult(
            capability="application.launch",
            confidence=1.0,
            supported=True,
            reason=f"'{executable}' launches a desktop application.",
        )
