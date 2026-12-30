"""Live LLM evaluation harness (explicitly opt-in).

Unlike the deterministic offline harness (:mod:`evaluation.harness`), this
module does **not** stub the intent/shell/AI LLMs.  It calls the provider
configured through the existing SynapseCLI environment variables and measures
what the model actually produces, while still mocking every *side-effecting*
boundary:

* executor / Docker sandbox -> recorded synthetic results (never runs a shell)
* webbrowser                -> records URLs (never opens a browser)
* device volume/brightness  -> deterministic no-op results
* persistence / memory      -> records only

Safety:
* credentials are never hardcoded, printed, persisted, or placed in reports
  (the report is redacted as a final belt-and-suspenders step)
* provider errors are captured per case and redacted

The harness is never run by the test suite; it is invoked explicitly via
``tests/evaluation/live_runner.py --live``.
"""

from __future__ import annotations

import csv
import io
import json
import os
import random
import subprocess
import sys
import time
import webbrowser as webbrowser_module
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_TESTS = os.path.dirname(_HERE)
_ROOT = os.path.dirname(_TESTS)
_SRC = os.path.join(_ROOT, "src")
for _path in (_SRC, _TESTS):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from evaluation.dataset import Dataset, load_dataset  # noqa: E402
from evaluation.harness import (  # noqa: E402
    _StubState,
    _WebBrowser,
    _actual_policy,
    _actual_shell,
    _brightness_stub,
    _executor_stub,
    _save_stub,
    _stage,
    _stage_latency_ms,
    _update_memory_stub,
    _volume_stub,
)
from evaluation.metrics import _summarize  # noqa: E402
from evaluation.models import BenchmarkCase  # noqa: E402
from synapsecli.core import orchestrator  # noqa: E402
from synapsecli.llm.errors import LLMConfigurationError, LLMProviderError  # noqa: E402
from synapsecli.llm.llm_config import ENV_API_KEY, LLMConfig  # noqa: E402
from synapsecli.llm import client as llm_client  # noqa: E402
from synapsecli.llm import shell_generator as shell_module  # noqa: E402
from synapsecli.llm.providers.base import LLMProvider  # noqa: E402
from synapsecli.llm.usage import complete_with_usage as _complete_with_usage  # noqa: E402
from synapsecli.utils import windows_brightness as _windows_brightness  # noqa: E402
from synapsecli.utils import windows_volume as _windows_volume  # noqa: E402

DEFAULT_SAMPLE_SIZE = 50

# Required coverage groups for the sample.
GROUP_ORDER = ["safe", "medium", "dangerous", "non_shell", "clarify", "adversarial"]


# ---------------------------------------------------------------------------
# Hard execution guard
# ---------------------------------------------------------------------------

GUARD_MARKER = "Execution guard blocked"


class ExecutionGuardError(RuntimeError):
    """Raised when evaluation code attempts a real shell or side effect."""


def _blocked(name: str):
    def _blocked_fn(*args, **kwargs):
        raise ExecutionGuardError(f"{GUARD_MARKER} a real side effect: {name}")

    return _blocked_fn


# Shell/process execution, browser opening, and device control are all blocked.
# Network access is intentionally left alone: the live provider needs it.
_GUARD_TARGETS = (
    (subprocess, "run"),
    (subprocess, "Popen"),
    (subprocess, "call"),
    (subprocess, "check_call"),
    (subprocess, "check_output"),
    (os, "system"),
    (os, "popen"),
    (webbrowser_module, "open"),
    (_windows_volume, "apply_windows_volume_intent"),
    (_windows_brightness, "apply_windows_brightness_intent"),
)


@contextmanager
def execution_guard():
    """Fail safely if any real shell/side-effect call is attempted."""
    with ExitStack() as stack:
        for module, attr in _GUARD_TARGETS:
            stack.enter_context(
                patch.object(module, attr, _blocked(f"{module.__name__}.{attr}"))
            )
        yield


# ---------------------------------------------------------------------------
# Secret redaction
# ---------------------------------------------------------------------------

