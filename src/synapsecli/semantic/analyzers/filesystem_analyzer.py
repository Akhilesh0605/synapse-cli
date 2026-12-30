from synapsecli.semantic.analyzers.base import BaseAnalyzer
from synapsecli.semantic.capability_result import CapabilityResult
from synapsecli.semantic.parser.parsed_command import ParsedCommand


class FilesystemAnalyzer(BaseAnalyzer):
    """
    Semantic analyzer for filesystem commands.

    This analyzer classifies filesystem operations
    into read/write capabilities.
    """

    name = "FilesystemAnalyzer"



    _READ_COMMANDS = {
        "ls",
        "dir",
        "pwd",
        "cat",
    }

    _WRITE_COMMANDS = {
        "mkdir",
        "cp",
        "mv",
        "rm",
        "touch",
    }

    _POWERSHELL_FILESYSTEM_NOUNS = {
        "content",
        "childitem",
        "item",
        "location",
        "path",
        "acl",
    }

    def matches(self, command: ParsedCommand) -> bool:
        executable = command.executable.lower()

        if executable in self._READ_COMMANDS:
            return True

        if executable in self._WRITE_COMMANDS:
            return True

        verb, noun = self.getPowerShellParts(executable)

        # GUARD: If a non-filesystem provider is explicitly targeted, don't match
        if not self.requires_provider(command, "FileSystem"):
            return False

        return noun is not None and noun in self._POWERSHELL_FILESYSTEM_NOUNS

    def analyze(
        self,
        command: ParsedCommand,
    ) -> CapabilityResult:

        executable = command.executable.lower()

        if executable in self._READ_COMMANDS:
            return CapabilityResult(
                capability="filesystem.read",
                confidence=1.0,
                supported=True,
                reason=f"{executable} performs filesystem read operations.",
            )

        if executable in self._WRITE_COMMANDS:
            return CapabilityResult(
                capability="filesystem.write",
                confidence=1.0,
                supported=True,
                reason=f"{executable} modifies the filesystem.",
            )

        verb, noun = self.getPowerShellParts(executable)

        if noun is not None and noun in self._POWERSHELL_FILESYSTEM_NOUNS:
            capability = (
                "filesystem.read"
                if verb in {"get", "test", "resolve"}
                else "filesystem.write"
            )

            return CapabilityResult(
                capability=capability,
                confidence=1.0,
                supported=True,
                reason=f"{executable} is a PowerShell filesystem command.",
            )

        return CapabilityResult(
            capability="unknown",
            confidence=0.0,
            supported=False,
            reason="FilesystemAnalyzer could not classify the command.",
        )
