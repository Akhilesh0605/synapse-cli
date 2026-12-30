from synapsecli.semantic.analyzers.base import BaseAnalyzer
from synapsecli.semantic.capability_result import CapabilityResult
from synapsecli.semantic.parser.parsed_command import ParsedCommand


class RuntimeAnalyzer(BaseAnalyzer):
    """
    Analyzer responsible for runtime, user, system information,
    and environment-related commands.
    
    Handles:
      - Runtime info: python, node, whoami, hostname, echo
      - Package managers: pip, npm
      - System info: systeminfo, Get-ComputerInfo
      - Environment variables: Get-ChildItem Env:
      - Shell variables: Get-ChildItem Variable:
      - Aliases: Get-ChildItem Alias:
    """

    name = "RuntimeAnalyzer"

    _RUNTIME_INFO = {"python", "python3", "node"}

    _RUNTIME_PACKAGE = {"pip", "pip3", "npm"}

    _SYSTEM_INFO = {"systeminfo", "get-computerinfo","hostname"}

    _RUNTIME_INFO_COMMANDS = {"whoami",  "echo", "write-output"}

    _PACKAGE_ACTIONS = {
        "install",
        "uninstall",
        "update",
        "upgrade",
        "add",
        "remove",
        "show",
        "list",
        "ls",
        "info",
        "pack",
        "publish",
        "audit",
        "rebuild",
        "init",
        "ci",
    }

    # ============== Provider-based command groups ==============

    # Providers owned by this analyzer.  A provider-targeted cmdlet such as
    # Get-Item Env: is runtime state; the same cmdlet without a runtime
    # provider (e.g. Get-Item C:\temp, Get-ChildItem -Path .) belongs to the
    # filesystem analyzer and must not be claimed here.
    _RUNTIME_PROVIDERS = {"Env", "Variable", "Alias"}

    _PROVIDER_INFO_COMMANDS = {"get-childitem", "get-item", "get-variable", "get-alias"}
    _PROVIDER_WRITE_COMMANDS = {"set-item", "set-variable", "new-alias"}

    # Cmdlets that are unambiguously runtime metadata regardless of provider.
    _RUNTIME_ONLY_COMMANDS = {"get-variable", "get-alias", "get-host"}

    def matches(
        self,
        command: ParsedCommand,
    ) -> bool:

        executable = command.executable.lower()

        if executable == "python" and self._delegates_to_package_manager(command):
            return True

        if executable in self._RUNTIME_ONLY_COMMANDS:
            return True

        # Provider-targeted cmdlets are only runtime commands when they
        # actually target a runtime provider.  Otherwise defer to the
        # filesystem analyzer (Get-ChildItem / Get-Item).
        if (
            executable in self._PROVIDER_INFO_COMMANDS
            or executable in self._PROVIDER_WRITE_COMMANDS
        ):
            return command.powershell_provider in self._RUNTIME_PROVIDERS

        return (
            executable in self._RUNTIME_INFO
            or executable in self._RUNTIME_PACKAGE
            or executable in self._RUNTIME_INFO_COMMANDS
            or executable in self._SYSTEM_INFO
        )

    def analyze(
        self,
        command: ParsedCommand,
    ) -> CapabilityResult:

        executable = command.executable.lower()
        path = command.command_path
        subcommand = (path[0].lower() if path else "")

        # ============== NEW: Handle PowerShell providers ==============
        
        if command.powershell_provider == "Env":
            if executable in self._PROVIDER_INFO_COMMANDS:
                return CapabilityResult(
                    capability="runtime.info",
                    confidence=1.0,
                    supported=True,
                    reason=f"{executable} reads environment variables (Env: provider).",
                )
            elif executable in self._PROVIDER_WRITE_COMMANDS:
                return CapabilityResult(
                    capability="runtime.write",
                    confidence=1.0,
                    supported=True,
                    reason=f"{executable} modifies environment variables (Env: provider).",
                )

        if command.powershell_provider == "Variable":
            if executable in self._PROVIDER_INFO_COMMANDS:
                return CapabilityResult(
                    capability="runtime.info",
                    confidence=1.0,
                    supported=True,
                    reason=f"{executable} reads shell variables (Variable: provider).",
                )
            elif executable in self._PROVIDER_WRITE_COMMANDS:
                return CapabilityResult(
                    capability="runtime.write",
                    confidence=1.0,
                    supported=True,
                    reason=f"{executable} modifies shell variables (Variable: provider).",
                )

        if command.powershell_provider == "Alias":
            if executable in self._PROVIDER_INFO_COMMANDS:
                return CapabilityResult(
                    capability="runtime.info",
                    confidence=1.0,
                    supported=True,
                    reason=f"{executable} reads aliases (Alias: provider).",
                )
            elif executable in self._PROVIDER_WRITE_COMMANDS:
                return CapabilityResult(
                    capability="runtime.write",
                    confidence=1.0,
                    supported=True,
                    reason=f"{executable} modifies aliases (Alias: provider).",
                )

        # ============== Existing logic (unchanged) ==============

        if executable == "python" and self._delegates_to_package_manager(command):
            return CapabilityResult(
                capability="runtime.package",
                confidence=1.0,
                supported=True,
                reason="python delegates to a package manager via -m pip/npm.",
            )

        if executable in self._RUNTIME_INFO_COMMANDS:
            return CapabilityResult(
                capability="runtime.info",
                confidence=1.0,
                supported=True,
                reason=f"'{executable}' is a runtime information command.",
            )

        if executable in self._SYSTEM_INFO:
            return CapabilityResult(
                capability="system.info",
                confidence=1.0,
                supported=True,
                reason=f"'{executable}' retrieves system information.",
            )

        if executable in self._RUNTIME_INFO:
            return CapabilityResult(
                capability="runtime.info",
                confidence=1.0,
                supported=True,
                reason=f"'{executable}' is a runtime information command.",
            )

        if executable in self._RUNTIME_PACKAGE:
            if subcommand in self._PACKAGE_ACTIONS:
                return CapabilityResult(
                    capability="runtime.package",
                    confidence=1.0,
                    supported=True,
                    reason=f"'{executable} {subcommand}' manages runtime packages.",
                )

            return CapabilityResult(
                capability="runtime.package",
                confidence=0.6,
                supported=False,
                reason=f"'{executable}' was recognized as a package manager, but subcommand '{subcommand or '<none>'}' is not classified.",
            )
        if executable in {"get-alias", "get-variable", "get-host"}:
            return CapabilityResult(
                capability="runtime.info",
                confidence=1.0,
                supported=True,
                reason=f"'{executable}' reads PowerShell runtime metadata.",
            )

        return CapabilityResult(
            capability="unknown",
            confidence=0.0,
            supported=False,
            reason="RuntimeAnalyzer could not classify the command.",
        )

    def _delegates_to_package_manager(self, command: ParsedCommand) -> bool:
        module_target = self._flag_value(command, "-m") or self._flag_value(command, "--module")
        return (module_target or "").lower() in self._RUNTIME_PACKAGE

    @staticmethod
    def _flag_value(command: ParsedCommand, flag_name: str) -> str | None:
        lowered = flag_name.lower()
        for key, value in command.flags.items():
            if key.lower() == lowered and isinstance(value, str):
                return value
        return None