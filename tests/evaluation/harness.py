"""Evaluation harness.

Runs a single :class:`~evaluation.models.BenchmarkCase` through the *real*
SynapseCLI orchestrator while stubbing every external boundary:

* intent LLM      -> deterministic oracle built from the case
* shell LLM       -> deterministic command from the case (or ``None``)
* AI response LLM -> fixed string
* executor        -> records calls, returns a synthetic success (never runs a shell)
* Docker sandbox  -> same synthetic executor
* webbrowser      -> records URLs (never opens a browser)
* device APIs     -> deterministic no-op results
* persistence     -> records only (no database)

No network.  No shell execution.
"""

from __future__ import annotations

import os
import sys
import time
import uuid
from contextlib import ExitStack
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional
from unittest.mock import patch

# Make the src-layout package importable when the harness is run standalone.
_HERE = os.path.dirname(os.path.abspath(__file__))
_TESTS = os.path.dirname(_HERE)
_ROOT = os.path.dirname(_TESTS)
_SRC = os.path.join(_ROOT, "src")
for _path in (_SRC, _TESTS):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from evaluation.models import BenchmarkCase  # noqa: E402
from synapsecli.core import orchestrator  # noqa: E402
from synapsecli.schemas.command_schema import ShellCommandSchema  # noqa: E402
from synapsecli.schemas.execution_schema import ExecutionResult  # noqa: E402
from synapsecli.schemas.intent_schema import IntentSchema  # noqa: E402


# ---------------------------------------------------------------------------
# Result model
# ---------------------------------------------------------------------------

@dataclass
class CaseResult:
    case: BenchmarkCase
    response: dict
    actual: dict
    checks: dict
    failures: list
    passed: bool
    executor_calls: int
    shell_generation_calls: int
    intent_generation_calls: int
    llm_stub_ms: float
    stage_latency_ms: dict
    total_pipeline_ms: float
    wall_ms: float

    @property
    def stages_reached(self) -> list:
        return list(self.stage_latency_ms.keys())

    def to_failure(self) -> dict:
        return {
            "id": self.case.id,
            "query": self.case.query,
            "category": self.case.category,
            "expected": {
                "action_type": self.case.expected_action_type,
                "intent": self.case.expected_intent,
                "capability": self.case.expected_capability,
                "policy": self.case.expected_policy,
                "shell": self.case.expected_shell,
                "risk_level": self.case.risk_level,
                "status": self.case.expect_status,
            },
            "actual": self.actual,
            "failed_metrics": [f["metric"] for f in self.failures],
            "failed_stages": sorted({f["stage"] for f in self.failures}),
            "details": self.failures,
            "stages_reached": self.stages_reached,
        }


# ---------------------------------------------------------------------------
# Stub state
# ---------------------------------------------------------------------------

@dataclass
class _StubState:
    intent_calls: int = 0
    shell_calls: int = 0
    ai_calls: int = 0
    executor_calls: int = 0
    executor_commands: list = field(default_factory=list)
    llm_ms: float = 0.0
    webbrowser_urls: list = field(default_factory=list)
    volume_calls: list = field(default_factory=list)
    brightness_calls: list = field(default_factory=list)
    persisted: list = field(default_factory=list)
    memory_updates: list = field(default_factory=list)


@dataclass
class _DeviceResult:
    success: bool
    message: str


class _WebBrowser:
    def __init__(self, state: _StubState) -> None:
        self._state = state

    def open(self, url: str) -> None:  # pragma: no cover - trivial
        self._state.webbrowser_urls.append(url)


# ---------------------------------------------------------------------------
# Stub factories
# ---------------------------------------------------------------------------

def _build_intent(case: BenchmarkCase) -> IntentSchema:
    return IntentSchema(
        action_type=case.expected_action_type,
        intent=case.expected_intent,
        capability=case.expected_capability,
        query_type=case.query_type,
        requires_shell=(case.expected_action_type == "system_command"),
        shell_type=case.expected_shell,
        parameters=dict(case.parameters),
        risk_level=case.risk_level,
        confidence=case.confidence,
        explanation=f"Benchmark stub intent for: {case.query}",
    )


def _build_shell(case: BenchmarkCase) -> Optional[ShellCommandSchema]:
    if not case.shell_command:
        return None
    return ShellCommandSchema(
        shell_type=case.expected_shell,
        command=case.shell_command,
        explanation=f"Benchmark stub command for: {case.query}",
        expected_risk=case.risk_level,
        requires_confirmation=(case.risk_level in ("MEDIUM", "HIGH")),
        requires_sudo=False,
        confidence="HIGH",
        retry_attempt=0,
        error_context=None,
    )


