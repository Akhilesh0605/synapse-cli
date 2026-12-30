from synapsecli.semantic.analyzers.base import BaseAnalyzer
from synapsecli.semantic.parser.parsed_command import ParsedCommand
from synapsecli.semantic.capability_result import CapabilityResult


class GenericAnalyzer(BaseAnalyzer):
    """
    Fallback analyzer used when no specialized analyzer
    recognizes the command.

    Responsibilities
    ----------------
    - Always matches.
    - Never attempts semantic interpretation.
    - Returns an 'unknown' capability.
    - Ensures the semantic pipeline never fails because
      no analyzer was found.

    This analyzer should always be registered as the
    registry's fallback analyzer.
    """

    name = "GenericAnalyzer"

    def matches(self, command: ParsedCommand) -> bool:
        """
        GenericAnalyzer is the fallback analyzer.

        Since AnalyzerRegistry only invokes it when no
        other analyzer matches, this always returns True.
        """
        return True

    def analyze(self, command: ParsedCommand) -> CapabilityResult:
        """
        Return an unknown capability.

        No assumptions are made about the command.
        """

        return CapabilityResult(
            capability="unknown",
            confidence=0.0,
            supported=False,
            reason=(
                f"No semantic analyzer recognized executable '{command.executable}'."
            ),
        )