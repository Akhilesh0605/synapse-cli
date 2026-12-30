"""Opt-in entry point for the live LLM evaluation.

Nothing runs unless explicitly opted in with ``--live`` (or
``SYNAPSECLI_LIVE_EVAL=1``).  The configured provider is validated up front so
a missing configuration fails safely, without network calls, tracebacks, or
credential leakage.

Examples::

    python tests/evaluation/live_runner.py                # prints the opt-in notice only
    python tests/evaluation/live_runner.py --live         # runs a 50-case live sample
    python tests/evaluation/live_runner.py --live --sample 25 --seed 7
    python tests/evaluation/live_runner.py --live --case-ids v2_blkp_008 v2_mis_012
"""

from __future__ import annotations

import argparse
import json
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
from evaluation.live import (  # noqa: E402
    DEFAULT_SAMPLE_SIZE,
    _provider_config,
    format_live_summary,
    redact,
    run_live_dataset,
    select_live_sample,
    write_live_csv,
)
from synapsecli.llm.errors import LLMConfigurationError  # noqa: E402
from synapsecli.llm.llm_config import LLMConfig  # noqa: E402
from synapsecli.llm.provider_factory import create_provider  # noqa: E402

DEFAULT_OUTPUT = Path(_HERE) / "results" / "live_report.json"
DEFAULT_CSV_OUTPUT = Path(_HERE) / "results" / "live_commands.csv"


def _opted_in(args) -> bool:
    if args.live:
        return True
    return os.environ.get("SYNAPSECLI_LIVE_EVAL", "").strip().lower() in {"1", "true", "yes"}


def main(argv: Optional[list] = None) -> dict:
    parser = argparse.ArgumentParser(description="Run the opt-in SynapseCLI live LLM evaluation")
    parser.add_argument("--live", action="store_true",
                        help="explicitly allow calling the configured LLM provider")
    parser.add_argument("--sample", type=int, default=DEFAULT_SAMPLE_SIZE,
                        help=f"number of cases to sample (default {DEFAULT_SAMPLE_SIZE})")
    parser.add_argument("--seed", type=int, default=0, help="deterministic sampling seed")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="JSON report path")
    parser.add_argument("--csv-output", default=str(DEFAULT_CSV_OUTPUT),
                        help="CSV command-review export path")
    parser.add_argument("--dataset-dir", default=None, help="override dataset directory")
    parser.add_argument("--case-ids", nargs="+", default=None,
                        help="only run these case IDs (space or comma separated)")
    args = parser.parse_args(argv)

    if not _opted_in(args):
        print(
            "Live LLM evaluation is opt-in and makes real provider calls.\n"
            "Re-run with --live (or set SYNAPSECLI_LIVE_EVAL=1) to proceed."
        )
        return {"mode": "live", "skipped": True}

    dataset = load_dataset(args.dataset_dir) if args.dataset_dir else load_dataset()

    # Targeted case selection: filter the dataset before sampling.  Requested
    # IDs must all exist; unknown IDs fail clearly instead of being skipped.
    if args.case_ids:
        requested = [
            cid.strip()
            for token in args.case_ids
            for cid in token.split(",")
            if cid.strip()
        ]
        requested = list(dict.fromkeys(requested))
        available = {case.id for case in dataset.cases}
        missing = [cid for cid in requested if cid not in available]
        if missing:
            print(f"Unknown case id(s): {', '.join(missing)}")
            print("No cases were run.")
            return {"mode": "live", "error": "unknown_case_ids", "missing": missing}
        wanted = set(requested)
        dataset = Dataset(
            version=dataset.version,
            cases=[case for case in dataset.cases if case.id in wanted],
        )

    provider_config = _provider_config()
    cfg = LLMConfig.from_env()

    # Fail safely before any case runs if the provider is not configured.
    try:
        provider = create_provider(cfg)
    except LLMConfigurationError as exc:
        print(f"Live evaluation not started: {redact(str(exc))}")
        return {"mode": "live", "error": "provider_not_configured"}

    sample = select_live_sample(dataset, args.sample, args.seed)

    print(
        f"Running live evaluation on {len(sample)} cases "
        f"(provider={provider_config.get('provider')}, model={provider_config.get('model')}) ..."
    )

    report, results = run_live_dataset(
        sample, provider, config=cfg, dataset_version=dataset.version,
        seed=args.seed, provider_config=provider_config,
    )

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(redact(json.dumps(report, indent=2)), encoding="utf-8")
    csv_output = write_live_csv(results, provider_config, args.csv_output)

    print(format_live_summary(report))
    print(f"JSON report written to: {args.output}")
    print(f"CSV command review written to: {csv_output}")
    print(f"LLM calls made: {report['metrics'].get('llm_calls')}")
    return report


if __name__ == "__main__":
    result = main()
    # A hard error (e.g. an unknown case id) must fail the process so scripts
    # and CI never treat it as a successful run.
    if isinstance(result, dict) and result.get("error"):
        sys.exit(2)
