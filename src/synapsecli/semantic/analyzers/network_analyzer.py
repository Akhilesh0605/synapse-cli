from synapsecli.semantic.analyzers.base import BaseAnalyzer
from synapsecli.semantic.capability_result import CapabilityResult
from synapsecli.semantic.parser.parsed_command import ParsedCommand


class NetworkAnalyzer(BaseAnalyzer):
    name = "NetworkAnalyzer"

    _READ_COMMANDS = {
        "ping",
        "curl",
        "wget",
        "invoke-webrequest",
        "get-netipaddress",
        "get-netipconfiguration",
        "ipconfig",
        "ifconfig",
        "netstat",
        "nslookup",
        "tracert",
        "traceroute",
        "test-connection"
    }

    _WRITE_METHODS = {"post", "put", "patch", "delete"}
    _WRITE_FLAGS = {"-d", "--data", "--data-raw", "--data-binary", "--request", "-x", "--method", "-t", "--upload-file"}

    _NETWORK_NOUNS = {
        "connection",
        "netipaddress",
        "netipconfiguration",
        "netadapter",
        "netroute",
        "dnsclient",
        "dnsclientserveraddress",
        "netneighbor",
        "nettcpconnection",
        "netudpendpoint",
    }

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

        if executable in self._READ_COMMANDS:
            return True

        verb, noun = self.getPowerShellParts(executable)

        return noun is not None and noun in self._NETWORK_NOUNS

    def analyze(self, command: ParsedCommand) -> CapabilityResult:
        executable = command.executable.lower()

        if self._is_write_request(command):
            return CapabilityResult(
                capability="network.write",
                confidence=1.0,
                supported=True,
                reason=f"'{executable}' explicitly sends or modifies network state.",
            )

        verb, noun = self.getPowerShellParts(executable)

        if executable in self._READ_COMMANDS or (
            noun is not None and noun in self._NETWORK_NOUNS
        ):
            return CapabilityResult(
                capability="network.read",
                confidence=1.0,
                supported=True,
                reason=f"{executable} performs network inspection.",
            )

        return CapabilityResult(
            capability="unknown",
            confidence=0.0,
            supported=False,
            reason="NetworkAnalyzer could not classify the command.",
        )

    def _is_write_request(self, command: ParsedCommand) -> bool:
        flag_items = [(key.lower(), value) for key, value in command.flags.items()]

        for key, value in flag_items:
            if key in {"-method", "-x", "--request"} and isinstance(value, str) and value.lower() in self._WRITE_METHODS:
                return True
            if key in self._WRITE_FLAGS and value:
                return True

        tokens = [command.executable, *(command.arguments), *(str(v) for v in command.flags.values())]
        joined = " ".join(tokens).lower()
        return any(method in joined for method in (" post ", " put ", " patch ", " delete "))