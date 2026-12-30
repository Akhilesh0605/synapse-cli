from synapsecli.semantic.analyzers.base import BaseAnalyzer
from synapsecli.semantic.capability_result import CapabilityResult
from synapsecli.semantic.parser.parsed_command import ParsedCommand


class ContainerAnalyzer(BaseAnalyzer):
    """
    Semantic analyzer for Docker commands.

    Docker commands are ``docker <verb> [args]`` or
    ``docker <group> <verb> [args]``.  The operation is identified from the
    leading command-path prefix; trailing positional arguments (image names,
    container ids, build contexts, compose services, ...) do not change the
    operation and must not turn a valid command into ``unknown``.

    Matching is prefix-based and ordered: read operations are checked before
    write operations.  Anything not recognised as a known read/write
    operation stays ``unknown`` and is therefore rejected downstream.
    """

    name = "ContainerAnalyzer"

    # Prefixes are matched against command.command_path (subcommand + args).
    # A longer, more specific prefix always wins because tuples are compared
    # element-by-element.
    _READ_PREFIXES = (
        ("ps",),
        ("images",),
        ("image", "ls"),
        ("container", "ls"),
        ("network", "ls"),
        ("volume", "ls"),
        ("inspect",),
        ("logs",),
        ("stats",),
        ("events",),
        ("compose", "ps"),
        ("compose", "logs"),
        ("compose", "config"),
    )

    _WRITE_PREFIXES = (
        ("run",),
        ("build",),
        ("pull",),
        ("push",),
        ("create",),
        ("start",),
        ("stop",),
        ("restart",),
        ("kill",),
        ("rm",),
        ("pause",),
        ("unpause",),
        ("container", "run"),
        ("container", "create"),
        ("container", "start"),
        ("container", "stop"),
        ("container", "kill"),
        ("container", "rm"),
        ("image", "build"),
        ("image", "pull"),
        ("image", "push"),
        ("image", "rm"),
        ("network", "create"),
        ("network", "rm"),
        ("volume", "create"),
        ("volume", "rm"),
        ("compose", "up"),
        ("compose", "down"),
        ("compose", "build"),
        ("compose", "pull"),
        ("compose", "push"),
        ("compose", "restart"),
        ("compose", "start"),
        ("compose", "stop"),
        ("compose", "exec"),
    )

    def matches(self, command: ParsedCommand) -> bool:
        return command.executable.lower() == "docker"

    @staticmethod
    def _matches_prefix(path: tuple[str, ...], prefixes) -> bool:
        for prefix in prefixes:
            if path[: len(prefix)] == prefix:
                return True
        return False

    def analyze(self, command: ParsedCommand) -> CapabilityResult:
        path = tuple(part.lower() for part in command.command_path)

        if self._matches_prefix(path, self._READ_PREFIXES):
            return CapabilityResult(
                capability="container.read",
                confidence=1.0,
                supported=True,
                reason=f"Recognized Docker read command: {' '.join(path)}.",
            )

        if self._matches_prefix(path, self._WRITE_PREFIXES):
            return CapabilityResult(
                capability="container.write",
                confidence=1.0,
                supported=True,
                reason=f"Recognized Docker write command: {' '.join(path)}.",
            )

        return CapabilityResult(
            capability="unknown",
            confidence=0.0,
            supported=False,
            reason=f"Unrecognized Docker command path: {' '.join(path) or '<none>'}.",
        )
