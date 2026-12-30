from synapsecli.semantic.analyzers.base import BaseAnalyzer
from synapsecli.semantic.capability_result import CapabilityResult
from synapsecli.semantic.parser.parsed_command import ParsedCommand


class ProcessAnalyzer(BaseAnalyzer):
    name = "ProcessAnalyzer"

    _READ_COMMANDS = {
        "tasklist",
        "ps",
    }

    _WRITE_COMMANDS = {
        "taskkill",
        "kill",
    }

    _PROCESS_NOUNS = {
        "process",
    }

    _READ_VERBS = {"get"}
    # NOTE: "start" is deliberately absent.  Start-Process launches an
    # application and belongs to ApplicationAnalyzer (application.launch),
    # not to process management.  Only stopping/modifying processes is
    # process.write.
    _WRITE_VERBS = {"stop", "debug", "wait"}

    # Launch cmdlets are owned by ApplicationAnalyzer.
    _LAUNCH_COMMANDS = {"start-process", "start"}

    def getPowerShellParts(
        self,
        command: str,
    ) -> tuple[str | None, str | None]:

        if "-" not in command:
            return None, None

        verb, noun = command.split("-", 1)
        return verb.lower(), noun.lower()

    def matches(self, command: ParsedCommand) -> bool:

        executable = command.executable.lower()

        # Launch commands are handled by ApplicationAnalyzer.
        if executable in self._LAUNCH_COMMANDS:
            return False

        if (
            executable in self._READ_COMMANDS
            or executable in self._WRITE_COMMANDS
        ):
            return True

        _, noun = self.getPowerShellParts(executable)

        return noun is not None and noun in self._PROCESS_NOUNS

    def analyze(self, command: ParsedCommand) -> CapabilityResult:

        executable = command.executable.lower()

        if executable in self._READ_COMMANDS:
            return CapabilityResult(
                capability="process.read",
                confidence=1.0,
                supported=True,
                reason=f"{executable} inspects running processes.",
            )

        if executable in self._WRITE_COMMANDS:
            return CapabilityResult(
                capability="process.write",
                confidence=1.0,
                supported=True,
                reason=f"{executable} modifies running processes.",
            )

        verb, noun = self.getPowerShellParts(executable)

        if noun is not None and noun in self._PROCESS_NOUNS:

            capability = (
                "process.read"
                if verb in self._READ_VERBS
                else "process.write"
            )

            return CapabilityResult(
                capability=capability,
                confidence=1.0,
                supported=True,
                reason=f"{executable} is a PowerShell process command.",
            )

        return CapabilityResult(
            capability="unknown",
            confidence=0.0,
            supported=False,
            reason="ProcessAnalyzer could not classify the command.",
        )