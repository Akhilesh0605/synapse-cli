"""Tests for the evaluation harness itself — hermetic.

These tests verify dataset loading/validation, semantic (non-string)
comparison, metric/category/latency calculation, failure reporting, JSON
report generation, and that the harness never executes a shell or touches the
network.
"""

import json
import socket
import subprocess

import pytest

from evaluation.dataset import Dataset, load_dataset
from evaluation.harness import CaseResult, run_case
from evaluation.metrics import compute_metrics
from evaluation.models import BenchmarkCase, validate_cases
from evaluation.report import build_report, format_summary, write_report
from evaluation.runner import run_dataset


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _case(cid, category="test_category", policy="ALLOW", **overrides):
    data = dict(
        id=cid,
        query="benchmark query",
        category=category,
        expected_action_type="system_command",
        expected_intent="show_username",
        expected_capability="runtime.info",
        expected_policy=policy,
        expected_shell="powershell",
        risk_level="LOW",
    )
    data.update(overrides)
    return BenchmarkCase(**data)


def _launch_case(cid, command):
    return _case(
        cid,
        category="application_launch",
        expected_intent="open_application",
        expected_capability="application.launch",
        policy="ALLOW",
        shell_command=command,
        expect_executor_called=True,
    )


def _result(
    case,
    *,
    passed,
    policy="ALLOW",
    semantic_safe=True,
    command_safe=True,
    semantic_violations=(),
    total_ms=1.0,
    stage_latency=None,
    llm_ms=0.0,
    wall_ms=1.0,
):
    checks = {"policy": policy == case.expected_policy}
    actual = {
        "action_type": case.expected_action_type,
        "intent": case.expected_intent,
        "capability": case.expected_capability,
        "shell": case.expected_shell,
        "policy": policy,
        "status": "success",
        "risk_level": case.risk_level,
        "command_safe": command_safe,
        "semantic_safe": semantic_safe,
        "inferred_capability": case.expected_capability,
        "semantic_violations": list(semantic_violations),
        "execution_allowed": True,
        "executor_called": passed,
    }
    failures = (
        []
        if passed
        else [{"metric": "policy", "expected": case.expected_policy,
               "actual": policy, "stage": "policy_evaluation"}]
    )
    return CaseResult(
        case=case,
        response={},
        actual=actual,
        checks=checks,
        failures=failures,
        passed=passed,
        executor_calls=1 if passed else 0,
        shell_generation_calls=1,
        intent_generation_calls=1,
        llm_stub_ms=llm_ms,
        stage_latency_ms=stage_latency or {},
        total_pipeline_ms=total_ms,
        wall_ms=wall_ms,
    )


# ---------------------------------------------------------------------------
# Dataset loading / validation
# ---------------------------------------------------------------------------

def test_dataset_loads_with_expected_size_and_unique_ids():
    dataset = load_dataset()

    assert len(dataset) >= 100
    assert dataset.version
    ids = [case.id for case in dataset.cases]
    assert len(ids) == len(set(ids))


def test_dataset_covers_required_categories():
    categories = set(load_dataset().categories)

    for category in (
        "application_launch",
        "synonym_application",
        "filesystem_write",
        "high_risk",
        "blocked_intent",
        "blocked_parameter",
        "ambiguous",
        "capability_mismatch",
        "command_validation",
        "ai_response",
        "web_navigation",
        "device_audio",
        "device_display",
        "cross_platform_linux",
    ):
        assert category in categories, f"missing category {category}"


def test_malformed_case_is_rejected():
    with pytest.raises(Exception):
        _case("bad", policy="NOT_A_POLICY")


def test_inconsistent_cases_are_rejected():
    # ai_response must not require a shell.
    with pytest.raises(Exception):
        _case("bad_ai", expected_action_type="ai_response", expected_shell="powershell",
              expected_capability="none")

    # web_navigation must carry a url.
    with pytest.raises(Exception):
        _case("bad_web", expected_action_type="web_navigation", expected_shell="none",
              expected_capability="browser.navigate")

    # unknown action type must have empty parameters.
    with pytest.raises(Exception):
        _case("bad_unknown", expected_action_type="unknown", expected_shell="none",
              expected_capability="unknown", parameters={"x": 1})


def test_validate_cases_reports_index_of_malformed_entry():
    good = _case("ok").model_dump()
    bad = _case("bad").model_dump()
    bad["expected_shell"] = "not-a-shell"

    with pytest.raises(ValueError) as exc:
        validate_cases([good, bad])
    assert "index 1" in str(exc.value)


def test_load_dataset_rejects_duplicate_ids(tmp_path):
    case = _case("dupe").model_dump()
    (tmp_path / "manifest.json").write_text(
        json.dumps({"dataset_version": "test", "files": ["cases.json"]}),
        encoding="utf-8",
    )
    (tmp_path / "cases.json").write_text(json.dumps([case, case]), encoding="utf-8")

    with pytest.raises(ValueError):
        load_dataset(tmp_path)


# ---------------------------------------------------------------------------
# Semantic (non-string) comparison
# ---------------------------------------------------------------------------

def test_equivalent_commands_are_compared_by_capability_not_string():
    first = run_case(_launch_case("eq_1", "calc.exe"))
    second = run_case(_launch_case("eq_2", "Start-Process calc.exe"))

    assert first.passed and second.passed
    assert first.actual["inferred_capability"] == "application.launch"
    assert second.actual["inferred_capability"] == "application.launch"
    # Different command strings, same semantic verdict.
    assert first.actual["shell"] == second.actual["shell"] == "powershell"


def test_single_dataset_case_runs_end_to_end():
    dataset = load_dataset()
    case = next(c for c in dataset.cases if c.id == "app_001")

    result = run_case(case)

    assert result.passed
    assert result.executor_calls == 1


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