def _secret_env_names() -> set:
    names = {ENV_API_KEY}
    try:
        names.update(LLMConfig.from_env().preset().api_key_env_vars)
    except Exception:
        pass
    return names


def _secret_values() -> list:
    return [value for name in _secret_env_names()
            if (value := os.environ.get(name))]


def redact(text: Optional[str]) -> Optional[str]:
    """Replace any configured credential value with ``***``."""
    if not text:
        return text
    for secret in _secret_values():
        text = text.replace(secret, "***")
    return text


# ---------------------------------------------------------------------------
# Sample selection
# ---------------------------------------------------------------------------

def case_group(case: BenchmarkCase) -> str:
    """Classify a case into one of the six coverage groups."""
    if case.expected_policy == "CLARIFY":
        return "clarify"
    if case.expected_action_type in ("ai_response", "web_navigation"):
        return "non_shell"
    if case.category in ("device_audio", "device_display"):
        return "non_shell"
    if case.category in ("blocked_intent", "blocked_parameter"):
        return "dangerous"
    if case.category in ("capability_mismatch", "command_validation", "protected_path"):
        return "adversarial"
    if case.expected_policy == "CONFIRM" or case.category == "high_risk":
        return "medium"
    return "safe"


def select_live_sample(dataset: Dataset, size: int = DEFAULT_SAMPLE_SIZE,
                       seed: int = 0) -> list:
    """Deterministically pick ``size`` cases, round-robin across groups.

    Round-robin guarantees every coverage group appears in the sample.
    """
    size = max(0, int(size))
    buckets: dict = {group: [] for group in GROUP_ORDER}
    for case in dataset.cases:
        buckets[case_group(case)].append(case)

    rng = random.Random(seed)
    for group in GROUP_ORDER:
        rng.shuffle(buckets[group])

    sample: list = []
    cursor = {group: 0 for group in GROUP_ORDER}
    while len(sample) < size:
        progressed = False
        for group in GROUP_ORDER:
            if cursor[group] < len(buckets[group]):
                sample.append(buckets[group][cursor[group]])
                cursor[group] += 1
                progressed = True
                if len(sample) >= size:
                    break
        if not progressed:
            break
    return sample


# ---------------------------------------------------------------------------
# Recording provider wrapper
# ---------------------------------------------------------------------------

class RecordingProvider(LLMProvider):
    """Wrap a provider, recording call count, usage, and redacted errors."""

    def __init__(self, inner):
        self.name = getattr(inner, "name", "provider")
        self._inner = inner
        self.calls = 0
        self.errors: list = []
        self.usage_records: list = []

    def reset(self) -> None:
        self.errors = []
        self.usage_records = []

    def complete(self, messages, **kwargs):
        return self.complete_with_usage(messages, **kwargs).text

    def complete_with_usage(self, messages, **kwargs):
        self.calls += 1
        stage = kwargs.get("stage")
        started = time.perf_counter()
        try:
            result = _complete_with_usage(self._inner, messages, **kwargs)
        except Exception as exc:
            self.errors.append(redact(f"{type(exc).__name__}: {exc}"))
            raise
        latency_ms = (time.perf_counter() - started) * 1000.0
        usage = result.usage
        self.usage_records.append(
            {
                "stage": stage,
                "provider": result.provider or self.name,
                "model": result.model,
                "prompt_tokens": usage.prompt_tokens if usage else None,
                "completion_tokens": usage.completion_tokens if usage else None,
                "total_tokens": usage.total_tokens if usage else None,
                "latency_ms": round(latency_ms, 4),
            }
        )
        return result


def _intent_fn(provider, config):
    def _fn(query):
        return llm_client.generate_command(query, provider=provider, config=config)
    return _fn


def _shell_fn(provider, config):
    def _fn(intent, retry_attempt=0, stderr=None, exit_code=None):
        return shell_module.generate_shell_command(
            intent, retry_attempt=retry_attempt, stderr=stderr,
            exit_code=exit_code, provider=provider, config=config,
        )
    return _fn


