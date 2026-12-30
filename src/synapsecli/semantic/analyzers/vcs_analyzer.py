from synapsecli.semantic.analyzers.base import BaseAnalyzer
from synapsecli.semantic.capability_result import CapabilityResult
from synapsecli.semantic.parser.parsed_command import ParsedCommand


class VCSAnalyzer(BaseAnalyzer):
    name = "VCSAnalyzer"

    _READ_SUBCOMMANDS = {"status", "log", "diff", "branch", "remote", "show"}
    _WRITE_SUBCOMMANDS = {"add", "commit", "push", "pull", "merge", "checkout", "switch", "clone", "fetch", "reset", "restore"}

    def matches(self, command: ParsedCommand) -> bool:
        return command.executable.lower() == "git"

    def analyze(self, command: ParsedCommand) -> CapabilityResult:
        path = command.command_path
        subcommand = (path[0].lower() if path else "")

        if subcommand in self._READ_SUBCOMMANDS:
            return CapabilityResult(
                capability="vcs.read",
                confidence=1.0,
                supported=True,
                reason=f"git {subcommand} is a read-oriented VCS operation.",
            )

        if subcommand in self._WRITE_SUBCOMMANDS:
            return CapabilityResult(
                capability="vcs.write",
                confidence=1.0,
                supported=True,
                reason=f"git {subcommand} mutates repository state.",
            )

        return CapabilityResult(
            capability="unknown",
            confidence=0.6,
            supported=False,
            reason=f"git family recognized, but subcommand '{subcommand or '<none>'}' is not classified.",
        )