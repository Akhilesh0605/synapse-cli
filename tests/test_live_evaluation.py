"""Tests for the opt-in live LLM evaluation harness.

Every test uses a mocked provider — no real network calls are made.  The
offline harness/dataset are untouched.
"""

import csv
import json
import os
import subprocess
import sys
import webbrowser
from pathlib import Path

import pytest

from evaluation import live_runner
from evaluation.dataset import Dataset, load_dataset
from evaluation.live import (
    GROUP_ORDER,
    LIVE_CSV_FIELDS,
    ExecutionGuardError,
    build_live_report,
    case_group,
    execution_guard,
    run_live_case,
    run_live_dataset,
    select_live_sample,
    write_live_csv,
)
from synapsecli.llm.errors import LLMProviderError
from synapsecli.llm.llm_config import LLMConfig
from synapsecli.llm.provider_factory import reset_default_provider
from synapsecli.llm.providers.base import LLMProvider


# ---------------------------------------------------------------------------
# Mocked provider + payload helpers
# ---------------------------------------------------------------------------

class FakeLiveProvider(LLMProvider):
    name = "fake-live"

    def __init__(self, intent, shell=None, error=None):
        self.intent = intent
        self.shell = shell
        self.error = error
        self.calls = []

    def complete(self, messages, **kwargs):
        system = messages[0]["content"]
        self.calls.append(system)
        if self.error is not None:
            raise self.error
        if "Intent Intelligence Layer" in system:
            return json.dumps(self.intent)
        if "Shell Synthesis Engine" in system:
            if self.shell is None:
                raise LLMProviderError("simulated shell failure")
            return json.dumps(self.shell)
        return "fake answer"


def _intent_payload(case):
    return {
        "action_type": case.expected_action_type,
        "intent": case.expected_intent,
        "capability": case.expected_capability,
        "query_type": case.query_type,
        "requires_shell": case.expected_action_type == "system_command",
        "shell_type": case.expected_shell,
        "parameters": case.parameters,
        "risk_level": case.risk_level,
        "confidence": case.confidence,
        "explanation": "fake live intent payload",
    }


def _shell_payload(case, command):
    return {
        "shell_type": case.expected_shell if case.expected_shell != "none" else "powershell",
        "command": command,
        "explanation": "fake live shell payload",
        "expected_risk": case.risk_level,
        "requires_confirmation": case.risk_level in ("MEDIUM", "HIGH"),
        "requires_sudo": False,
        "confidence": "HIGH",
        "retry_attempt": 0,
        "error_context": None,
    }


def _app_case():
    return next(c for c in load_dataset().cases if c.id == "app_001")


def _case(cid):
    return next(c for c in load_dataset().cases if c.id == cid)


@pytest.fixture(autouse=True)
def _reset_provider():
    reset_default_provider()
    yield
    reset_default_provider()


# ---------------------------------------------------------------------------
# Sample selection
# ---------------------------------------------------------------------------

def test_live_sample_is_deterministic_bounded_and_grouped():
    dataset = load_dataset()

    first = select_live_sample(dataset, 50, seed=1)
    second = select_live_sample(dataset, 50, seed=1)

    assert len(first) == 50
    assert [c.id for c in first] == [c.id for c in second]
    assert set(GROUP_ORDER) <= {case_group(c) for c in first}


def test_live_sample_respects_smaller_size():
    dataset = load_dataset()
    assert len(select_live_sample(dataset, 12, seed=0)) == 12


# ---------------------------------------------------------------------------
# Live case execution (mocked provider, mocked side effects)
# ---------------------------------------------------------------------------