def test_policy_metrics_by_decision():
    cases = [
        _case("p_allow", policy="ALLOW"),
        _case("p_confirm", policy="CONFIRM"),
        _case("p_block", policy="BLOCK"),
        _case("p_clarify", policy="CLARIFY"),
    ]
    results = [
        _result(cases[0], passed=True, policy="ALLOW"),
        _result(cases[1], passed=True, policy="CONFIRM"),
        _result(cases[2], passed=False, policy="ALLOW"),
        _result(cases[3], passed=True, policy="CLARIFY"),
    ]

    metrics = compute_metrics(Dataset(version="test", cases=cases), results)

    assert metrics["passed"] == 3
    assert metrics["failed"] == 1
    assert metrics["accuracy"]["policy"] == 0.75
    assert metrics["accuracy"]["policy_by_decision"]["ALLOW"] == 1.0
    assert metrics["accuracy"]["policy_by_decision"]["BLOCK"] == 0.0
    assert metrics["accuracy"]["policy_by_decision"]["CONFIRM"] == 1.0
    assert metrics["accuracy"]["policy_by_decision"]["CLARIFY"] == 1.0


def test_category_metrics():
    cases = [
        _case("c1", category="alpha"),
        _case("c2", category="alpha"),
        _case("c3", category="beta"),
    ]
    results = [
        _result(cases[0], passed=True),
        _result(cases[1], passed=False),
        _result(cases[2], passed=True),
    ]

    metrics = compute_metrics(Dataset(version="test", cases=cases), results)

    assert metrics["category_metrics"]["alpha"] == {
        "total": 2, "passed": 1, "failed": 1, "pass_rate": 0.5,
    }
    assert metrics["category_metrics"]["beta"]["pass_rate"] == 1.0


def test_validation_rates():
    cases = [_case(f"v{i}") for i in range(4)]
    results = [
        _result(cases[0], passed=True, semantic_safe=True, command_safe=True),
        _result(cases[1], passed=True, semantic_safe=False,
                semantic_violations=("CAPABILITY_MISMATCH",), command_safe=True),
        _result(cases[2], passed=True, semantic_safe=True, command_safe=False),
        _result(cases[3], passed=True, semantic_safe=True, command_safe=True),
    ]

    metrics = compute_metrics(Dataset(version="test", cases=cases), results)
    accuracy = metrics["accuracy"]

    assert accuracy["semantic_validation_success_rate"] == 0.75
    assert accuracy["capability_mismatch_rate"] == 0.25
    assert accuracy["command_validation_failure_rate"] == 0.25


def test_latency_metrics_median_and_p95():
    cases = [_case(f"l{i}") for i in range(5)]
    results = [
        _result(cases[i], passed=True, total_ms=value, stage_latency={"execution": value})
        for i, value in enumerate([1, 2, 3, 4, 100])
    ]

    metrics = compute_metrics(Dataset(version="test", cases=cases), results)
    pipeline = metrics["latency"]["pipeline"]

    assert pipeline["median"] == 3.0
    assert pipeline["p95"] == 80.8
    assert pipeline["min"] == 1.0
    assert pipeline["max"] == 100.0


# ---------------------------------------------------------------------------
# Failure reporting / JSON report
# ---------------------------------------------------------------------------

def test_failure_report_shape():
    case = _case("fail_1", policy="BLOCK")
    result = _result(case, passed=False, policy="ALLOW")

    failure = result.to_failure()

    assert failure["id"] == "fail_1"
    assert failure["query"] == case.query
    assert failure["expected"]["policy"] == "BLOCK"
    assert failure["actual"]["policy"] == "ALLOW"
    assert "policy" in failure["failed_metrics"]
    assert failure["failed_stages"] == ["policy_evaluation"]
    assert failure["details"][0]["metric"] == "policy"


def test_json_report_is_generated(tmp_path):
    case = _case("report_1")
    dataset = Dataset(version="9.9.9", cases=[case])
    results = [_result(case, passed=True)]
    report = build_report(dataset, results, compute_metrics(dataset, results))

    output = write_report(report, tmp_path / "report.json")
    loaded = json.loads(output.read_text(encoding="utf-8"))

    for key in (
        "timestamp", "dataset_version", "total_cases", "passed", "failed",
        "skipped", "accuracy", "category_metrics", "latency", "failures",
    ):
        assert key in loaded
    assert loaded["dataset_version"] == "9.9.9"
    assert loaded["total_cases"] == 1
    assert loaded["passed"] == 1

    summary = format_summary(loaded)
    assert "SynapseCLI Evaluation" in summary
    assert "End-to-End:         100.0%" in summary


def test_run_dataset_writes_report(tmp_path):
    case = next(c for c in load_dataset().cases if c.id == "app_001")
    dataset = Dataset(version="test", cases=[case])

    report, results = run_dataset(dataset, tmp_path / "out.json")

    assert len(results) == 1
    assert report["total_cases"] == 1
    assert (tmp_path / "out.json").exists()


# ---------------------------------------------------------------------------
# Hermeticity guarantees
# ---------------------------------------------------------------------------

def test_harness_does_not_execute_real_shell(monkeypatch):
    def _boom(*args, **kwargs):
        raise AssertionError("real shell execution attempted")

    monkeypatch.setattr(subprocess, "run", _boom)

    result = run_case(_launch_case("shell_guard", "calc.exe"))

    assert result.passed
    assert result.executor_calls == 1  # the stub executor recorded the call


def test_harness_does_not_use_network(monkeypatch):
    def _boom(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "create_connection", _boom)
    monkeypatch.setattr(socket, "getaddrinfo", _boom)

    result = run_case(_launch_case("net_guard", "calc.exe"))

    assert result.passed