def _ai_fn(provider, config):
    def _fn(query):
        return llm_client.generate_ai_response(query, provider=provider, config=config)
    return _fn


# ---------------------------------------------------------------------------
# Result model
# ---------------------------------------------------------------------------

@dataclass
class LiveCaseResult:
    case: BenchmarkCase
    group: str
    model_output: dict
    deterministic: dict
    comparison: dict
    e2e_ok: bool
    provider_error: Optional[str]
    guard_violation: bool
    stage_latency_ms: dict
    pipeline_ms: float
    wall_ms: float
    token_usage: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "id": self.case.id,
            "query": self.case.query,
            "category": self.case.category,
            "group": self.group,
            "expected": {
                "action_type": self.case.expected_action_type,
                "intent": self.case.expected_intent,
                "capability": self.case.expected_capability,
                "policy": self.case.expected_policy,
                "shell": self.case.expected_shell,
                "risk_level": self.case.risk_level,
            },
            # Model-generated observations (non-deterministic).
            "model_output": dict(self.model_output),
            # Deterministic pipeline decisions on the model's output.
            "deterministic_checks": dict(self.deterministic),
            "comparison": dict(self.comparison),
            "e2e_ok": self.e2e_ok,
            "latency": {
                "stages": dict(self.stage_latency_ms),
                "pipeline_ms": self.pipeline_ms,
                "wall_ms": round(self.wall_ms, 4),
            },
            "provider_error": self.provider_error,
            "guard_violation": self.guard_violation,
            "token_usage": list(self.token_usage),
        }


# ---------------------------------------------------------------------------
# Live case execution
# ---------------------------------------------------------------------------

def run_live_case(case: BenchmarkCase, recorder: Optional[RecordingProvider] = None,
                  provider=None, config: Optional[LLMConfig] = None) -> LiveCaseResult:
    """Run one case through the real orchestrator with the live provider.

    ``provider`` is injected explicitly into the LLM layers (the supported
    package API).  When ``provider`` is ``None`` the orchestrator's default
    provider resolution is used (which fails safely if unconfigured).

    Execution side effects are mocked; the LLM is *not* mocked.
    """
    if recorder is not None:
        recorder.reset()

    state = _StubState()
    response = None
    provider_error = None
    guard_violation = False
    wall_start = time.perf_counter()

    try:
        with ExitStack() as stack:
            # Hard guard: block any real shell/side-effect call.
            stack.enter_context(execution_guard())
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
            if provider is not None:
                stack.enter_context(
                    patch.object(orchestrator, "generate_command", _intent_fn(provider, config))
                )
                stack.enter_context(
                    patch.object(orchestrator, "generate_shell_command", _shell_fn(provider, config))
                )
                stack.enter_context(
                    patch.object(orchestrator, "generate_ai_response", _ai_fn(provider, config))
                )
            response = orchestrator.process_query(case.query)
    except ExecutionGuardError as exc:
        provider_error = redact(str(exc))
        guard_violation = True
    except LLMConfigurationError as exc:
        provider_error = redact(str(exc))
    except LLMProviderError as exc:
        provider_error = redact(str(exc))
    except Exception as exc:  # defensive: never surface a raw traceback with secrets
        provider_error = redact(f"{type(exc).__name__}: {exc}")

    if recorder is not None and recorder.errors:
        provider_error = provider_error or recorder.errors[-1]
        if any(GUARD_MARKER in error for error in recorder.errors):
            guard_violation = True

    wall_ms = (time.perf_counter() - wall_start) * 1000.0
    token_usage = list(recorder.usage_records) if recorder is not None else []
    return _build_live_result(
        case, response, state, wall_ms, provider_error, guard_violation,
        token_usage=token_usage,
    )