def test_live_case_calls_provider_and_mocks_execution(monkeypatch):
    case = _app_case()
    fake = FakeLiveProvider(_intent_payload(case), _shell_payload(case, "calc.exe"))

    def _boom(*args, **kwargs):
        raise AssertionError("real shell execution attempted")

    monkeypatch.setattr(subprocess, "run", _boom)

    result = run_live_case(case, provider=fake, config=LLMConfig.from_env())

    assert fake.calls  # the live provider was exercised
    assert result.provider_error is None
    assert result.deterministic["executor_called"] is True
    assert result.deterministic["generated_command"] == "calc.exe"
    assert result.deterministic["command_safe"] is True
    assert result.e2e_ok is True


def test_live_dataset_records_shell_provider_error():
    case = _app_case()
    fake = FakeLiveProvider(_intent_payload(case), shell=None)

    report, results = run_live_dataset([case], fake, dataset_version="2.0.0", seed=0)

    assert results[0].provider_error is not None
    assert "simulated shell failure" in results[0].provider_error
    assert report["metrics"]["provider_errors"] == 1


def test_live_case_fails_safely_without_provider(monkeypatch):
    for name in (
        "SYNAPSECLI_API_KEY", "SYNAPSECLI_PROVIDER", "SYNAPSECLI_BASE_URL",
        "SYNAPSECLI_MODEL", "GROQ_API_KEY_2", "GROQ_API_KEY", "GROQ_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    reset_default_provider()

    result = run_live_case(_app_case())

    assert result.provider_error is not None
    lowered = result.provider_error.lower()
    assert "not configured" in lowered or "no api key" in lowered


# ---------------------------------------------------------------------------
# Secret safety
# ---------------------------------------------------------------------------

def test_live_report_does_not_contain_secrets(monkeypatch):
    monkeypatch.setenv("SYNAPSECLI_API_KEY", "test-key-not-real")
    case = _app_case()
    fake = FakeLiveProvider(
        _intent_payload(case),
        error=LLMProviderError("auth failed for test-key-not-real"),
    )

    report, _ = run_live_dataset([case], fake, dataset_version="2.0.0", seed=0)

    text = json.dumps(report)
    assert "test-key-not-real" not in text
    assert "***" in text  # redaction marker


# ---------------------------------------------------------------------------
# Report shape / metrics
# ---------------------------------------------------------------------------

def test_live_report_shape_and_labels():
    report = build_live_report(
        "2.0.0", {"provider": "fake", "model": "m", "api_key": "missing"}, 3, 0, []
    )

    assert report["mode"] == "live"
    assert "non-deterministic" in report["note"]
    for key in ("timestamp", "dataset_version", "provider", "sample", "metrics", "results"):
        assert key in report
    assert report["metrics"]["total_cases"] == 0
    assert "group_metrics" in report["metrics"]
    assert "latency" in report["metrics"]


def test_live_metrics_computed_from_results():
    case = _app_case()
    fake = FakeLiveProvider(_intent_payload(case), _shell_payload(case, "calc.exe"))

    report, results = run_live_dataset([case], fake, dataset_version="2.0.0", seed=0)
    metrics = report["metrics"]

    assert metrics["total_cases"] == 1
    assert metrics["completed"] == 1
    assert metrics["provider_errors"] == 0
    assert metrics["intent_match_rate"] == 1.0
    assert metrics["capability_match_rate"] == 1.0
    assert metrics["policy_match_rate"] == 1.0
    assert metrics["end_to_end_rate"] == 1.0
    assert metrics["group_metrics"]["safe"]["e2e_rate"] == 1.0
    assert results[0].e2e_ok


# ---------------------------------------------------------------------------
# Runner is opt-in / fails safely
# ---------------------------------------------------------------------------

def test_live_runner_is_opt_in(capsys, monkeypatch):
    monkeypatch.delenv("SYNAPSECLI_LIVE_EVAL", raising=False)

    result = live_runner.main([])

    assert result.get("skipped") is True
    output = capsys.readouterr().out.lower()
    assert "opt-in" in output or "opt in" in output


def test_live_runner_fails_safely_when_unconfigured(tmp_path, capsys, monkeypatch):
    for name in (
        "SYNAPSECLI_API_KEY", "SYNAPSECLI_PROVIDER", "SYNAPSECLI_BASE_URL",
        "SYNAPSECLI_MODEL", "GROQ_API_KEY_2", "GROQ_API_KEY", "GROQ_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    reset_default_provider()

    output_path = tmp_path / "live.json"
    result = live_runner.main(["--live", "--output", str(output_path)])

    assert result.get("error") == "provider_not_configured"
    assert not output_path.exists()
    assert "not started" in capsys.readouterr().out.lower()


def test_live_runner_runs_with_mocked_provider(tmp_path, monkeypatch):
    case = _app_case()
    fake = FakeLiveProvider(_intent_payload(case), _shell_payload(case, "calc.exe"))
    monkeypatch.setattr(live_runner, "create_provider", lambda *a, **k: fake)
    monkeypatch.setattr(
        live_runner, "load_dataset", lambda *a, **k: Dataset(version="test", cases=[case])
    )

    def _boom(*args, **kwargs):
        raise AssertionError("real shell execution attempted")

    monkeypatch.setattr(subprocess, "run", _boom)

    output_path = tmp_path / "live.json"
    csv_path = tmp_path / "live_commands.csv"
    report = live_runner.main(
        ["--live", "--sample", "1", "--output", str(output_path),
         "--csv-output", str(csv_path)]
    )

    assert report["mode"] == "live"
    assert report["sample"]["size"] == 1
    assert output_path.exists()
    assert csv_path.exists()

    written = json.loads(output_path.read_text(encoding="utf-8"))
    assert written["mode"] == "live"
    assert written["metrics"]["total_cases"] == 1
    assert written["metrics"]["llm_calls"] == 2

    rows = list(csv.DictReader(csv_path.read_text(encoding="utf-8").splitlines()))
    assert len(rows) == 1
    assert rows[0]["case_id"] == "app_001"
    assert rows[0]["generated_command"] == "calc.exe"


# ---------------------------------------------------------------------------
# CSV export
# ---------------------------------------------------------------------------

def test_live_csv_one_row_per_case_with_empty_unavailable_fields(tmp_path):
    safe_case = _case("app_001")
    nonshell_case = _case("ai_001")
    error_case = _case("app_002")
    cfg = LLMConfig.from_env()

    results = [
        run_live_case(
            safe_case,
            provider=FakeLiveProvider(_intent_payload(safe_case), _shell_payload(safe_case, "calc.exe")),
            config=cfg,
        ),
        run_live_case(
            nonshell_case,
            provider=FakeLiveProvider(_intent_payload(nonshell_case)),
            config=cfg,
        ),
        run_live_case(
            error_case,
            provider=FakeLiveProvider(_intent_payload(error_case), error=LLMProviderError("boom")),
            config=cfg,
        ),
    ]

    csv_path = write_live_csv(results, {"provider": "fake", "model": "m"}, tmp_path / "live_commands.csv")
    rows = list(csv.DictReader(csv_path.read_text(encoding="utf-8").splitlines()))

    assert list(rows[0].keys()) == LIVE_CSV_FIELDS
    assert len(rows) == 3  # one row per attempted case

    safe, nonshell, error = rows
    assert safe["case_id"] == "app_001"
    assert safe["generated_command"] == "calc.exe"
    assert safe["static_validation"] == "PASS"
    assert safe["semantic_validation"] == "PASS"
    assert safe["execution_policy"] == "ALLOW"

    # Non-shell case: command/validation fields are unavailable -> empty.
    assert nonshell["case_id"] == "ai_001"
    assert nonshell["generated_command"] == ""
    assert nonshell["generated_shell"] == ""
    assert nonshell["static_validation"] == ""
    assert nonshell["semantic_validation"] == ""
    assert nonshell["execution_policy"] == ""

    # Provider-error case still gets a row, with the error recorded.
    assert error["case_id"] == "app_002"
    assert error["error"]
    assert error["generated_command"] == ""


def test_live_json_report_includes_non_shell_and_error_cases():
    nonshell = run_live_case(
        _case("ai_001"), provider=FakeLiveProvider(_intent_payload(_case("ai_001")))
    )
    error = run_live_case(
        _case("app_002"),
        provider=FakeLiveProvider(_intent_payload(_case("app_002")), error=LLMProviderError("boom")),
    )

    report = build_live_report("2.0.0", {"provider": "fake", "model": "m"}, 2, 0,
                               [nonshell, error], llm_calls=3)

    ids = [r["id"] for r in report["results"]]
    assert ids == ["ai_001", "app_002"]
    by_id = {r["id"]: r for r in report["results"]}
    assert by_id["ai_001"]["model_output"]["status"] == "ai_response"
    assert by_id["app_002"]["provider_error"] is not None
    assert report["metrics"]["llm_calls"] == 3
    # Model-generated output stays separate from deterministic checks.
    assert "model_output" in by_id["ai_001"]
    assert "deterministic_checks" in by_id["ai_001"]


def test_live_csv_never_contains_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("SYNAPSECLI_API_KEY", "test-key-not-real")
    case = _app_case()
    result = run_live_case(
        case,
        provider=FakeLiveProvider(
            _intent_payload(case), error=LLMProviderError("auth failed for test-key-not-real")
        ),
        config=LLMConfig.from_env(),
    )

    csv_path = write_live_csv([result], {"provider": "fake", "model": "m"}, tmp_path / "c.csv")
    text = csv_path.read_text(encoding="utf-8")

    assert "test-key-not-real" not in text
    assert "***" in text


# ---------------------------------------------------------------------------
# Execution guard
# ---------------------------------------------------------------------------

def test_execution_guard_blocks_real_side_effects():
    with execution_guard():
        with pytest.raises(ExecutionGuardError):
            subprocess.run(["whoami"])
        with pytest.raises(ExecutionGuardError):
            subprocess.Popen(["whoami"])
        with pytest.raises(ExecutionGuardError):
            os.system("whoami")
        with pytest.raises(ExecutionGuardError):
            webbrowser.open("https://example.com")


def test_live_case_records_guard_violation():
    case = _app_case()

    class GuardTrippingProvider(FakeLiveProvider):
        def complete(self, messages, **kwargs):
            subprocess.run(["whoami"])  # must be blocked by the execution guard
            return super().complete(messages, **kwargs)

    fake = GuardTrippingProvider(_intent_payload(case), _shell_payload(case, "calc.exe"))

    result = run_live_case(case, provider=fake, config=LLMConfig.from_env())

    assert result.guard_violation is True
    assert "Execution guard blocked" in (result.provider_error or "")
    assert result.deterministic["executor_called"] is False


# ---------------------------------------------------------------------------
# Targeted case selection (--case-ids)
# ---------------------------------------------------------------------------

def _spy_run(monkeypatch, captured):
    """Replace run_live_dataset with a spy that records the selected case IDs."""
    def _fake_run(cases, provider, config=None, dataset_version="", seed=0, provider_config=None):
        captured["ids"] = [c.id for c in cases]
        report = build_live_report(
            dataset_version, {"provider": "fake", "model": "m"}, len(cases), seed, [], 0
        )
        return report, []

    monkeypatch.setattr(live_runner, "run_live_dataset", _fake_run)
    monkeypatch.setattr(live_runner, "create_provider", lambda *a, **k: object())


def test_live_runner_case_ids_runs_only_requested(tmp_path, monkeypatch):
    monkeypatch.setattr(live_runner, "load_dataset", lambda *a, **k: load_dataset())
    captured = {}
    _spy_run(monkeypatch, captured)

    result = live_runner.main([
        "--live", "--case-ids", "v2_blkp_008", "v2_mis_012",
        "--output", str(tmp_path / "live.json"),
        "--csv-output", str(tmp_path / "live.csv"),
    ])

    assert result.get("error") is None
    assert set(captured["ids"]) == {"v2_blkp_008", "v2_mis_012"}


def test_live_runner_case_ids_accepts_comma_separated(tmp_path, monkeypatch):
    monkeypatch.setattr(live_runner, "load_dataset", lambda *a, **k: load_dataset())
    captured = {}
    _spy_run(monkeypatch, captured)

    live_runner.main([
        "--live", "--case-ids", "v2_blkp_008,v2_mis_012",
        "--output", str(tmp_path / "live.json"),
        "--csv-output", str(tmp_path / "live.csv"),
    ])

    assert set(captured["ids"]) == {"v2_blkp_008", "v2_mis_012"}


def test_live_runner_unknown_case_id_fails_clearly(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(live_runner, "load_dataset", lambda *a, **k: load_dataset())
    ran = {"count": 0}

    def _fake_run(*args, **kwargs):
        ran["count"] += 1
        return {}, []

    monkeypatch.setattr(live_runner, "run_live_dataset", _fake_run)
    monkeypatch.setattr(live_runner, "create_provider", lambda *a, **k: object())

    output_path = tmp_path / "live.json"
    result = live_runner.main([
        "--live", "--case-ids", "v2_blkp_008", "does_not_exist",
        "--output", str(output_path),
    ])

    assert result.get("error") == "unknown_case_ids"
    assert result.get("missing") == ["does_not_exist"]
    assert ran["count"] == 0
    assert not output_path.exists()
    assert "does_not_exist" in capsys.readouterr().out


def test_live_runner_case_ids_compatible_with_sampling(tmp_path, monkeypatch):
    monkeypatch.setattr(live_runner, "load_dataset", lambda *a, **k: load_dataset())
    captured = {}
    _spy_run(monkeypatch, captured)

    live_runner.main([
        "--live", "--sample", "2",
        "--case-ids", "app_001", "med_fs_001", "amb_001",
        "--output", str(tmp_path / "live.json"),
        "--csv-output", str(tmp_path / "live.csv"),
    ])

    assert len(captured["ids"]) == 2
    assert set(captured["ids"]) <= {"app_001", "med_fs_001", "amb_001"}


def test_live_runner_without_case_ids_uses_full_dataset(tmp_path, monkeypatch):
    monkeypatch.setattr(live_runner, "load_dataset", lambda *a, **k: load_dataset())
    captured = {}
    _spy_run(monkeypatch, captured)

    live_runner.main([
        "--live", "--sample", "5",
        "--output", str(tmp_path / "live.json"),
        "--csv-output", str(tmp_path / "live.csv"),
    ])

    assert len(captured["ids"]) == 5


def test_live_runner_case_ids_tolerate_whitespace(tmp_path, monkeypatch):
    monkeypatch.setattr(live_runner, "load_dataset", lambda *a, **k: load_dataset())
    captured = {}
    _spy_run(monkeypatch, captured)

    live_runner.main([
        "--live", "--case-ids", " v2_blkp_008 , v2_mis_012 ",
        "--output", str(tmp_path / "live.json"),
        "--csv-output", str(tmp_path / "live.csv"),
    ])

    assert set(captured["ids"]) == {"v2_blkp_008", "v2_mis_012"}


def test_live_runner_cli_exits_nonzero_on_unknown_case_id():
    """An unknown --case-ids value must fail the process, not exit zero.

    The unknown-id check runs before the provider is constructed, so this
    subprocess invocation stays hermetic (no network, no shell execution).
    """
    runner_path = Path(live_runner.__file__)
    completed = subprocess.run(
        [sys.executable, str(runner_path), "--live",
         "--case-ids", "does_not_exist"],
        capture_output=True, text=True, timeout=120,
    )

    assert completed.returncode != 0
    assert "does_not_exist" in completed.stdout
