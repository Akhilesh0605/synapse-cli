"""Dataset loading.

Datasets live in ``tests/evaluation/datasets/`` as JSON files listed in a
``manifest.json``.  Each file is a JSON list of case objects.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from evaluation.models import BenchmarkCase

DATASETS_DIR = Path(__file__).resolve().parent / "datasets"
MANIFEST_NAME = "manifest.json"


@dataclass(frozen=True)
class Dataset:
    version: str
    cases: list[BenchmarkCase]

    def __len__(self) -> int:
        return len(self.cases)

    @property
    def categories(self) -> dict[str, int]:
        distribution: dict[str, int] = {}
        for case in self.cases:
            distribution[case.category] = distribution.get(case.category, 0) + 1
        return dict(sorted(distribution.items()))


def load_dataset(datasets_dir: Optional[Path] = None) -> Dataset:
    """Load and validate the full dataset (all files in the manifest)."""
    root = Path(datasets_dir) if datasets_dir is not None else DATASETS_DIR
    manifest_path = root / MANIFEST_NAME
    if not manifest_path.exists():
        raise FileNotFoundError(f"dataset manifest not found: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    version = manifest["dataset_version"]

    cases: list[BenchmarkCase] = []
    for filename in manifest["files"]:
        path = root / filename
        raw = json.loads(path.read_text(encoding="utf-8"))
        for index, item in enumerate(raw):
            try:
                cases.append(BenchmarkCase(**item))
            except Exception as exc:
                raise ValueError(f"{filename}[{index}]: {exc}") from exc

    _assert_unique_ids(cases)
    return Dataset(version=version, cases=cases)


def _assert_unique_ids(cases: list[BenchmarkCase]) -> None:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for case in cases:
        if case.id in seen:
            duplicates.add(case.id)
        seen.add(case.id)
    if duplicates:
        raise ValueError(f"duplicate benchmark case ids: {sorted(duplicates)}")
