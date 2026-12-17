"""Wave 4 real-API evaluation harness for the isolated Continuum AI integration env.

Safety invariants (§25.7–§25.8):
- Verifies FROZEN_MANIFEST.json checksums before running.
- Never prints credentials, auth cookies, or bearer tokens.
- Keeps evidence classes strictly separate:
  DETERMINISTIC_FIXTURE | MOCK_PROVIDER | OFFLINE_REPLAY | LIVE_REAL_MODEL | HUMAN_EVALUATION
- Refuses LIVE_REAL_MODEL paid-provider execution unless approved_cap_usd > 0 and
  cap_approval_ref is provided, OR provider is explicitly loopback local (127.0.0.1/localhost).
- Stops BEFORE exceeding approved_cap_usd; enforces bounded retries (<= 2) and JSONL checkpoints.
- Never fabricates outputs or labels replay/mock runs as LIVE_REAL_MODEL.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .feature_runners import (
    execute_g06_case,
    execute_g09_case,
    execute_g10_case,
    execute_g12_case,
    execute_g13_case,
)
from .freeze_manifest import (
    EVAL_ROOT,
    HOLDOUT_V2_MANIFEST_PATH,
    MANIFEST_PATH,
    SMOKE_TEST_CASE_IDS,
    verify_holdout_v2_manifest,
    verify_manifest,
)
from .metrics import (
    ALLOWED_EVIDENCE_CLASSES,
    BudgetExceededError,
    CostBudgetTracker,
    aggregate_g06,
    aggregate_g09,
    aggregate_g10,
    aggregate_g12,
    aggregate_g13,
    policy_valid_g06_sensitivity,
    score_g06_case,
    score_g09_case,
    score_g10_case,
    score_g12_case,
    score_g13_case,
)

FEATURE_FILES = {
    "G06": "eval/g06_search_cases.json",
    "G12": "eval/g12_task_assistant_cases.json",
    "G09": "eval/g09_gap_cases.json",
    "G13": "eval/g13_capture_cases.json",
    "G10": "eval/g10_handover_copilot_cases.json",
}
HOLDOUT_V2_G06_FILE = "holdout_v2/g06_holdout_v2_cases.json"

DEFAULT_ROUTES_PATH = Path(__file__).resolve().parent / "routes.default.json"


def is_loopback_url(url: str | None) -> bool:
    if not url:
        return False
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return host in {"127.0.0.1", "localhost", "::1"}


def validate_execution_guard(
    *,
    evidence_class: str,
    is_paid_provider: bool,
    local_model_url: str | None,
    approved_cap_usd: float,
    approval_ref: str,
) -> None:
    if evidence_class not in ALLOWED_EVIDENCE_CLASSES:
        raise ValueError(f"Unsupported evidence class: {evidence_class}")
    if evidence_class == "HUMAN_EVALUATION":
        raise RuntimeError(
            "HUMAN_EVALUATION cannot be executed by an automated harness; "
            "it remains NOT_EXECUTED until real human reviewers score outputs."
        )
    if evidence_class == "LIVE_REAL_MODEL":
        if is_paid_provider:
            if approved_cap_usd <= 0.0 or not approval_ref or approval_ref == "UNAPPROVED":
                raise BudgetExceededError(
                    "LIVE_AI_TEST_BLOCKED: Paid provider spend is NOT approved "
                    "(set --approved-cap-usd > 0 and --cap-approval-ref after coordinator approval, "
                    "or use a loopback --local-model-url)."
                )
        elif not is_loopback_url(local_model_url):
            raise ValueError(
                "Non-paid LIVE_REAL_MODEL requires a loopback --local-model-url (127.0.0.1/localhost)."
            )


def select_cases(
    feature: str,
    *,
    split: str,
    smoke: bool = False,
    holdout_v2: bool = False,
    eval_root: Path = EVAL_ROOT,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if holdout_v2:
        if feature != "G06":
            raise ValueError("holdout_v2 currently exists only for G06")
        doc = json.loads((eval_root / HOLDOUT_V2_G06_FILE).read_text(encoding="utf-8"))
        return doc, list(doc.get("cases", []))
    doc = json.loads((eval_root / FEATURE_FILES[feature]).read_text(encoding="utf-8"))
    cases = list(doc.get("cases", []))
    if smoke:
        smoke_ids = set(SMOKE_TEST_CASE_IDS[feature])
        selected = [c for c in cases if c["caseId"] in smoke_ids]
        return doc, selected
    if split == "all":
        return doc, cases
    return doc, [c for c in cases if c.get("split") == split]


def load_checkpoints(checkpoint_path: Path) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    if not checkpoint_path.is_file():
        return records
    for line in checkpoint_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line)
        cid = obj.get("caseId")
        if cid:
            records[cid] = obj
    return records


def append_checkpoint(checkpoint_path: Path, record: dict[str, Any]) -> None:
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    with checkpoint_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


class IsolatedEnvClient:
    """Thin authenticated HTTP client for the isolated Wave 4 BE/SAG stack.

    Credentials are read ONLY from a local untracked JSON file supplied via
    --accounts-json (never tracked in Git, never logged).
    """

    def __init__(
        self,
        *,
        routes: dict[str, Any],
        id_map: dict[str, Any],
        accounts: dict[str, dict[str, str]],
        timeout_seconds: float = 90.0,
        max_retries: int = 2,
    ) -> None:
        self.routes = routes
        self.be_base = str(routes["beBaseUrl"]).rstrip("/")
        self.sag_base = str(routes["sagBaseUrl"]).rstrip("/")
        if not (is_loopback_url(self.be_base) and is_loopback_url(self.sag_base)):
            raise ValueError(
                "Refusing non-loopback target URLs: harness may only call the isolated local integration env."
            )
        self.id_map = id_map
        self.accounts = accounts
        self.timeout_seconds = timeout_seconds
        self.max_retries = min(max(0, max_retries), 2)
        self._tokens: dict[str, dict[str, Any]] = {}
        self._client = httpx.Client(timeout=timeout_seconds)

    def close(self) -> None:
        for session in self._tokens.values():
            session["client"].close()
        self._tokens.clear()
        self._client.close()

    def check_health(self) -> dict[str, Any]:
        be_r = self._client.get(f"{self.be_base}{self.routes['endpoints']['healthBe']['path']}")
        sag_r = self._client.get(f"{self.sag_base}{self.routes['endpoints']['healthSag']['path']}")
        return {
            "beStatus": be_r.status_code,
            "sagStatus": sag_r.status_code,
            "ok": be_r.status_code == 200 and sag_r.status_code == 200,
        }

    def _extract_cookies(self, resp: httpx.Response, cookies: dict[str, str]) -> None:
        for sc in resp.headers.get_list("set-cookie"):
            first = sc.split(";", 1)[0].strip()
            if "=" in first:
                k, v = first.split("=", 1)
                cookies[k.strip()] = v.strip()

    def _build_cookie_headers(self, cookies: dict[str, str], org_id: str | None = None) -> dict[str, str]:
        csrf = (
            cookies.get("__Host-csrf")
            or cookies.get("continuum_csrf")
            or cookies.get("csrf_token")
            or "w4-eval-csrf"
        )
        if "__Host-csrf" not in cookies and "continuum_csrf" not in cookies:
            cookies["continuum_csrf"] = csrf
        fe_origin = str(self.routes.get("feBaseUrl") or "http://localhost:3000").rstrip("/")
        hdrs = {
            "Cookie": "; ".join(f"{k}={v}" for k, v in cookies.items()),
            "X-CSRF-Token": csrf,
            "Origin": fe_origin,
        }
        if org_id:
            hdrs["X-Organization-Id"] = org_id
        return hdrs

    def _login(self, actor_key: str) -> dict[str, Any]:
        if actor_key in self._tokens:
            return self._tokens[actor_key]
        creds = self.accounts.get(actor_key)
        if not creds:
            raise KeyError(f"Actor '{actor_key}' missing from local accounts file")
        # Dedicated httpx.Client per actor so sessions never bleed across principals
        actor_client = httpx.Client(timeout=self.timeout_seconds)
        resp = actor_client.post(
            f"{self.be_base}{self.routes['endpoints']['authLogin']['path']}",
            json={"email": creds["email"], "password": creds["password"]},
        )
        cookies: dict[str, str] = {}
        self._extract_cookies(resp, cookies)
        session: dict[str, Any] = {
            "client": actor_client,
            "loginStatus": resp.status_code,
            "headers": {},
        }
        if resp.status_code in {200, 201}:
            try:
                body = resp.json()
            except ValueError:
                body = {}
            org_id = creds.get("organizationId")
            hdrs = self._build_cookie_headers(cookies)
            # Perform organization selection when actor belongs to an organization
            if org_id and "authSelectOrg" in self.routes["endpoints"]:
                sel_resp = actor_client.post(
                    f"{self.be_base}{self.routes['endpoints']['authSelectOrg']['path']}",
                    headers=hdrs,
                    json={"organizationId": org_id},
                )
                if sel_resp.status_code in {200, 201}:
                    self._extract_cookies(sel_resp, cookies)
            hdrs = self._build_cookie_headers(cookies, org_id=org_id)
            token = body.get("accessToken") or (body.get("data") or {}).get("accessToken") or ""
            if token:
                hdrs["Authorization"] = f"Bearer {token}"
            actor_client.cookies.clear()
            session["headers"] = hdrs
        self._tokens[actor_key] = session
        return session

    def request_json(
        self,
        *,
        actor_key: str,
        endpoint_key: str,
        path_params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> tuple[int, dict[str, Any], float]:
        ep = self.routes["endpoints"][endpoint_key]
        method = ep["method"].upper()
        base = self.sag_base if ep.get("base") == "sag" else self.be_base
        path = ep["path"].format(**(path_params or {}))
        url = f"{base}{path}"
        session = self._login(actor_key)
        if session["loginStatus"] in {401, 403}:
            return session["loginStatus"], {"code": "AUTHENTICATION_FAILED"}, 0.0
        headers = dict(session["headers"])
        actor_client: httpx.Client = session["client"]

        last_err: Exception | None = None
        for attempt in range(self.max_retries + 1):
            t0 = time.perf_counter()
            try:
                resp = actor_client.request(method, url, headers=headers, json=json_body, params=params)
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                try:
                    data = resp.json()
                except ValueError:
                    data = {"rawText": resp.text[:500]}
                if resp.status_code >= 500 and attempt < self.max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                return resp.status_code, data, elapsed_ms
            except httpx.HTTPError as exc:
                last_err = exc
                if attempt < self.max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise
        assert last_err is not None
        raise last_err


def score_from_raw_records(
    *,
    feature: str,
    raw_records: list[dict[str, Any]],
    evidence_class: str,
    holdout_v2: bool = False,
    include_policy_sensitivity: bool = False,
    eval_root: Path = EVAL_ROOT,
) -> dict[str, Any]:
    """Deterministically score raw per-case response records against frozen cases + thresholds."""
    thresholds_doc = json.loads((eval_root / "eval/thresholds.json").read_text(encoding="utf-8"))
    rel_file = HOLDOUT_V2_G06_FILE if (holdout_v2 and feature == "G06") else FEATURE_FILES[feature]
    case_doc = json.loads((eval_root / rel_file).read_text(encoding="utf-8"))
    cases_by_id = {c["caseId"]: c for c in case_doc["cases"]}

    scored: list[dict[str, Any]] = []
    for rec in raw_records:
        cid = rec["caseId"]
        case = cases_by_id[cid]
        payload = rec["normalizedResult"]
        if feature == "G06":
            defaults = case_doc["defaults"].get(case["projectKey"], {})
            scored.append(score_g06_case(case, payload, defaults, k=int(case_doc.get("k", 5))))
        elif feature == "G12":
            scored.append(score_g12_case(case, payload, case_doc["defaults"]))
        elif feature == "G09":
            scored.append(
                score_g09_case(
                    case,
                    payload,
                    case_doc["requiredExplainabilityFields"],
                    case_doc["defaults"],
                )
            )
        elif feature == "G13":
            scored.append(score_g13_case(case, payload, case_doc["defaults"]))
        elif feature == "G10":
            scored.append(score_g10_case(case, payload, case_doc["defaults"]))
        else:
            raise ValueError(f"Unknown feature: {feature}")

    aggregators = {
        "G06": aggregate_g06,
        "G12": aggregate_g12,
        "G09": aggregate_g09,
        "G13": aggregate_g13,
        "G10": aggregate_g10,
    }
    metrics_summary = aggregators[feature](scored, thresholds_doc, evidence_class=evidence_class)
    hard_failures = [m for m in metrics_summary.values() if isinstance(m, dict) and m.get("hard") and m.get("status") == "FAIL"]
    out: dict[str, Any] = {
        "feature": feature,
        "datasetSplit": "holdout_v2" if holdout_v2 else "standard",
        "evidenceClass": evidence_class,
        "caseCount": len(scored),
        "hardGateFailures": [m["metricId"] for m in hard_failures],
        "metrics": metrics_summary,
        "perCase": scored,
    }
    if feature == "G06" and include_policy_sensitivity:
        seed_doc = json.loads((eval_root / "seed/w4_seed_corpus.json").read_text(encoding="utf-8"))
        out["policyValidSensitivity"] = policy_valid_g06_sensitivity(
            case_doc=case_doc,
            raw_records=raw_records,
            seed_doc=seed_doc,
            thresholds_doc=thresholds_doc,
            evidence_class=evidence_class,
        )
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Wave 4 AI Evaluation Harness")
    parser.add_argument("--feature", choices=sorted(FEATURE_FILES.keys()), required=True)
    parser.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    parser.add_argument("--smoke", action="store_true", help="Run curated smoke subset of frozen test cases")
    parser.add_argument("--holdout-v2", action="store_true", help="Run independent SHA-256 locked G06 holdout_v2 set")
    parser.add_argument("--policy-sensitivity", action="store_true", help="Include policy-valid ACL sensitivity analysis for G06")
    parser.add_argument(
        "--evidence-class",
        choices=sorted(ALLOWED_EVIDENCE_CLASSES),
        default="MOCK_PROVIDER",
    )
    parser.add_argument("--paid-provider", action="store_true", help="Mark provider as paid (requires approved cap)")
    parser.add_argument("--local-model-url", default=None, help="Loopback URL for authorized local real model")
    parser.add_argument("--approved-cap-usd", type=float, default=0.0)
    parser.add_argument("--cap-approval-ref", default="UNAPPROVED")
    parser.add_argument("--score-raw-jsonl", type=Path, default=None, help="Score an existing raw JSONL capture offline")
    parser.add_argument("--id-map", type=Path, default=None, help="Path to local untracked eval_corpus_id_map.json")
    parser.add_argument("--accounts-json", type=Path, default=None, help="Path to local untracked accounts JSON")
    parser.add_argument("--run-id", default=None, help="Run ID for checkpoints and raw_results folder")
    parser.add_argument("--skip-mutations", action="store_true", help="Skip cases requiring controlled mutationScenario")
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--routes", type=Path, default=DEFAULT_ROUTES_PATH)
    parser.add_argument("--check-plan-only", action="store_true", help="Verify manifest, guards, and selected cases without HTTP calls")
    args = parser.parse_args(argv)

    manifest_errors = verify_manifest(EVAL_ROOT, MANIFEST_PATH)
    if args.holdout_v2:
        manifest_errors.extend(verify_holdout_v2_manifest(EVAL_ROOT, HOLDOUT_V2_MANIFEST_PATH))
    if manifest_errors:
        for err in manifest_errors:
            print(f"MANIFEST ERROR: {err}", file=sys.stderr)
        return 2

    validate_execution_guard(
        evidence_class=args.evidence_class,
        is_paid_provider=args.paid_provider,
        local_model_url=args.local_model_url,
        approved_cap_usd=args.approved_cap_usd,
        approval_ref=args.cap_approval_ref,
    )

    _, selected = select_cases(args.feature, split=args.split, smoke=args.smoke, holdout_v2=args.holdout_v2)

    if args.score_raw_jsonl is not None:
        raw_records = [
            json.loads(line)
            for line in args.score_raw_jsonl.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        report = score_from_raw_records(
            feature=args.feature,
            raw_records=raw_records,
            evidence_class=args.evidence_class,
            holdout_v2=args.holdout_v2,
            include_policy_sensitivity=args.policy_sensitivity,
        )
        out_json = json.dumps(report, indent=2, ensure_ascii=False)
        if args.output_dir:
            args.output_dir.mkdir(parents=True, exist_ok=True)
            (args.output_dir / f"{args.feature.lower()}_summary.json").write_text(out_json + "\n", encoding="utf-8")
        print(out_json)
        return 0

    if args.check_plan_only:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        tracker = CostBudgetTracker(
            approved_cap_usd=args.approved_cap_usd,
            approval_ref=args.cap_approval_ref,
        )
        plan = {
            "timestampUtc": dt.datetime.now(dt.UTC).isoformat(),
            "manifestId": manifest["manifestId"],
            "feature": args.feature,
            "split": "smoke" if args.smoke else args.split,
            "evidenceClass": args.evidence_class,
            "selectedCaseCount": len(selected),
            "selectedCaseIds": [c["caseId"] for c in selected],
            "budget": tracker.summary(),
            "routesFile": str(args.routes),
        }
        print(json.dumps(plan, indent=2, ensure_ascii=False))
        return 0

    runners = {
        "G06": execute_g06_case,
        "G12": execute_g12_case,
        "G09": execute_g09_case,
        "G13": execute_g13_case,
        "G10": execute_g10_case,
    }
    if args.id_map and args.accounts_json and args.feature in runners:
        routes = json.loads(args.routes.read_text(encoding="utf-8"))
        id_map = json.loads(args.id_map.read_text(encoding="utf-8"))
        accounts = json.loads(args.accounts_json.read_text(encoding="utf-8"))
        run_id = args.run_id or f"w4-{args.feature.lower()}-{dt.datetime.now(dt.UTC).strftime('%Y%m%dT%H%M%SZ')}"
        out_dir = (args.output_dir or (EVAL_ROOT / "out")) / run_id
        out_dir.mkdir(parents=True, exist_ok=True)
        ckpt_path = out_dir / "raw_cases.jsonl"
        existing = load_checkpoints(ckpt_path)

        tracker = CostBudgetTracker(
            approved_cap_usd=args.approved_cap_usd,
            approval_ref=args.cap_approval_ref,
            ledger_path=out_dir / "cost_ledger.jsonl",
        )
        client = IsolatedEnvClient(routes=routes, id_map=id_map, accounts=accounts)
        exec_fn = runners[args.feature]
        records: list[dict[str, Any]] = []
        try:
            for case in selected:
                if args.skip_mutations and case.get("mutationScenario"):
                    continue
                cid = case["caseId"]
                if cid in existing:
                    records.append(existing[cid])
                    continue
                if args.feature not in {"G06", "G09"}:
                    tracker.assert_can_spend(0.005, is_paid_provider=args.paid_provider)
                rec = exec_fn(client=client, case=case, id_map=id_map)
                append_checkpoint(ckpt_path, rec)
                records.append(rec)
        finally:
            client.close()

        summary = score_from_raw_records(
            feature=args.feature,
            raw_records=records,
            evidence_class=args.evidence_class,
            holdout_v2=args.holdout_v2,
            include_policy_sensitivity=args.policy_sensitivity or (args.feature == "G06"),
        )
        summary["runId"] = run_id
        summary["budget"] = tracker.summary()
        (out_dir / f"{args.feature.lower()}_summary.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0

    print(
        "Live execution requires --id-map, --accounts-json, and feature runner support. "
        "Use --check-plan-only or --score-raw-jsonl until features land.",
        file=sys.stderr,
    )
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
