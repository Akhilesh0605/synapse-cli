import logging
import re
import shlex
from synapsecli.semantic.parser.parsed_command import ParsedCommand, ShellType


logger = logging.getLogger(__name__)

ENV_VAR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")

# Property access pattern after closing paren, e.g. ".Count" or ".Name"
PROPERTY_PATTERN = re.compile(r"^\.([A-Za-z_][A-Za-z0-9_]*)\s*(.*)")


class CommandParser:
    """
    Converts a raw shell command into a structured
    ParsedCommand object.

    NOTE:
    This parser NEVER performs semantic interpretation.
    It only extracts structure.
    """

    POWERSHELL_PROVIDERS = {
        "env": "Env",
        "variable": "Variable",
        "alias": "Alias",
        "function": "Function",
        "hklm": "Registry",
        "hkcu": "Registry",
        "cert": "Certificate",
        "wsman": "WSMan",
    }
    @classmethod
    def _extract_powershell_provider(
        cls, 
        executable: str, 
        subcommand: str | None,
        arguments: list[str],
    ) -> tuple[str | None, str | None]:
        r"""
        Detect PowerShell provider from subcommand OR arguments.
        
        CRITICAL: Must check BOTH subcommand and arguments because
        "Get-ChildItem Env:" parses as subcommand="Env:", not arguments.
        
        PowerShell syntax: Provider:Path or Provider:\Path
        
        Examples:
        - Get-ChildItem Env:           → ("Env", "Env:")
        - Get-Item HKLM:\Software      → ("Registry", "HKLM:\Software")
        - Get-Content C:\file.txt      → ("FileSystem", "C:\file.txt")
        """
        
        # Check subcommand first (this is where "Env:" ends up)
        if subcommand and ':' in subcommand:
            prefix = subcommand.split(':', 1)[0].lower().strip()
            
            # Check known providers
            if prefix in cls.POWERSHELL_PROVIDERS:
                provider = cls.POWERSHELL_PROVIDERS[prefix]
                return provider, subcommand
            
            # Check for drive letter (C:, D:, etc.)
            if len(prefix) == 1 and prefix.isalpha():
                return "FileSystem", subcommand
        
        # Check arguments as fallback
        if arguments:
            for arg in arguments:
                if ':' not in arg:
                    continue
                
                prefix = arg.split(':', 1)[0].lower().strip()
                
                if prefix in cls.POWERSHELL_PROVIDERS:
                    provider = cls.POWERSHELL_PROVIDERS[prefix]
                    return provider, arg
                
                if len(prefix) == 1 and prefix.isalpha():
                    return "FileSystem", arg
        
        return None, None


    @classmethod
    def _match_parentheses(cls, text: str, start: int = 0) -> int:
        """
        Simple parenthesis depth matcher, aware of quoted substrings so
        that parens inside "..." or '...' aren't counted as structural.
        Given an opening paren at position start, finds the index of the
        matching closing paren. Returns -1 if not found or start is invalid.

        No escape-character awareness (e.g. \\" inside a string) - that's
        deliberately out of scope for this lightweight preprocessing stage.
        """
        if start >= len(text) or text[start] != '(':
            return -1

        depth = 0
        in_single_quote = False
        in_double_quote = False

        for i in range(start, len(text)):
            char = text[i]

            if char == "'" and not in_double_quote:
                in_single_quote = not in_single_quote
            elif char == '"' and not in_single_quote:
                in_double_quote = not in_double_quote
            elif not in_single_quote and not in_double_quote:
                if char == '(':
                    depth += 1
                elif char == ')':
                    depth -= 1
                    if depth == 0:
                        return i
        return -1

    @classmethod
    def _split_pipeline(cls, text: str) -> list[str]:
        """
        Split a command string on pipeline boundaries (|) while respecting
        quoted strings and script blocks.

        Correctly handles:
          - Single and double quoted strings (parens/pipes inside quotes are not splits)
          - PowerShell script blocks {...} (pipes inside braces are not splits)
          - Nested braces (counts depth, only splits at top level)

        Examples:
          - "docker ps | Measure-Object" → ["docker ps", "Measure-Object"]
          - 'Where-Object {$_.Name -match "a|b"}' → ["Where-Object {$_.Name -match \"a|b\"}"]
          - 'echo "hello|world"' → ['echo "hello|world"']

        Returns:
            List of pipeline stages, each with leading/trailing whitespace preserved
            (caller is responsible for strip()).
        """
        stages = []
        current = []
        in_single_quote = False
        in_double_quote = False
        brace_depth = 0

        for char in text:
            if char == "'" and not in_double_quote:
                in_single_quote = not in_single_quote
                current.append(char)
            elif char == '"' and not in_single_quote:
                in_double_quote = not in_double_quote
                current.append(char)
            elif char == '{' and not in_single_quote and not in_double_quote:
                brace_depth += 1
                current.append(char)
            elif char == '}' and not in_single_quote and not in_double_quote:
                brace_depth -= 1
                current.append(char)
            elif (
                char == '|'
                and not in_single_quote
                and not in_double_quote
                and brace_depth == 0
            ):
                # Found a real pipeline boundary (not inside quotes or braces)
                stages.append(''.join(current))
                current = []
            else:
                current.append(char)

        if current:
            stages.append(''.join(current))

        return stages

    @classmethod
    def _preprocess(
        cls, command: str
    ) -> tuple[str, bool, str | None, str | None, list[str]]:
        """
        Lightweight preprocessing stage that runs before shlex.split().

        Order of operations (critical):
          1. Normalize (strip)
          2. Detect leading parenthesized expression with property access,
             and if found, unwrap "command" to the inner expression text
             (no early return - preprocessing always falls through to
             pipeline detection below, so future stages such as
             redirections can be layered on after this one)
          3. Split whatever "command" now is (original, or the unwrapped
             inner expression) on the first-level pipeline boundaries
             using a state-machine parser that respects quotes and braces

        Examples:
          - "(Get-ChildItem).Count" → is_expr=True, prop="Count", cmd="Get-ChildItem", expr_text="Get-ChildItem"
          - "(Get-ChildItem | Measure-Object).Count" → is_expr=True, cmd="Get-ChildItem", expr_text="Get-ChildItem | Measure-Object", pipeline_stages=["Measure-Object"]
          - 'echo "hello|world"' → pipeline_stages=[] (no split inside quotes)
          - 'Where-Object {$_.Name -match "a|b"}' → pipeline_stages=[] (no split inside braces)

        Returns:
            (command_to_parse, is_expression, property_access, expression_text, pipeline_stages)

        Does NOT interpret pipeline stages, does NOT classify commands,
        does NOT support nested expressions, command substitution,
        &&, ||, or redirections. It only preserves the information.
        """

        is_expression = False
        property_access = None
        expression_text = None

        command = command.strip()

        # An empty (or whitespace-only) command has no structure.  Return an
        # empty parse result instead of raising IndexError from the pipeline
        # split below.  Callers receive a ParsedCommand with executable="".
        if not command:
            return "", False, None, None, []

        # 1. Expression detection: (...).<property>
        #    Use the quote-aware parenthesis matcher so nested parens and
        #    quoted arguments inside the expression don't break detection.
        if command.startswith('('):
            close_idx = cls._match_parentheses(command, 0)
            if close_idx > 0:
                after_close = command[close_idx + 1:]
                prop_match = PROPERTY_PATTERN.match(after_close)
                if prop_match:
                    is_expression = True
                    property_access = prop_match.group(1)
                    inner_expr = command[1:close_idx].strip()
                    expression_text = inner_expr
                    command = inner_expr
                    # Deliberately no early return: fall through so the
                    # pipeline split below applies to the unwrapped inner
                    # command too, e.g. "(cmd | Measure-Object).Count".

        # 2. Pipeline detection - runs on whichever command survived step 1
        #    (the original command, or the unwrapped expression's inner
        #    command). Splits on the first-level "|" only, respecting
        #    quotes and braces.
        stages = cls._split_pipeline(command)
        primary_stage = stages.pop(0).strip() if stages else ""
        pipeline_stages = [stage.strip() for stage in stages if stage.strip()]

        return primary_stage, is_expression, property_access, expression_text, pipeline_stages

    @classmethod
    def parse(
        cls,
        command: str,
        shell_type: ShellType = ShellType.UNKNOWN,
    ) -> ParsedCommand:

        raw_command = command
        command = command.strip()

        (
            command,
            is_expression,
            property_access,
            expression_text,
            pipeline_stages,
        ) = cls._preprocess(command)

        # Safely tokenize; fall back to naive split on malformed input
        # (e.g. an unterminated quote) rather than letting the CLI crash.
        try:
            tokens = shlex.split(command)
        except ValueError as exc:
            logger.debug(
                "shlex.split failed for command=%r (%s); falling back to naive split",
                command,
                exc,
            )
            tokens = command.split()

        environment_variables = {}

        while tokens and ENV_VAR_RE.match(tokens[0]):
            key, value = tokens.pop(0).split("=", 1)
            environment_variables[key] = value

        executable = tokens.pop(0) if tokens else ""

        flags: dict[str, str | bool] = {}
        arguments: list[str] = []
        subcommand: str | None = None

        i = 0

        while i < len(tokens):

            token = tokens[i]
            # Flag
            if token.startswith(("-", "/")):

                # --key=value
                if "=" in token:

                    key, value = token.split("=", 1)
                    flags[key] = value

                # -m hello
                elif (
                    i + 1 < len(tokens)
                    and not tokens[i + 1].startswith(("-", "/"))
                ):

                    flags[token] = tokens[i + 1]
                    i += 1

                # --verbose
                else:

                    flags[token] = True

            else:
                if subcommand is None:
                    subcommand = token
                else:
                    arguments.append(token)

            i += 1

        powershell_provider, powershell_path = cls._extract_powershell_provider(
        executable, subcommand, arguments  # ← Pass ALL THREE
        )
        
        return ParsedCommand(
            executable=executable,
            subcommand=subcommand,
            arguments=arguments,
            flags=flags,
            environment_variables=environment_variables,
            shell_type=shell_type,
            raw_command=raw_command,
            is_expression=is_expression,
            property_access=property_access,
            expression_text=expression_text,
            pipeline_commands=pipeline_stages,
            powershell_provider=powershell_provider,  
            powershell_path=powershell_path,          
        )