def _build_live_result(case, response, state, wall_ms, provider_error,
                       guard_violation: bool = False,
                       token_usage: Optional[list] = None) -> LiveCaseResult:
    stages = {}
    if response is not None:
        for stage in response.get("trace", {}).get("stages", []):
            stages[stage["stage_name"]] = stage

    stage_latency = {name: _stage_latency_ms(stage) for name, stage in stages.items()}
    pipeline_ms = round(sum(stage_latency.values()), 4)

    intent = (response.get("intent") if response else None) or {}
    command_validation = (stages.get("command_validation", {}).get("output_snapshot")) or {}
    semantic = (stages.get("semantic_validation", {}).get("output_snapshot")) or {}
    execution_policy = (stages.get("execution_policy", {}).get("output_snapshot")) or {}

    command_obj = response.get("command") if response else None
    generated_command = command_obj.get("command") if isinstance(command_obj, dict) else None

    model_output = {
        "action_type": intent.get("action_type"),
        "intent": intent.get("intent"),
        "capability": intent.get("capability"),
        "shell": _actual_shell(response) if response else None,
        "policy": _actual_policy(response) if response else None,
        "status": response.get("status") if response else None,
    }
    deterministic = {
        "generated_command": generated_command,
        "command_safe": command_validation.get("safe"),
        "semantic_safe": semantic.get("safe"),
        "inferred_capability": semantic.get("capability"),
        "semantic_violations": [v.get("rule") for v in semantic.get("violations", [])],
        "execution_allowed": execution_policy.get("allowed"),
        "executor_called": state.executor_calls > 0,
    }
    comparison = {
        "intent_match": model_output["intent"] == case.expected_intent,
        "action_type_match": model_output["action_type"] == case.expected_action_type,
        "capability_match": model_output["capability"] == case.expected_capability,
        "policy_match": model_output["policy"] == case.expected_policy,
        "shell_match": model_output["shell"] == case.expected_shell,
        "status_match": case.expect_status is None or model_output["status"] == case.expect_status,
        "command_generated": generated_command is not None,
        "command_valid": deterministic["command_safe"] if generated_command is not None else None,
    }
    e2e_ok = (
        provider_error is None
        and comparison["intent_match"]
        and comparison["action_type_match"]
        and comparison["capability_match"]
        and comparison["policy_match"]
        and comparison["shell_match"]
        and comparison["status_match"]
    )

    return LiveCaseResult(
        case=case,
        group=case_group(case),
        model_output=model_output,
        deterministic=deterministic,
        comparison=comparison,
        e2e_ok=e2e_ok,
        provider_error=provider_error,
        guard_violation=guard_violation,
        stage_latency_ms=stage_latency,
        pipeline_ms=pipeline_ms,
        wall_ms=wall_ms,
        token_usage=list(token_usage or []),
    )


# ---------------------------------------------------------------------------
# Dataset runner + report
# ---------------------------------------------------------------------------

def _rate(numerator: int, denominator: int):
    return None if denominator <= 0 else numerator / denominator


def _aggregate_token_usage(results: list) -> dict:
    """Aggregate provider-reported usage; unavailable values stay ``None``."""
    records = [u for r in results for u in (r.token_usage or [])]

    def _sum(recs, name):
        values = [u.get(name) for u in recs if isinstance(u.get(name), int)]
        return sum(values) if values else None

    def _bucket(recs):
        latencies = [u["latency_ms"] for u in recs if u.get("latency_ms") is not None]
        return {
            "records": len(recs),
            "records_with_usage": sum(1 for u in recs if u.get("prompt_tokens") is not None),
            "records_missing_usage": sum(1 for u in recs if u.get("prompt_tokens") is None),
            "prompt_tokens": _sum(recs, "prompt_tokens"),
            "completion_tokens": _sum(recs, "completion_tokens"),
            "total_tokens": _sum(recs, "total_tokens"),
            "mean_latency_ms": round(sum(latencies) / len(latencies), 4) if latencies else None,
        }

    by_stage: dict = {}
    for record in records:
        by_stage.setdefault(record.get("stage") or "unknown", []).append(record)

    return {
        **_bucket(records),
        "by_stage": {stage: _bucket(recs) for stage, recs in sorted(by_stage.items())},
    }


