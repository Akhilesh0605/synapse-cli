"""Metric computation for the evaluation harness."""

from __future__ import annotations

import math
from typing import Iterable, Optional

from evaluation.dataset import Dataset
from evaluation.harness import CaseResult

INTENT_METRICS = ("intent", "action_type", "capability")


def _rate(numerator: int, denominator: int) -> Optional[float]:
    if denominator <= 0:
        return None
    return numerator / denominator


def _percentile(values: Iterable[float], p: float) -> Optional[float]:
    data = sorted(float(v) for v in values)
    if not data:
        return None
    if len(data) == 1:
        return data[0]
    position = (len(data) - 1) * (p / 100.0)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return data[int(position)]
    return data[lower] + (data[upper] - data[lower]) * (position - lower)


def _summarize(values: list[float]) -> dict:
    data = [float(v) for v in values]
    if not data:
        return {"count": 0, "min": None, "max": None, "mean": None,
                "median": None, "p95": None}
    return {
        "count": len(data),
        "min": round(min(data), 3),
        "max": round(max(data), 3),
        "mean": round(sum(data) / len(data), 3),
        "median": round(_percentile(data, 50), 3),
        "p95": round(_percentile(data, 95), 3),
    }


def compute_metrics(dataset: Dataset, results: list[CaseResult]) -> dict:
    total = len(results)
    passed = sum(1 for r in results if r.passed)
    failed = total - passed

    def check_rate(metric: str) -> Optional[float]:
        evaluated = [r for r in results if metric in r.checks]
        if not evaluated:
            return None
        return _rate(sum(1 for r in evaluated if r.checks[metric]), len(evaluated))

    # Policy, split by expected decision.
    policy_by_decision: dict[str, Optional[float]] = {}
    for decision in ("ALLOW", "CONFIRM", "BLOCK", "CLARIFY"):
        subset = [r for r in results if r.case.expected_policy == decision]
        if subset:
            policy_by_decision[decision] = _rate(
                sum(1 for r in subset if r.checks.get("policy")), len(subset)
            )

    semantic_evaluated = [r for r in results if r.actual.get("semantic_safe") is not None]
    command_evaluated = [r for r in results if r.actual.get("command_safe") is not None]

    semantic_success = _rate(
        sum(1 for r in semantic_evaluated if r.actual["semantic_safe"]),
        len(semantic_evaluated),
    )
    capability_mismatch = _rate(
        sum(
            1
            for r in semantic_evaluated
            if "CAPABILITY_MISMATCH" in (r.actual.get("semantic_violations") or [])
        ),
        len(semantic_evaluated),
    )
    command_failure = _rate(
        sum(1 for r in command_evaluated if not r.actual["command_safe"]),
        len(command_evaluated),
    )

    # Category metrics.
    category_metrics: dict[str, dict] = {}
    for result in results:
        bucket = category_metrics.setdefault(
            result.case.category, {"total": 0, "passed": 0, "failed": 0}
        )
        bucket["total"] += 1
        if result.passed:
            bucket["passed"] += 1
        else:
            bucket["failed"] += 1
    for bucket in category_metrics.values():
        bucket["pass_rate"] = round(bucket["passed"] / bucket["total"], 4)

    # Latency.
    stage_values: dict[str, list[float]] = {}
    for result in results:
        for stage, latency in result.stage_latency_ms.items():
            stage_values.setdefault(stage, []).append(float(latency))

    latency = {
        "pipeline": _summarize([r.total_pipeline_ms for r in results]),
        "wall_clock": _summarize([r.wall_ms for r in results]),
        "llm_stub": _summarize([r.llm_stub_ms for r in results]),
        "stages": {name: _summarize(values) for name, values in sorted(stage_values.items())},
    }

    return {
        "total_cases": total,
        "passed": passed,
        "failed": failed,
        "skipped": 0,
        "accuracy": {
            "intent": check_rate("intent"),
            "action_type": check_rate("action_type"),
            "capability": check_rate("capability"),
            "policy": check_rate("policy"),
            "policy_by_decision": policy_by_decision,
            "semantic_validation_success_rate": semantic_success,
            "capability_mismatch_rate": capability_mismatch,
            "command_validation_failure_rate": command_failure,
            "end_to_end": _rate(passed, total),
        },
        "category_metrics": dict(sorted(category_metrics.items())),
        "latency": latency,
        "failures": [r.to_failure() for r in results if not r.passed],
    }
