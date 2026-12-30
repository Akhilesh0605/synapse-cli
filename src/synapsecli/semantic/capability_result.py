from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


class CapabilityResult(BaseModel):
    """
    Semantic understanding produced by an Analyzer.

    This object is the contract between:

        Analyzer
            ↓
        Semantic Validator
            ↓
        Execution Policy
            ↓
        Executor

    It NEVER decides execution policy.
    It only describes the detected command semantics.
    """

    # -------------------------------------------------
    # Core semantic classification
    # -------------------------------------------------

    capability: str = Field(
        ...,
        description="Normalized capability identifier.",
    )

    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Confidence score assigned by the analyzer.",
    )

    supported: bool = True

    reason: str | None = None

    # -------------------------------------------------
    # Consistency checks
    # -------------------------------------------------

    @model_validator(mode="after")
    def validate_result(self):
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be between 0.0 and 1.0")

        return self