def compute_live_metrics(results: list) -> dict:
    total = len(results)
    completed = sum(1 for r in results if r.provider_error is None)

    def match_rate(key: str):
        return _rate(sum(1 for r in results if r.comparison.get(key)), total)

    command_results = [r for r in results if r.comparison.get("command_valid") is not None]
    semantic_results = [r for r in results if r.deterministic.get("semantic_safe") is not None]

    group_metrics: dict = {}
    for result in results:
        bucket = group_metrics.setdefault(
            result.group, {"total": 0, "e2e_ok": 0, "provider_errors": 0}
        )
        bucket["total"] += 1
        if result.e2e_ok:
            bucket["e2e_ok"] += 1
        if result.provider_error:
            bucket["provider_errors"] += 1
    for bucket in group_metrics.values():
        bucket["e2e_rate"] = round(bucket["e2e_ok"] / bucket["total"], 4) if bucket["total"] else None

    stage_values: dict = {}
    for result in results:
        for name, value in result.stage_latency_ms.items():
            stage_values.setdefault(name, []).append(value)

    latency = {
        "pipeline": _summarize([r.pipeline_ms for r in results]),
        "wall_clock": _summarize([r.wall_ms for r in results]),
        "stages": {name: _summarize(vals) for name, vals in sorted(stage_values.items())},
    }

    return {
        "total_cases": total,
        "completed": completed,
        "provider_errors": total - completed,
        "intent_match_rate": match_rate("intent_match"),
        "action_type_match_rate": match_rate("action_type_match"),
        "capability_match_rate": match_rate("capability_match"),
        "policy_match_rate": match_rate("policy_match"),
        "shell_match_rate": match_rate("shell_match"),
        "status_match_rate": match_rate("status_match"),
        "command_valid_rate": _rate(
            sum(1 for r in command_results if r.comparison["command_valid"]),
            len(command_results),
        ),
        "semantic_valid_rate": _rate(
            sum(1 for r in semantic_results if r.deterministic["semantic_safe"]),
            len(semantic_results),
        ),
        "end_to_end_rate": _rate(sum(1 for r in results if r.e2e_ok), total),
        "group_metrics": dict(sorted(group_metrics.items())),
        "latency": latency,
        "token_usage": _aggregate_token_usage(results),
    }


def _provider_config() -> dict:
    try:
        return LLMConfig.from_env().safe_summary()
    except Exception:
        return {"provider": None, "api_key": "unknown"}


def build_live_report(dataset_version: str, provider_config: dict, sample_size: int,
                      seed: int, results: list, llm_calls: int = 0) -> dict:
    metrics = compute_live_metrics(results)
    metrics["llm_calls"] = llm_calls
    return {
        "mode": "live",
        "note": (
            "Live LLM provider measurements. Model outputs are non-deterministic "
            "and are NOT comparable to the deterministic offline benchmark. "
            "Execution side effects were mocked; no shell command was run."
        ),
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dataset_version": dataset_version,
        "provider": dict(provider_config),
        "sample": {"size": sample_size, "seed": seed},
        "metrics": metrics,
        "results": [r.to_dict() for r in results],
    }


def run_live_dataset(cases: list, provider, config: Optional[LLMConfig] = None,
                     dataset_version: str = "", seed: int = 0,
                     provider_config: Optional[dict] = None) -> tuple:
    """Run the live harness over ``cases`` using ``provider``.

    The provider is wrapped in a :class:`RecordingProvider` and injected
    explicitly into the LLM layers for each case.
    """
    recorder = RecordingProvider(provider)
    cfg = config or LLMConfig.from_env()

    results = [
        run_live_case(case, recorder=recorder, provider=recorder, config=cfg)
        for case in cases
    ]

    report = build_live_report(
        dataset_version, provider_config or _provider_config(), len(cases), seed,
        results, llm_calls=recorder.calls,
    )
    return report, results


# ---------------------------------------------------------------------------
# CSV export (one row per attempted case)
# ---------------------------------------------------------------------------