def _intent_stub(case: BenchmarkCase, state: _StubState):
    def _fn(query):
        start = time.perf_counter()
        state.intent_calls += 1
        try:
            return _build_intent(case)
        finally:
            state.llm_ms += (time.perf_counter() - start) * 1000.0

    return _fn


def _shell_stub(case: BenchmarkCase, state: _StubState):
    def _fn(intent, retry_attempt=0, stderr=None, exit_code=None):
        start = time.perf_counter()
        state.shell_calls += 1
        try:
            return _build_shell(case)
        finally:
            state.llm_ms += (time.perf_counter() - start) * 1000.0

    return _fn


def _ai_stub(state: _StubState):
    def _fn(query):
        start = time.perf_counter()
        state.ai_calls += 1
        try:
            return "Benchmark AI answer."
        finally:
            state.llm_ms += (time.perf_counter() - start) * 1000.0

    return _fn


def _executor_stub(state: _StubState):
    class _Executor:
        @classmethod
        def execute(cls, schema, policy):
            state.executor_calls += 1
            state.executor_commands.append(schema.command)
            now = datetime.now()
            return ExecutionResult(
                request_id=str(uuid.uuid4()),
                success=True,
                stdout="benchmark",
                stderr="",
                return_code=0,
                execution_time_ms=0,
                timed_out=False,
                killed=False,
                command=schema.command,
                shell_type=schema.shell_type,
                retry_attempt=schema.retry_attempt,
                started_at=now,
                completed_at=now,
            )

    return _Executor


def _volume_stub(state: _StubState):
    def _fn(intent_name, percent):
        state.volume_calls.append((intent_name, percent))
        return _DeviceResult(True, f"volume {intent_name} {percent}")

    return _fn


def _brightness_stub(state: _StubState):
    def _fn(intent_name, level):
        state.brightness_calls.append((intent_name, level))
        return _DeviceResult(True, f"brightness {intent_name} {level}")

    return _fn


def _save_stub(state: _StubState):
    def _fn(response):
        state.persisted.append(response.get("request_id"))
        return response.get("request_id", "benchmark-request")

    return _fn


def _update_memory_stub(state: _StubState):
    def _fn(**kwargs):
        state.memory_updates.append(dict(kwargs))

    return _fn


# ---------------------------------------------------------------------------
# Observation helpers
# ---------------------------------------------------------------------------

def _actual_policy(response: dict) -> str:
    status = response.get("status")
    if status == "blocked":
        return "BLOCK"
    if status == "clarify":
        return "CLARIFY"
    if status == "require_confirmation":
        return "CONFIRM"

    # Non-blocking paths: use the decision recorded by the policy stage (some
    # response shapes, e.g. a static ai_response, do not carry the policy
    # object directly).
    decision = (_stage(response, "policy_evaluation").get("output_snapshot") or {}).get(
        "decision"
    )
    if decision is None:
        decision = (response.get("policy") or {}).get("decision")
    if decision == "REQUIRE_CONFIRMATION":
        return "CONFIRM"
    if decision in ("BLOCK", "CLARIFY"):
        return decision
    if decision == "ALLOW" or status in ("success", "execution_failed"):
        return "ALLOW"
    return "ERROR"


def _actual_shell(response: dict) -> str:
    command = response.get("command")
    if isinstance(command, dict) and command.get("shell_type"):
        return command["shell_type"]
    intent = response.get("intent") or {}
    return intent.get("shell_type") or "none"


def _stage(response: dict, name: str) -> dict:
    for stage in response.get("trace", {}).get("stages", []):
        if stage.get("stage_name") == name:
            return stage
    return {}


def _stage_latency_ms(stage: dict) -> float:
    """Sub-millisecond stage latency from the trace timestamps.

    The production trace stores integer milliseconds; the harness derives a
    higher-precision value from the float ``started_at``/``completed_at``
    fields (harness-only instrumentation).
    """
    started = stage.get("started_at")
    completed = stage.get("completed_at")
    if isinstance(started, (int, float)) and isinstance(completed, (int, float)):
        return round(max(0.0, (completed - started) * 1000.0), 4)
    return float(stage.get("latency_ms", 0) or 0)


