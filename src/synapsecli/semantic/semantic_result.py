from typing import List
from pydantic import BaseModel, Field


class SemanticViolation(BaseModel):
    """
    Represents a semantic validation failure.
    """

    rule: str
    reason: str


class SemanticValidationResult(BaseModel):
    """
    Result produced by the semantic validation stage.

    This object is consumed by the orchestrator before
    execution policy evaluation.
    """

    # Overall decision
    safe: bool

    # Validation issues
    violations: List[SemanticViolation] = Field(default_factory=list)

    # Parsed command information
    base_command: str

    # Semantic information
    capability: str | None = None

    analyzer: str

    confidence: float

    supported: bool