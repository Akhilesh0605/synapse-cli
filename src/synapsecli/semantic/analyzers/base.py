from abc import ABC, abstractmethod

from synapsecli.semantic.capability_result import CapabilityResult
from synapsecli.semantic.parser.parsed_command import ParsedCommand


class BaseAnalyzer(ABC):

    name: str

    @abstractmethod
    def matches(
        self,
        command: ParsedCommand,
    ) -> bool:
        """
        Returns True if this analyzer understands
        the given command.
        """
        pass

    @abstractmethod
    def analyze(
        self,
        command: ParsedCommand,
    ) -> CapabilityResult:
        """
        Perform semantic analysis.

        Returns a CapabilityResult.
        """
        pass

    def getPowerShellParts(
        self,
        command: str,
    ) -> tuple[str | None, str | None]:
        """Parse PowerShell verb-noun command."""
        if "-" not in command:
            return None, None

        verb, noun = command.split("-", 1)
        return verb.lower(), noun.lower()

    # ============== NEW HELPER METHODS ==============

    @staticmethod
    def executable_matches(command: ParsedCommand, *names: str) -> bool:
        """
        Check if executable matches any of the given names (case-insensitive).
        
        Usage:
            if self.executable_matches(command, "get-process", "ps"):
                return CapabilityResult(...)
        """
        executable = command.executable.lower()
        return executable in [name.lower() for name in names]

    @staticmethod
    def requires_provider(
        command: ParsedCommand, *allowed_providers: str
    ) -> bool:
        """
        GUARD: Ensure command targets an allowed provider.
        
        Returns False (fail-safe) if a non-allowed provider is explicitly targeted.
        Returns True if no provider is specified (could be implicit FileSystem).
        
        Usage:
            if not self.requires_provider(command, "FileSystem"):
                return CapabilityResult(capability="unknown", ...)
        
        This prevents false positives like "Get-ChildItem Env:" being
        classified as filesystem.read.
        """
        if command.powershell_provider is None:
            # No provider specified; assume it could be your domain
            return True
        
        # Provider specified; must be in allowed list
        return command.powershell_provider in allowed_providers

    @staticmethod
    def requires_exact_provider(
        command: ParsedCommand, required_provider: str
    ) -> bool:
        """
        GUARD: Command MUST target a specific provider.
        
        Usage:
            if not self.requires_exact_provider(command, "Env"):
                return CapabilityResult(capability="unknown", ...)
        """
        return command.powershell_provider == required_provider