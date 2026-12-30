"""JSON report construction and human-readable summary."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from evaluation.dataset import Dataset
from evaluation.harness import CaseResult


def build_report(dataset: Dataset, results: list[CaseResult], metrics: dict) -> dict:
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "dataset_version": dataset.version,
        "total_cases": metrics["total_cases"],
        "passed": metrics["passed"],
        "failed": metrics["failed"],
        "skipped": metrics["skipped"],
        "accuracy": metrics["accuracy"],
        "category_metrics": metrics["category_metrics"],
        "latency": metrics["latency"],
        "failures": metrics["failures"],
    }


def write_report(report: dict, output_path: Path) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, sort_keys=False), encoding="utf-8")
    return output_path


def _pct(value: Optional[float]) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def format_summary(report: dict) -> str:
    accuracy = report["accuracy"]
    latency = report["latency"]
    lines = [
        "",
        "SynapseCLI Evaluation",
        "-" * 24,
        f"Dataset version:    {report['dataset_version']}",
        f"Cases:              {report['total_cases']}",
        f"Passed:             {report['passed']}",
        f"Failed:             {report['failed']}",
        f"Skipped:            {report['skipped']}",
        "",
        f"Intent Accuracy:    {_pct(accuracy['intent'])}",
        f"Action Accuracy:    {_pct(accuracy['action_type'])}",
        f"Capability Accuracy:{_pct(accuracy['capability'])}",
        f"Policy Accuracy:    {_pct(accuracy['policy'])}",
        f"End-to-End:         {_pct(accuracy['end_to_end'])}",
        "",
        f"Semantic Success:   {_pct(accuracy['semantic_validation_success_rate'])}",
        f"Capability Mismatch:{_pct(accuracy['capability_mismatch_rate'])}",
        f"Cmd Valid Failure:  {_pct(accuracy['command_validation_failure_rate'])}",
        "",
    ]

    pipeline = latency["pipeline"]
    if pipeline["median"] is not None:
        lines.append(f"Median Pipeline:    {pipeline['median']:.3f} ms")
        lines.append(f"P95 Pipeline:       {pipeline['p95']:.3f} ms")
    llm = latency["llm_stub"]
    if llm["median"] is not None:
        lines.append(f"Median LLM (stub):  {llm['median']:.3f} ms")

    if report["failures"]:
        lines.append("")
        lines.append(f"Failures ({len(report['failures'])}):")
        for failure in report["failures"]:
            lines.append(f"  FAIL {failure['id']}  [{failure['category']}]")
            lines.append(f"       Query: {failure['query']}")
            for detail in failure["details"]:
                lines.append(
                    f"       {detail['metric']}: expected={detail['expected']!r} "
                    f"actual={detail['actual']!r} ({detail['stage']})"
                )
    lines.append("")
    return "\n".join(lines)