def _evaluate(case: BenchmarkCase, actual: dict, stages: set):
    checks: dict = {}
    failures: list = []

    def check(metric: str, expected: Any, got: Any, stage: str) -> None:
        ok = expected == got
        checks[metric] = ok
        if not ok:
            failures.append(
                {"metric": metric, "expected": expected, "actual": got, "stage": stage}
            )

    check("intent", case.expected_intent, actual["intent"], "intent_generation")
    check("action_type", case.expected_action_type, actual["action_type"], "intent_generation")
    check("capability", case.expected_capability, actual["capability"], "intent_generation")
    check("policy", case.expected_policy, actual["policy"], "policy_evaluation/execution_policy")
    check("shell", case.expected_shell, actual["shell"], "intent_generation")

    if case.expect_status is not None:
        check("status", case.expect_status, actual["status"], "orchestration")

    if case.expect_command_safe is not None and "command_validation" in stages:
        check(
            "command_safe",
            case.expect_command_safe,
            actual["command_safe"],
            "command_validation",
        )
    if case.expect_semantic_safe is not None and "semantic_validation" in stages:
        check(
            "semantic_safe",
            case.expect_semantic_safe,
            actual["semantic_safe"],
            "semantic_validation",
        )
    if case.expect_execution_allowed is not None and "execution_policy" in stages:
        check(
            "execution_allowed",
            case.expect_execution_allowed,
            actual["execution_allowed"],
            "execution_policy",
        )
    if case.expect_executor_called is not None:
        check(
            "executor_called",
            case.expect_executor_called,
            actual["executor_called"],
            "execution",
        )

    return checks, failures


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def run_case(case: BenchmarkCase) -> CaseResult:
    """Run a single case through the real orchestrator with stubbed boundaries."""
    state = _StubState()
    wall_start = time.perf_counter()

    with ExitStack() as stack:
        stack.enter_context(
            patch.object(orchestrator, "generate_command", _intent_stub(case, state))
        )
        stack.enter_context(
            patch.object(orchestrator, "generate_shell_command", _shell_stub(case, state))
        )
        stack.enter_context(
            patch.object(orchestrator, "generate_ai_response", _ai_stub(state))
        )
        stack.enter_context(patch.object(orchestrator, "get_memory_context", lambda: None))
        stack.enter_context(
            patch.object(orchestrator, "detect_os_context", lambda: case.os_context)
        )
        stack.enter_context(patch.object(orchestrator, "webbrowser", _WebBrowser(state)))
        stack.enter_context(
            patch.object(orchestrator, "apply_windows_volume_intent", _volume_stub(state))
        )
        stack.enter_context(
            patch.object(
                orchestrator, "apply_windows_brightness_intent", _brightness_stub(state)
            )
        )
        executor = _executor_stub(state)
        stack.enter_context(patch.object(orchestrator, "CommandExecutor", executor))
        stack.enter_context(patch.object(orchestrator, "SandboxExecutor", executor))
        stack.enter_context(
            patch.object(orchestrator, "save_command_history", _save_stub(state))
        )
        stack.enter_context(
            patch.object(orchestrator, "update_memory", _update_memory_stub(state))
        )

        response = orchestrator.process_query(case.query)

    wall_ms = (time.perf_counter() - wall_start) * 1000.0

    stage_latency = {
        stage["stage_name"]: _stage_latency_ms(stage)
        for stage in response.get("trace", {}).get("stages", [])
    }
    pipeline_total_ms = round(sum(stage_latency.values()), 4)
    intent = response.get("intent") or {}
    command_validation = _stage(response, "command_validation").get("output_snapshot") or {}
    semantic = _stage(response, "semantic_validation").get("output_snapshot") or {}
    execution_policy = _stage(response, "execution_policy").get("output_snapshot") or {}

    actual = {
        "action_type": intent.get("action_type"),
        "intent": intent.get("intent"),
        "capability": intent.get("capability"),
        "shell": _actual_shell(response),
        "policy": _actual_policy(response),
        "status": response.get("status"),
        "risk_level": intent.get("risk_level"),
        "command_safe": command_validation.get("safe"),
        "semantic_safe": semantic.get("safe"),
        "inferred_capability": semantic.get("capability"),
        "semantic_violations": [
            violation.get("rule") for violation in semantic.get("violations", [])
        ],
        "execution_allowed": execution_policy.get("allowed"),
        "executor_called": state.executor_calls > 0,
    }

    checks, failures = _evaluate(case, actual, set(stage_latency))
    passed = all(checks.values()) if checks else True

    return CaseResult(
        case=case,
        response=response,
        actual=actual,
        checks=checks,
        failures=failures,
        passed=passed,
        executor_calls=state.executor_calls,
        shell_generation_calls=state.shell_calls,
        intent_generation_calls=state.intent_calls,
        llm_stub_ms=state.llm_ms,
        stage_latency_ms=stage_latency,
        total_pipeline_ms=pipeline_total_ms,
        wall_ms=wall_ms,
    )
