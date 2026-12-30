from __future__ import annotations

from typing import Iterable

from synapsecli.semantic.parser.parsed_command import ParsedCommand
from synapsecli.semantic.analyzers.base import BaseAnalyzer
from synapsecli.semantic.analyzers.generic_analyzer import GenericAnalyzer
from synapsecli.semantic.analyzers.runtime_analyzer import RuntimeAnalyzer
from synapsecli.semantic.analyzers.filesystem_analyzer import FilesystemAnalyzer
from synapsecli.semantic.analyzers.network_analyzer import NetworkAnalyzer
from synapsecli.semantic.analyzers.application_analyzer import ApplicationAnalyzer
from synapsecli.semantic.analyzers.process_analyzer import ProcessAnalyzer
from synapsecli.semantic.analyzers.vcs_analyzer import VCSAnalyzer
from synapsecli.semantic.analyzers.container_analyzer import ContainerAnalyzer


class AnalyzerRegistry:
    """
    Central registry responsible for routing a ParsedCommand
    to the appropriate semantic analyzer.

    Responsibilities
    ----------------
    • Register analyzers
    • Unregister analyzers
    • Resolve the appropriate analyzer
    • Provide registry metadata

    This class NEVER performs semantic analysis.
    """

    def __init__(
        self,
        fallback: BaseAnalyzer | None = None,
    ) -> None:

        self._fallback = fallback or GenericAnalyzer()
        self._analyzers: list[BaseAnalyzer] = []

    # =====================================================
    # Registration
    # =====================================================

    def register(
        self,
        analyzer: BaseAnalyzer,
    ) -> None:
        """
        Register a semantic analyzer.

        Duplicate analyzer classes are ignored.
        """

        if any(isinstance(a, type(analyzer)) for a in self._analyzers):
            return

        self._analyzers.append(analyzer)

    def register_many(
        self,
        analyzers: Iterable[BaseAnalyzer],
    ) -> None:
        """
        Register multiple analyzers.
        """

        for analyzer in analyzers:
            self.register(analyzer)

    def unregister(
        self,
        analyzer_name: str,
    ) -> bool:
        """
        Remove an analyzer by name.

        Returns True if removed.
        """

        for analyzer in self._analyzers:

            if analyzer.name == analyzer_name:
                self._analyzers.remove(analyzer)
                return True

        return False

    # =====================================================
    # Resolution
    # =====================================================

    def find(
        self,
        command: ParsedCommand,
    ) -> BaseAnalyzer:
        """
        Resolve the first analyzer capable of handling
        the parsed command.

        Falls back to GenericAnalyzer.
        """

        for analyzer in self._analyzers:

            if analyzer.matches(command):
                return analyzer

        return self._fallback

    # =====================================================
    # Metadata
    # =====================================================

    @property
    def analyzers(self) -> tuple[BaseAnalyzer, ...]:
        """
        Read-only view of registered analyzers.
        """

        return tuple(self._analyzers)

    @property
    def names(self) -> list[str]:
        """
        Names of all registered analyzers.
        """

        return [a.name for a in self._analyzers]

    def count(self) -> int:
        """
        Number of registered analyzers.
        """

        return len(self._analyzers)

    def clear(self) -> None:
        """
        Remove all registered analyzers.
        """

        self._analyzers.clear()


def build_default_registry() -> AnalyzerRegistry:
    registry = AnalyzerRegistry()
    registry.register_many(
        [
            RuntimeAnalyzer(),
            FilesystemAnalyzer(),
            NetworkAnalyzer(),
            ApplicationAnalyzer(),
            ProcessAnalyzer(),
            VCSAnalyzer(),
            ContainerAnalyzer(),
        ]
    )
    return registry