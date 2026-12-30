"""Benchmark runner: load dataset, evaluate, report.

Usage (from the repository root)::

    python -m tests.evaluation.runner            # not importable as a top-level package
    python tests/evaluation/runner.py            # standalone (paths handled below)

or programmatically::

    from evaluation.runner import run_dataset
    report, results = run_dataset()
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Optional

_HERE = os.path.dirname(os.path.abspath(__file__))
_TESTS = os.path.dirname(_HERE)
_ROOT = os.path.dirname(_TESTS)
_SRC = os.path.join(_ROOT, "src")
for _path in (_SRC, _TESTS):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from evaluation.dataset import Dataset, load_dataset  # noqa: E402
from evaluation.harness import CaseResult, run_case  # noqa: E402
from evaluation.metrics import compute_metrics  # noqa: E402
from evaluation.report import build_report, format_summary, write_report  # noqa: E402

DEFAULT_OUTPUT = Path(_HERE) / "results" / "benchmark_report.json"


def run_dataset(
    dataset: Optional[Dataset] = None,
    output_path: Optional[Path] = None,
) -> tuple[dict, list[CaseResult]]:
    """Run every case and return ``(report, results)``."""
    dataset = dataset or load_dataset()
    results = [run_case(case) for case in dataset.cases]
    report = build_report(dataset, results, compute_metrics(dataset, results))
    if output_path is not None:
        write_report(report, Path(output_path))
    return report, results


def main(argv: Optional[list] = None) -> dict:
    parser = argparse.ArgumentParser(description="Run the SynapseCLI evaluation benchmark")
    parser.add_argument("--dataset-dir", default=None, help="override dataset directory")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="JSON report path")
    args = parser.parse_args(argv)

    dataset = load_dataset(args.dataset_dir) if args.dataset_dir else load_dataset()
    report, _results = run_dataset(dataset, args.output)
    print(format_summary(report))
    print(f"JSON report written to: {args.output}")
    return report


if __name__ == "__main__":
    main()