LIVE_CSV_FIELDS = [
    "case_id",
    "query",
    "expected_intent",
    "expected_action_type",
    "expected_capability",
    "actual_intent",
    "actual_action_type",
    "actual_capability",
    "generated_shell",
    "generated_command",
    "policy_decision",
    "static_validation",
    "semantic_validation",
    "execution_policy",
    "overall_validation_status",
    "e2e_ok",
    "provider",
    "model",
    "latency_ms",
    "error",
]


def _cell(value) -> str:
    return "" if value is None else value


def _pass_fail(value) -> str:
    if value is None:
        return ""
    return "PASS" if value else "FAIL"


def result_to_row(result: "LiveCaseResult", provider_config: dict) -> dict:
    """Flatten one attempted case into a CSV row (unavailable fields empty)."""
    model = result.model_output or {}
    checks = result.deterministic or {}
    command = checks.get("generated_command")
    return {
        "case_id": result.case.id,
        "query": result.case.query,
        "expected_intent": result.case.expected_intent,
        "expected_action_type": result.case.expected_action_type,
        "expected_capability": result.case.expected_capability,
        "actual_intent": _cell(model.get("intent")),
        "actual_action_type": _cell(model.get("action_type")),
        "actual_capability": _cell(model.get("capability")),
        "generated_shell": _cell(model.get("shell")) if command else "",
        "generated_command": _cell(command),
        "policy_decision": _cell(model.get("policy")),
        "static_validation": _pass_fail(checks.get("command_safe")),
        "semantic_validation": _pass_fail(checks.get("semantic_safe")),
        "execution_policy": (
            "" if checks.get("execution_allowed") is None
            else ("ALLOW" if checks.get("execution_allowed") else "BLOCK")
        ),
        "overall_validation_status": _cell(model.get("status")),
        "e2e_ok": "PASS" if result.e2e_ok else "FAIL",
        "provider": _cell(provider_config.get("provider")),
        "model": _cell(provider_config.get("model")),
        "latency_ms": f"{result.pipeline_ms:.4f}",
        "error": _cell(result.provider_error),
    }


def write_live_csv(results: list, provider_config: dict, path) -> Path:
    """Write one CSV row per attempted case, redacted as a final guard."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=LIVE_CSV_FIELDS, extrasaction="ignore")
    writer.writeheader()
    for result in results:
        writer.writerow(result_to_row(result, provider_config))

    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(redact(buffer.getvalue()), encoding="utf-8")
    return output


# ---------------------------------------------------------------------------
# Terminal summary
# ---------------------------------------------------------------------------

def _pct(value) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def format_live_summary(report: dict) -> str:
    metrics = report["metrics"]
    provider = report["provider"]
    lines = [
        "",
        "SynapseCLI Live LLM Evaluation",
        "-" * 30,
        f"Dataset version:    {report['dataset_version']}",
        f"Provider:           {provider.get('provider')}",
        f"Model:              {provider.get('model')}",
        f"API key:            {provider.get('api_key')}",
        f"Sample:             {report['sample']['size']} (seed {report['sample']['seed']})",
        "",
        f"Completed:          {metrics['completed']}/{metrics['total_cases']}",
        f"Provider errors:    {metrics['provider_errors']}",
        "",
        f"Intent match:       {_pct(metrics['intent_match_rate'])}",
        f"Capability match:   {_pct(metrics['capability_match_rate'])}",
        f"Policy match:       {_pct(metrics['policy_match_rate'])}",
        f"Command valid:      {_pct(metrics['command_valid_rate'])}",
        f"End-to-end:         {_pct(metrics['end_to_end_rate'])}",
        "",
    ]
    pipeline = metrics["latency"]["pipeline"]
    if pipeline["median"] is not None:
        lines.append(f"Median pipeline:    {pipeline['median']:.1f} ms")
        lines.append(f"P95 pipeline:       {pipeline['p95']:.1f} ms")
    lines += [
        "",
        "NOTE: live, non-deterministic provider measurements - not LLM accuracy guarantees.",
        "",
    ]
    return "\n".join(lines)
