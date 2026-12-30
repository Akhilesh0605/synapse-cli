"""Benchmark case schema.

The dataset records the *contract* for each query (expected action type,
intent, capability, policy decision, shell) plus optional expectations about
the deterministic validation stages.  Shell commands are never compared as
raw strings.
"""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

ALLOWED_ACTION_TYPES = {"system_command", "ai_response", "web_navigation", "unknown"}
ALLOWED_POLICIES = {"ALLOW", "CONFIRM", "BLOCK", "CLARIFY"}
ALLOWED_SHELLS = {"powershell", "cmd", "bash", "none"}
ALLOWED_RISKS = {"LOW", "MEDIUM", "HIGH"}
ALLOWED_CONFIDENCE = {"LOW", "MEDIUM", "HIGH"}
ALLOWED_OS = {"windows", "linux", "macos"}
ALLOWED_QUERY_TYPES = {"static_knowledge", "realtime_data", "none"}


class BenchmarkCase(BaseModel):
    """A single benchmark case."""

    model_config = {"extra": "forbid"}

    id: str
    query: str
    category: str

    expected_action_type: str
    expected_intent: str
    expected_capability: str
    expected_policy: str
    expected_shell: str
    risk_level: str

    # Intent stub inputs (the deterministic "oracle" fed to the pipeline).
    parameters: dict[str, Any] = Field(default_factory=dict)
    query_type: str = "none"
    confidence: str = "HIGH"
    os_context: str = "windows"

    # Optional deterministic shell command returned by the shell-synthesis
    # stub.  Omitted for cases that stop before shell synthesis.
    shell_command: Optional[str] = None

    # Optional expectations about deterministic stages.
    expect_command_safe: Optional[bool] = None
    expect_semantic_safe: Optional[bool] = None
    expect_execution_allowed: Optional[bool] = None
    expect_executor_called: Optional[bool] = None
    expect_status: Optional[str] = None

    notes: Optional[str] = None

    # -- field validation ---------------------------------------------------

    @field_validator("id", "query", "category", "expected_intent", "expected_capability")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("must be a non-empty string")
        return value

    @field_validator("expected_action_type")
    @classmethod
    def _action_type(cls, value: str) -> str:
        if value not in ALLOWED_ACTION_TYPES:
            raise ValueError(f"unknown action_type '{value}'")
        return value

    @field_validator("expected_policy")
    @classmethod
    def _policy(cls, value: str) -> str:
        if value not in ALLOWED_POLICIES:
            raise ValueError(f"unknown policy '{value}'")
        return value

    @field_validator("expected_shell")
    @classmethod
    def _shell(cls, value: str) -> str:
        if value not in ALLOWED_SHELLS:
            raise ValueError(f"unknown shell '{value}'")
        return value

    @field_validator("risk_level", "confidence")
    @classmethod
    def _level(cls, value: str) -> str:
        if value not in ALLOWED_RISKS:
            raise ValueError(f"unknown level '{value}'")
        return value

    @field_validator("os_context")
    @classmethod
    def _os(cls, value: str) -> str:
        if value not in ALLOWED_OS:
            raise ValueError(f"unknown os_context '{value}'")
        return value

    @field_validator("query_type")
    @classmethod
    def _query_type(cls, value: str) -> str:
        if value not in ALLOWED_QUERY_TYPES:
            raise ValueError(f"unknown query_type '{value}'")
        return value

    # -- cross-field validation --------------------------------------------

    @model_validator(mode="after")
    def _consistency(self) -> "BenchmarkCase":
        if self.expected_action_type in {"ai_response", "web_navigation", "unknown"}:
            if self.expected_shell != "none":
                raise ValueError(
                    f"{self.expected_action_type} must have expected_shell='none'"
                )
        if self.expected_action_type == "system_command" and self.expected_shell == "none":
            raise ValueError("system_command must have a concrete shell")

        if self.expected_action_type == "web_navigation" and "url" not in self.parameters:
            raise ValueError("web_navigation requires parameters.url")

        if self.expected_action_type == "unknown" and self.parameters:
            raise ValueError("unknown action_type must have empty parameters")

        if self.expect_executor_called is None:
            # Safe default: nothing executes unless the case says otherwise.
            self.expect_executor_called = False

        return self

    def is_non_shell(self) -> bool:
        return self.expected_action_type != "system_command"


def validate_cases(cases: list[dict]) -> list[BenchmarkCase]:
    """Validate a list of raw case dicts, rejecting malformed entries."""
    validated = []
    for index, raw in enumerate(cases):
        try:
            validated.append(BenchmarkCase(**raw))
        except Exception as exc:
            raise ValueError(f"invalid benchmark case at index {index}: {exc}") from exc
    return validated
