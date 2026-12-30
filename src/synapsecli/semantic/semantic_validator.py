from __future__ import annotations

from synapsecli.schemas.command_schema import ShellCommandSchema
from synapsecli.schemas.intent_schema import IntentSchema

from synapsecli.semantic.parser.command_parser import CommandParser
from synapsecli.semantic.analyzer_registry import AnalyzerRegistry

from synapsecli.semantic.semantic_result import (
    SemanticValidationResult,
    SemanticViolation,
)


class SemanticValidator:
    """
    Semantic validation pipeline.

    Responsibilities
    ----------------
    1. Parse the generated shell command.
    2. Resolve the correct analyzer.
    3. Infer command capability.
    4. Verify analyzer confidence.
    5. Compare inferred capability against the
       capability requested by the Intent Layer.
    6. Produce a semantic validation result.

    This class NEVER:
    - Executes commands.
    - Contains command-specific logic.
    - Contains Git/Docker/Filesystem knowledge.
    """

    MIN_CONFIDENCE = 0.5

    def __init__(
        self,
        registry: AnalyzerRegistry | None = None,
    ) -> None:

        from synapsecli.semantic.analyzer_registry import build_default_registry

        self._registry = registry or build_default_registry()

    # --------------------------------------------------

    def validate(
        self,
        intent: IntentSchema,
        command: ShellCommandSchema,
    ) -> SemanticValidationResult:

        violations: list[SemanticViolation] = []

        # --------------------------------------------------
        # Parse generated shell command
        # --------------------------------------------------

        parsed_command = CommandParser.parse(
            command.command,
            shell_type=command.shell_type,
        )

        # --------------------------------------------------
        # Resolve analyzer
        # --------------------------------------------------

        analyzer = self._registry.find(
            parsed_command
        )

        # --------------------------------------------------
        # Perform semantic analysis
        # --------------------------------------------------

        capability = analyzer.analyze(parsed_command)

        # --------------------------------------------------
        # Analyzer rejected command
        # --------------------------------------------------

        if capability.confidence < self.MIN_CONFIDENCE:

            violations.append(

                SemanticViolation(

                    rule="LOW_CONFIDENCE",

                    reason="low_confidence",

                )
            )

        # --------------------------------------------------
        # Capability mismatch
        # --------------------------------------------------

        if intent.capability != capability.capability:

            violations.append(

                SemanticViolation(

                    rule="CAPABILITY_MISMATCH",

                    reason=(
                        f"Intent requires '{intent.capability}' but semantic analysis inferred '{capability.capability}'."
                    ),

                )
            )

        # --------------------------------------------------

        return SemanticValidationResult(
            safe=not violations,
            violations=violations,
            base_command=parsed_command.executable,
            capability=capability.capability,
            analyzer=analyzer.name,
            confidence=capability.confidence,
            supported=capability.supported,
        )