#!/usr/bin/env python3
"""Dataset Worktree Entrypoint for Wave 3.5 Controlled Regression Validation (`W35-09`).

Delegates cleanly to the canonical Wave 3.5 harness at
`WAVE35_SAG_HARDENING/experiments/run_wave35_benchmark.py` so the `Dataset`
worktree (`research/Thang-wave35-regression-validation`) exposes a single
reproducible CLI without duplicating logic.
"""

from __future__ import annotations

import sys
from pathlib import Path

WORKSPACE_ROOT = Path(r"F:\LEARN KÌ 8\ĐATN")
HARNESS_DIR = WORKSPACE_ROOT / "WAVE35_SAG_HARDENING" / "experiments"

if str(HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(HARNESS_DIR))

from run_wave35_benchmark import main  # noqa: E402


if __name__ == "__main__":
    sys.exit(main())
