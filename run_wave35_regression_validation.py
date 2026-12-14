#!/usr/bin/env python3
"""Dataset Worktree Entrypoint for Wave 3.5 Controlled Regression Validation (`W35-09`).

Resolves the companion Wave 3.5 harness dynamically via `--workspace-root` or
`CONTINUUM_WORKSPACE_ROOT` (falling back to the sibling workspace directory
relative to this repository, with ZERO hardcoded drive paths) and optionally
enforces SHA-256 verification (`--expected-harness-sha256`) before delegating
(DS-01).
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import sys
from pathlib import Path

DEFAULT_HARNESS_RELPATH = Path("WAVE35_SAG_HARDENING") / "experiments" / "run_wave35_benchmark.py"


def _resolve_harness_path(workspace_root: str | None = None) -> Path:
    if workspace_root:
        root = Path(workspace_root).expanduser().resolve()
    elif os.environ.get("CONTINUUM_WORKSPACE_ROOT"):
        root = Path(os.environ["CONTINUUM_WORKSPACE_ROOT"]).expanduser().resolve()
    else:
        root = Path(__file__).resolve().parent.parent
    return root / DEFAULT_HARNESS_RELPATH


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_wrapper_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_wave35_regression_validation.py",
        description=(
            "Standalone Dataset entrypoint for Wave 3.5 Controlled Regression Validation (W35-09). "
            "Forwards remaining flags to WAVE35_SAG_HARDENING/experiments/run_wave35_benchmark.py."
        ),
    )
    parser.add_argument(
        "--workspace-root",
        default=None,
        help="Path to the Continuum workspace root containing WAVE35_SAG_HARDENING/ (or set CONTINUUM_WORKSPACE_ROOT).",
    )
    parser.add_argument(
        "--expected-harness-sha256",
        default=None,
        help="Optional expected SHA-256 hex digest of run_wave35_benchmark.py; aborts on mismatch.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_wrapper_parser()
    known, passthrough = parser.parse_known_args(argv)
    harness_path = _resolve_harness_path(known.workspace_root)

    if not harness_path.is_file():
        print(
            f"[ERROR] Wave 3.5 benchmark harness not found at: {harness_path}\n"
            "Pass --workspace-root <path> or set CONTINUUM_WORKSPACE_ROOT to a checkout containing "
            f"{DEFAULT_HARNESS_RELPATH.as_posix()}.",
            file=sys.stderr,
        )
        return 2

    actual_sha = _sha256_file(harness_path)
    if known.expected_harness_sha256:
        expected = known.expected_harness_sha256.strip().lower()
        if actual_sha.lower() != expected:
            print(
                f"[ERROR] Harness SHA-256 mismatch for {harness_path}: "
                f"expected={expected} actual={actual_sha}",
                file=sys.stderr,
            )
            return 3

    harness_dir = str(harness_path.parent)
    if harness_dir not in sys.path:
        sys.path.insert(0, harness_dir)
    spec = importlib.util.spec_from_file_location("run_wave35_benchmark", harness_path)
    if spec is None or spec.loader is None:
        print(f"[ERROR] Failed to load harness module from {harness_path}", file=sys.stderr)
        return 2
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.argv = [str(harness_path), *passthrough]
    return int(module.main())


if __name__ == "__main__":
    raise SystemExit(main())
