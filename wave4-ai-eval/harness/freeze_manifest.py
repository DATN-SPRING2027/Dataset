"""Generate and verify FROZEN_MANIFEST.json for the Wave 4 AI evaluation corpus."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

EVAL_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = EVAL_ROOT / "FROZEN_MANIFEST.json"
HOLDOUT_V2_MANIFEST_PATH = EVAL_ROOT / "holdout_v2" / "HOLDOUT_V2_MANIFEST.json"
HOLDOUT_V2_RELATIVE_FILES = [
    "holdout_v2/g06_holdout_v2_cases.json",
]

FROZEN_RELATIVE_FILES = [
    "seed/w4_seed_corpus.json",
    "eval/thresholds.json",
    "eval/mutation_scenarios.json",
    "eval/g06_search_cases.json",
    "eval/g12_task_assistant_cases.json",
    "eval/g09_gap_cases.json",
    "eval/g13_capture_cases.json",
    "eval/g10_handover_copilot_cases.json",
]

EVAL_CASE_FILES = [
    "eval/g06_search_cases.json",
    "eval/g12_task_assistant_cases.json",
    "eval/g09_gap_cases.json",
    "eval/g13_capture_cases.json",
    "eval/g10_handover_copilot_cases.json",
]

SMOKE_TEST_CASE_IDS = {
    "G06": ["G06-TEST-001", "G06-TEST-004", "G06-TEST-005", "G06-TEST-010", "G06-TEST-013", "G06-TEST-015"],
    "G12": ["G12-TEST-001", "G12-TEST-002", "G12-TEST-005", "G12-TEST-009", "G12-TEST-016", "G12-TEST-017"],
    "G09": ["G09-TEST-001", "G09-TEST-002", "G09-TEST-003", "G09-TEST-004", "G09-TEST-007", "G09-TEST-013"],
    "G13": ["G13-TEST-001", "G13-TEST-002", "G13-TEST-004", "G13-TEST-009", "G13-TEST-010", "G13-TEST-011"],
    "G10": ["G10-TEST-001", "G10-TEST-002", "G10-TEST-003", "G10-TEST-008", "G10-TEST-009", "G10-TEST-011"],
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    # Normalize CRLF -> LF before hashing so Windows/Linux checkouts produce identical hashes
    data = path.read_bytes().replace(b"\r\n", b"\n")
    h.update(data)
    return h.hexdigest()


def build_manifest(eval_root: Path = EVAL_ROOT) -> dict[str, Any]:
    files_meta: dict[str, dict[str, Any]] = {}
    split_summary: dict[str, dict[str, int]] = {}
    total_dev = 0
    total_test = 0

    for rel in FROZEN_RELATIVE_FILES:
        fpath = eval_root / rel
        if not fpath.is_file():
            raise FileNotFoundError(f"Missing frozen file: {fpath}")
        norm_bytes = fpath.read_bytes().replace(b"\r\n", b"\n")
        entry: dict[str, Any] = {
            "sha256": sha256_file(fpath),
            "bytesLf": len(norm_bytes),
        }
        if rel in EVAL_CASE_FILES:
            doc = json.loads(norm_bytes.decode("utf-8"))
            cases = doc.get("cases", [])
            dev_ids = [c["caseId"] for c in cases if c.get("split") == "dev"]
            test_ids = [c["caseId"] for c in cases if c.get("split") == "test"]
            feature = doc["feature"]
            entry["feature"] = feature
            entry["devCount"] = len(dev_ids)
            entry["testCount"] = len(test_ids)
            entry["testCaseIdsSha256"] = hashlib.sha256(
                json.dumps(test_ids, sort_keys=False).encode("utf-8")
            ).hexdigest()
            split_summary[feature] = {"dev": len(dev_ids), "test": len(test_ids), "total": len(cases)}
            total_dev += len(dev_ids)
            total_test += len(test_ids)
        files_meta[rel] = entry

    return {
        "schemaVersion": "1.0.0",
        "manifestId": "continuum-w4-ai-eval-frozen-v1",
        "lockedDate": "2026-12-16",
        "policy": {
            "hashNormalization": "CRLF_TO_LF",
            "devTuningAllowed": True,
            "frozenTestTuningForbidden": True,
            "thresholdLoweringForbidden": True,
            "humanEvaluationStatus": "NOT_EXECUTED",
        },
        "totals": {
            "devCases": total_dev,
            "frozenTestCases": total_test,
            "allCases": total_dev + total_test,
            "smokeTestCases": sum(len(v) for v in SMOKE_TEST_CASE_IDS.values()),
        },
        "splitSummary": split_summary,
        "smokeTestCaseIds": SMOKE_TEST_CASE_IDS,
        "files": files_meta,
    }


def verify_manifest(eval_root: Path = EVAL_ROOT, manifest_path: Path = MANIFEST_PATH) -> list[str]:
    """Return list of integrity errors (empty list == PASS)."""
    if not manifest_path.is_file():
        return [f"Missing manifest: {manifest_path}"]
    saved = json.loads(manifest_path.read_text(encoding="utf-8"))
    errors: list[str] = []
    saved_files = saved.get("files", {})
    for rel in FROZEN_RELATIVE_FILES:
        if rel not in saved_files:
            errors.append(f"Manifest missing entry for {rel}")
            continue
        fpath = eval_root / rel
        if not fpath.is_file():
            errors.append(f"Frozen file missing on disk: {rel}")
            continue
        actual_hash = sha256_file(fpath)
        expected_hash = saved_files[rel]["sha256"]
        if actual_hash != expected_hash:
            errors.append(
                f"Checksum mismatch for {rel}: expected {expected_hash}, got {actual_hash}"
            )
    return errors


def build_holdout_v2_manifest(eval_root: Path = EVAL_ROOT) -> dict[str, Any]:
    files_meta: dict[str, dict[str, Any]] = {}
    total_cases = 0
    for rel in HOLDOUT_V2_RELATIVE_FILES:
        fpath = eval_root / rel
        if not fpath.is_file():
            raise FileNotFoundError(f"Missing holdout_v2 file: {fpath}")
        norm_bytes = fpath.read_bytes().replace(b"\r\n", b"\n")
        doc = json.loads(norm_bytes.decode("utf-8"))
        cases = doc.get("cases", [])
        case_ids = [c["caseId"] for c in cases]
        files_meta[rel] = {
            "sha256": sha256_file(fpath),
            "bytesLf": len(norm_bytes),
            "feature": doc["feature"],
            "caseCount": len(case_ids),
            "caseIdsSha256": hashlib.sha256(json.dumps(case_ids, sort_keys=False).encode("utf-8")).hexdigest(),
        }
        total_cases += len(case_ids)
    return {
        "schemaVersion": "1.0.0",
        "manifestId": "continuum-w4-ai-eval-holdout-v2-locked",
        "lockedDate": "2026-12-16",
        "policy": {
            "hashNormalization": "CRLF_TO_LF",
            "tuningForbidden": True,
            "originalFrozenManifestUnchanged": True,
            "allGoldLabelsPolicyValid": True,
        },
        "totals": {"holdoutV2Cases": total_cases},
        "files": files_meta,
    }


def verify_holdout_v2_manifest(
    eval_root: Path = EVAL_ROOT,
    manifest_path: Path = HOLDOUT_V2_MANIFEST_PATH,
) -> list[str]:
    if not manifest_path.is_file():
        return [f"Missing holdout_v2 manifest: {manifest_path}"]
    saved = json.loads(manifest_path.read_text(encoding="utf-8"))
    errors: list[str] = []
    saved_files = saved.get("files", {})
    for rel in HOLDOUT_V2_RELATIVE_FILES:
        if rel not in saved_files:
            errors.append(f"Holdout v2 manifest missing entry for {rel}")
            continue
        fpath = eval_root / rel
        if not fpath.is_file():
            errors.append(f"Holdout v2 file missing on disk: {rel}")
            continue
        actual_hash = sha256_file(fpath)
        expected_hash = saved_files[rel]["sha256"]
        if actual_hash != expected_hash:
            errors.append(f"Holdout v2 checksum mismatch for {rel}: expected {expected_hash}, got {actual_hash}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate or verify Wave 4 FROZEN_MANIFEST.json / HOLDOUT_V2_MANIFEST.json")
    parser.add_argument("--write", action="store_true", help="Write/update FROZEN_MANIFEST.json")
    parser.add_argument("--verify", action="store_true", help="Verify checksums against FROZEN_MANIFEST.json")
    parser.add_argument("--write-holdout-v2", action="store_true", help="Write/lock holdout_v2/HOLDOUT_V2_MANIFEST.json")
    parser.add_argument("--verify-holdout-v2", action="store_true", help="Verify holdout_v2/HOLDOUT_V2_MANIFEST.json")
    args = parser.parse_args(argv)

    if args.write_holdout_v2:
        manifest = build_holdout_v2_manifest()
        HOLDOUT_V2_MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Wrote {HOLDOUT_V2_MANIFEST_PATH} ({manifest['totals']['holdoutV2Cases']} holdout_v2 cases)")
        return 0

    if args.verify_holdout_v2:
        errors = verify_holdout_v2_manifest()
        if errors:
            for err in errors:
                print(f"ERROR: {err}", file=sys.stderr)
            return 1
        print(f"OK: {HOLDOUT_V2_MANIFEST_PATH} verified ({len(HOLDOUT_V2_RELATIVE_FILES)} file intact)")
        return 0

    if args.write:
        manifest = build_manifest()
        MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Wrote {MANIFEST_PATH} ({manifest['totals']['devCases']} dev, {manifest['totals']['frozenTestCases']} frozen test, {manifest['totals']['smokeTestCases']} smoke)")
        return 0

    errors = verify_manifest()
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        return 1
    print(f"OK: {MANIFEST_PATH} verified ({len(FROZEN_RELATIVE_FILES)} files intact)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
