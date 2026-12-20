"""Clean data loaders and automated anti-leakage gates for Benchmark v2."""

from __future__ import annotations

from benchmark_v2.data.anti_leakage import AntiLeakageReport, run_anti_leakage_gate
from benchmark_v2.data.loader import (
    SUPPORTED_DATASETS,
    load_clean_dataset,
)

__all__ = [
    "AntiLeakageReport",
    "SUPPORTED_DATASETS",
    "load_clean_dataset",
    "run_anti_leakage_gate",
]
