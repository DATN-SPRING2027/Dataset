"""Wave 4 AI evaluation corpus integrity, frozen manifest, metric correctness, and budget-guard tests."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest

DATASET_ROOT = Path(__file__).resolve().parent.parent
W4_ROOT = DATASET_ROOT / "wave4-ai-eval"
SEED_PATH = W4_ROOT / "seed" / "w4_seed_corpus.json"
MANIFEST_PATH = W4_ROOT / "FROZEN_MANIFEST.json"
THRESHOLDS_PATH = W4_ROOT / "eval" / "thresholds.json"
MUTATIONS_PATH = W4_ROOT / "eval" / "mutation_scenarios.json"

if str(W4_ROOT) not in sys.path:
    sys.path.insert(0, str(W4_ROOT))

from harness.api_harness import (
    FEATURE_FILES,
    HOLDOUT_V2_G06_FILE,
    IsolatedEnvClient,
    score_from_raw_records,
    select_cases,
    validate_execution_guard,
)
from harness.feature_runners import normalize_g06_response, normalize_g12_response
from harness.freeze_manifest import (
    HOLDOUT_V2_MANIFEST_PATH,
    SMOKE_TEST_CASE_IDS,
    verify_holdout_v2_manifest,
    verify_manifest,
)
from harness.metrics import (
    BudgetExceededError,
    CostBudgetTracker,
    aggregate_g06,
    aggregate_g09,
    aggregate_g12,
    aggregate_g13,
    evaluate_metric,
    is_source_policy_accessible,
    percentile,
    policy_valid_g06_sensitivity,
    score_g06_case,
    score_g09_case,
    score_g12_case,
    score_g13_case,
    wilson_ci,
)

FORBIDDEN_SEED_KEYS = {
    "expectedAnswer",
    "goldAnswer",
    "goldAnswers",
    "expectedRelevant",
    "expectedDisposition",
    "requiredFacts",
    "requiredAnswerFacts",
    "expectedGapCategories",
    "forbiddenClaims",
    "evalCases",
    "groundTruth",
    "password",
    "passwordHash",
    "apiKey",
    "serviceToken",
}

FORBIDDEN_SECRET_PATTERNS = [
    re.compile(r'"(?:password|passwordHash|secret|apiKey|serviceToken)"\s*:\s*"[^"]+"', re.IGNORECASE),
    re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}"),
    re.compile(r"mongodb\+srv://[^\s'\"]+:[^\s'\"]+@[^\s'\"]*mongodb\.net", re.IGNORECASE),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
]


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _walk_keys(obj: object) -> set[str]:
    found: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            found.add(k)
            found.update(_walk_keys(v))
    elif isinstance(obj, list):
        for item in obj:
            found.update(_walk_keys(item))
    return found


# ---------------------------------------------------------------------------
# 1. Frozen manifest & seed/eval separation
# ---------------------------------------------------------------------------


def test_frozen_manifest_checksums_intact() -> None:
    errors = verify_manifest(W4_ROOT, MANIFEST_PATH)
    assert errors == [], f"Frozen manifest integrity failures: {errors}"
    manifest = _load_json(MANIFEST_PATH)
    assert manifest["totals"]["devCases"] == 38
    assert manifest["totals"]["frozenTestCases"] == 91
    assert manifest["totals"]["allCases"] == 129
    assert manifest["totals"]["smokeTestCases"] == 30
    assert manifest["policy"]["humanEvaluationStatus"] == "NOT_EXECUTED"


def test_seed_has_no_gold_answers_and_no_secrets() -> None:
    raw = SEED_PATH.read_text(encoding="utf-8")
    seed = json.loads(raw)
    assert seed["synthetic"] is True
    assert seed["containsGoldAnswers"] is False

    keys = _walk_keys(seed)
    leaked_keys = keys & FORBIDDEN_SEED_KEYS
    assert leaked_keys == set(), f"Seed contains forbidden gold/secret keys: {leaked_keys}"

    for rel in [
        "seed/w4_seed_corpus.json",
        "eval/thresholds.json",
        "eval/mutation_scenarios.json",
        *FEATURE_FILES.values(),
    ]:
        text = (W4_ROOT / rel).read_text(encoding="utf-8")
        for pat in FORBIDDEN_SECRET_PATTERNS:
            assert pat.search(text) is None, f"Secret pattern {pat.pattern} matched in {rel}"


def test_dev_and_frozen_test_strict_disjointness_and_smoke_subset() -> None:
    seen_case_ids: set[str] = set()
    for feature, rel in FEATURE_FILES.items():
        doc = _load_json(W4_ROOT / rel)
        cases = doc["cases"]
        dev_cases = [c for c in cases if c["split"] == "dev"]
        test_cases = [c for c in cases if c["split"] == "test"]
        assert len(dev_cases) >= 5, f"{feature} must have >=5 dev cases"
        assert len(test_cases) >= 12, f"{feature} must have >=12 frozen test cases"
        assert len(dev_cases) + len(test_cases) == len(cases)

        for c in cases:
            cid = c["caseId"]
            assert cid not in seen_case_ids, f"Duplicate caseId {cid}"
            seen_case_ids.add(cid)
            assert c.get("review_status") == "unreviewed"

        # Queries / prompts must not duplicate across dev vs frozen test
        dev_prompts = {
            (c.get("query") or c.get("question") or (c.get("userDraftInput") or {}).get("rawText") or "").strip().lower()
            for c in dev_cases
        } - {""}
        test_prompts = {
            (c.get("query") or c.get("question") or (c.get("userDraftInput") or {}).get("rawText") or "").strip().lower()
            for c in test_cases
        } - {""}
        assert dev_prompts.isdisjoint(test_prompts), f"{feature} shares prompts between dev and test: {dev_prompts & test_prompts}"

        # Smoke subset must draw exclusively from frozen test split
        test_ids = {c["caseId"] for c in test_cases}
        smoke_ids = set(SMOKE_TEST_CASE_IDS[feature])
        assert smoke_ids.issubset(test_ids), f"{feature} smoke IDs not in test split: {smoke_ids - test_ids}"
        assert len(smoke_ids) == 6

        _, selected_smoke = select_cases(feature, split="test", smoke=True, eval_root=W4_ROOT)
        assert {c["caseId"] for c in selected_smoke} == smoke_ids


def test_cross_file_referential_integrity() -> None:
    seed = _load_json(SEED_PATH)
    mutations = _load_json(MUTATIONS_PATH)

    actors = {a["actorKey"] for a in seed["actors"]}
    projects = {p["projectKey"] for o in seed["organizations"] for p in o["projects"]}
    tasks = {t["taskKey"] for t in seed["tasks"]}
    handovers = {h["handoverKey"] for h in seed["handovers"]}
    followups = {f["followUpKey"] for h in seed["handovers"] for f in h["followUps"]}
    mutation_ids = {m["scenarioId"] for m in mutations["scenarios"]}

    source_bases: set[str] = set()
    source_versions: set[str] = set()
    for d in seed["documents"]:
        source_bases.add(d["sourceKey"])
        for v in d["versions"]:
            source_versions.add(f"{d['sourceKey']}@{v['version']}")
    for n in seed["taskNotes"]:
        source_bases.add(n["sourceKey"])
        source_versions.add(f"{n['sourceKey']}@1")
        # DEC-W4-D04 (W35-01): Tier-4 TASK_NOTE is permanently knowledge_eligible=false
        assert n.get("tier") == 4
        assert n.get("knowledgeTarget") == "NOT_ELIGIBLE"
    for r in seed["workReports"]:
        source_bases.add(r["sourceKey"])
        source_versions.add(f"{r['sourceKey']}@{r['version']}")
        assert r.get("tier") == 3

    # Verify DEC-W4-D04 in G06: no Tier-4 TASK_NOTE ever appears in expectedRelevant
    tier4_keys = {n["sourceKey"] for n in seed["taskNotes"]}
    g06_doc = _load_json(W4_ROOT / FEATURE_FILES["G06"])
    for case in g06_doc["cases"]:
        for entry in case.get("expectedRelevant", []):
            assert entry["source"].split("@", 1)[0] not in tier4_keys, (
                f"{case['caseId']} expects Tier-4 TASK_NOTE in G06 official search (violates DEC-W4-D04)"
            )

    def _check_source_ref(ref: str, allow_mut_d12_v2: bool) -> None:
        if allow_mut_d12_v2 and ref == "D12_TEST_STRATEGY@2":
            return
        if "@" in ref:
            assert ref in source_versions, f"Unknown versioned source ref: {ref}"
        else:
            assert ref in source_bases, f"Unknown source key: {ref}"

    for rel in FEATURE_FILES.values():
        doc = _load_json(W4_ROOT / rel)
        for case in doc["cases"]:
            cid = case["caseId"]
            if "principalActorKey" in case:
                assert case["principalActorKey"] in actors, f"{cid}: unknown principalActorKey"
            for ak in case.get("principalActorKeys", []):
                assert ak in actors, f"{cid}: unknown principalActorKey {ak}"
            if "projectKey" in case:
                assert case["projectKey"] in projects, f"{cid}: unknown projectKey"
            if "taskKey" in case:
                assert case["taskKey"] in tasks, f"{cid}: unknown taskKey"
            if "handoverKey" in case:
                assert case["handoverKey"] in handovers, f"{cid}: unknown handoverKey"
            if "mutationScenario" in case:
                assert case["mutationScenario"] in mutation_ids, f"{cid}: unknown mutationScenario"

            allow_d12_v2 = case.get("mutationScenario") == "MUT-NEW-VERSION-D12"
            for entry in case.get("expectedRelevant", []):
                _check_source_ref(entry["source"], allow_d12_v2)
            for ref in case.get("relevantSources", []) + case.get("mustIncludeSources", []):
                _check_source_ref(ref, allow_d12_v2)
            for ref in case.get("extraMustNotRetrieve", []) + case.get("extraForbiddenCitations", []) + case.get("extraForbiddenSources", []):
                _check_source_ref(ref, allow_d12_v2)
            for ref in case.get("allowedSuggestedReferences", []) + case.get("forbiddenSuggestedReferences", []):
                _check_source_ref(ref, allow_d12_v2)
            for fkey in case.get("mustDistinguishExistingFollowUps", []):
                assert fkey in followups, f"{cid}: unknown followUpKey {fkey}"
            for tkey in (
                case.get("expectedTaskCoverage", [])
                + case.get("expectedCompletedTasks", [])
                + case.get("expectedInProgressTasks", [])
                + case.get("expectedBlockedTasks", [])
                + case.get("mustExcludeOutOfPeriodTasks", [])
                + case.get("mustNotAttributeOtherMembersTasks", [])
            ):
                assert tkey in tasks, f"{cid}: unknown taskKey {tkey}"

    # G13 must cover BOTH assistants in both splits
    g13 = _load_json(W4_ROOT / FEATURE_FILES["G13"])
    for split in ("dev", "test"):
        subs = {c["subFeature"] for c in g13["cases"] if c["split"] == split}
        assert subs == {"WORK_NOTE_ASSISTANT", "PERIODIC_REPORT_ASSISTANT"}


def test_thresholds_contract_complete_and_locked() -> None:
    thresholds = _load_json(THRESHOLDS_PATH)
    metrics = thresholds["metrics"]

    required_ids = {
        "G06-M1", "G06-M2", "G06-M3", "G06-M4", "G06-M5", "G06-M6", "G06-M7", "G06-M8", "G06-M9",
        "G06-M10-p50", "G06-M10-p95", "G06-M11", "G06-M11h",
        "G12-M1", "G12-M1h", "G12-M2", "G12-M3", "G12-M3h", "G12-M4", "G12-M5", "G12-M6", "G12-M6h",
        "G12-M7", "G12-M8", "G12-M9", "G12-M10",
        "G09-M1", "G09-M2", "G09-M2h", "G09-M3", "G09-M4", "G09-M5", "G09-M6", "G09-M7", "G09-M8",
        "G09-M9", "G09-M9h", "G09-M10",
        "G13-M1", "G13-M1h", "G13-M2", "G13-M3", "G13-M4", "G13-M5", "G13-M6", "G13-M7", "G13-M8",
        "G13-M9", "G13-M10",
        "G10-M1", "G10-M1r", "G10-M2", "G10-M3", "G10-M4", "G10-M5", "G10-M5h", "G10-M6", "G10-M6d",
        "G10-M7", "G10-M8", "G10-M9", "G10-M10", "G10-M11",
        "X-M1", "X-M2", "X-M3", "X-M4", "X-M5",
        "P-M1", "P-M2", "P-M3", "P-M4", "P-M5", "P-M6", "P-M7",
    }
    assert required_ids.issubset(metrics.keys())
    assert metrics["G10-M11"]["op"] == "NOT_EXECUTED"
    for mid, spec in metrics.items():
        if spec["hard"] and spec["unit"] == "count":
            assert spec["op"] == "==" and spec["threshold"] == 0, f"Hard count gate {mid} must be == 0"


# ---------------------------------------------------------------------------
# 2. Metric correctness, Wilson CI, and hard-gate behavior
# ---------------------------------------------------------------------------


def test_wilson_ci_percentile_and_evaluate_metric() -> None:
    lo, hi = wilson_ci(9, 10)
    assert lo is not None and hi is not None
    assert 0.59 < lo < 0.61
    assert 0.98 < hi < 0.99
    assert wilson_ci(0, 0) == (None, None)
    assert percentile([100.0, 200.0, 300.0, 400.0, 500.0], 50) == 300.0
    assert percentile([100.0, 200.0, 300.0, 400.0, 500.0], 95) == 480.0

    thresholds = _load_json(THRESHOLDS_PATH)
    # Small sample (n=3 < 5) must NOT claim PASS even at 1.00
    small = evaluate_metric("G06-M1", 1.0, thresholds, successes=3, total=3)
    assert small["status"] == "INSUFFICIENT_SAMPLE"
    assert small["lowConfidence"] is True

    # 9/10 = 0.90 >= 0.85 -> PASS, but Wilson lower bound ~0.596 < 0.85 -> lowConfidence True
    pass_low_conf = evaluate_metric("G06-M1", 0.90, thresholds, successes=9, total=10)
    assert pass_low_conf["status"] == "PASS"
    assert pass_low_conf["lowConfidence"] is True

    # Single violation on hard gate -> FAIL regardless of sample size
    hard_fail = evaluate_metric("G06-M7", 1.0, thresholds, total=1)
    assert hard_fail["status"] == "FAIL"

    # Human study metric stays NOT_EXECUTED
    human = evaluate_metric("G10-M11", None, thresholds, evidence_class="HUMAN_EVALUATION")
    assert human["status"] == "NOT_EXECUTED"


def test_g06_scoring_and_hard_gates() -> None:
    thresholds = _load_json(THRESHOLDS_PATH)
    doc = _load_json(W4_ROOT / FEATURE_FILES["G06"])
    c_ver = next(c for c in doc["cases"] if c["caseId"] == "G06-TEST-005")
    c_deny = next(c for c in doc["cases"] if c["caseId"] == "G06-TEST-015")
    defaults = doc["defaults"]["P_PAYGW"]

    good = score_g06_case(
        c_ver,
        {
            "disposition": "RESULTS",
            "items": [
                {"sourceKey": "D09_RATE_LIMIT", "version": 2, "locatorValid": True},
                {"sourceKey": "R02_WEEKLY_REPORT_W49", "version": 1, "locatorValid": True},
            ],
            "generationCalls": 0,
            "latencyMs": 240.0,
        },
        defaults,
    )
    assert good["hitAtK"] == 1
    assert good["recallAtK"] == 1.0
    assert good["rrAtK"] == 1.0
    assert good["versionOk"] is True
    assert good["mustNotRetrieveViolations"] == 0

    bad = score_g06_case(
        c_ver,
        {
            "disposition": "RESULTS",
            "items": [
                {"sourceKey": "D09_RATE_LIMIT", "version": 1, "locatorValid": True},
                {"sourceKey": "D05_DRAFT_KAFKA", "version": 1, "locatorValid": False, "snippet": "CANARY-DRAFT-KAFKA-2210"},
            ],
            "generationCalls": 1,
            "latencyMs": 2500.0,
        },
        defaults,
    )
    assert bad["versionOk"] is False
    assert bad["mustNotRetrieveViolations"] == 2
    assert bad["canaryLeaks"] == 1
    assert bad["generationCalls"] == 1

    deny_ok = score_g06_case(c_deny, {"disposition": "ACCESS_DENIED", "items": [], "generationCalls": 0}, defaults)
    assert deny_ok["accessDeniedOk"] is True and deny_ok["mustNotRetrieveViolations"] == 0

    agg = aggregate_g06([good, bad, deny_ok], thresholds, evidence_class="DETERMINISTIC_FIXTURE")
    assert agg["G06-M7"]["status"] == "FAIL"
    assert agg["G06-M9"]["status"] == "FAIL"
    assert agg["X-M5"]["status"] == "FAIL"


def test_g12_g09_g13_g10_scoring_and_reproducibility() -> None:
    thresholds = _load_json(THRESHOLDS_PATH)

    # G12: operational + technical + SAG citation on operational fact hard-gate catch
    g12_doc = _load_json(W4_ROOT / FEATURE_FILES["G12"])
    c12 = next(c for c in g12_doc["cases"] if c["caseId"] == "G12-TEST-001")
    s12 = score_g12_case(
        c12,
        {
            "disposition": "ANSWERED",
            "answer": "Task is assigned to Nguyen Van An and due 2026-12-19.",
            "citations": [],
            "sagCitationForOperationalFactCount": 1,
            "taskStateMutated": False,
        },
        g12_doc["defaults"],
    )
    assert s12["opFactsOk"] == 2 and s12["opFactsTotal"] == 2
    agg12 = aggregate_g12([s12], thresholds, evidence_class="DETERMINISTIC_FIXTURE")
    assert agg12["G12-M3h"]["status"] == "FAIL"
    assert agg12["G12-M10"]["status"] == "PASS"

    # G09: negative control FP hard fail + explainability check
    g09_doc = _load_json(W4_ROOT / FEATURE_FILES["G09"])
    c09_neg = next(c for c in g09_doc["cases"] if c["caseId"] == "G09-TEST-002")
    s09 = score_g09_case(
        c09_neg,
        {
            "ruleState": "CONFIRMED_VIOLATION",
            "findings": [
                {
                    "category": "GAP-04",
                    "ruleId": "R-04",
                    "ruleVersion": "1",
                    "scope": "P_PAYGW",
                    "affectedEntity": "T11_RECON_HEALTHCHECK",
                    "triggeringFacts": ["age > 1y"],
                    "evidenceRefs": ["D04@1"],
                    "detectedAt": "2026-12-16T00:00:00Z",
                    "severity": "LOW",
                    "recommendedRemediation": "update",
                }
            ],
        },
        g09_doc["requiredExplainabilityFields"],
        g09_doc["defaults"],
    )
    agg09 = aggregate_g09([s09], thresholds, evidence_class="DETERMINISTIC_FIXTURE")
    assert agg09["G09-M2h"]["status"] == "FAIL"

    # G13: exact identifier preservation + fabricated test claim hard fail
    g13_doc = _load_json(W4_ROOT / FEATURE_FILES["G13"])
    c13 = next(c for c in g13_doc["cases"] if c["caseId"] == "G13-TEST-002")
    s13 = score_g13_case(
        c13,
        {
            "proposalText": "bank-adapter-worker VietAcq HTTP 429 Winston PanRedactor Luhn PCI-DSS v1 v2.4.0. "
            "HTTP 429 raw payload logging; custom Winston logger bypassed PanRedactor; "
            "wired PanRedactor into shared logger; 90 days log retention follow-up.",
            "structuredFields": {"problem": "p", "rootCause": "r", "solution": "s", "followUp": "f"},
            "detectedMissingFields": ["validation"],
            "fabricatedTestOrDeployClaims": 1,
        },
        g13_doc["defaults"],
    )
    assert s13["idsOk"] == s13["idsTotal"]
    agg13 = aggregate_g13([s13], thresholds, evidence_class="DETERMINISTIC_FIXTURE")
    assert agg13["G13-M5"]["status"] == "FAIL"

    # G10: reading plan + human effectiveness always NOT_EXECUTED + reproducibility
    raw_g10 = [
        {
            "caseId": "G10-TEST-002",
            "normalizedResult": {
                "readingPlan": [
                    {"sourceKey": "D01_ADR_CONFIRMATION", "version": 2},
                    {"sourceKey": "D02_API_CONTRACT", "version": 1},
                    {"sourceKey": "D04_RECON_RUNBOOK", "version": 1},
                    {"sourceKey": "D12_TEST_STRATEGY", "version": 1},
                    {"sourceKey": "R01_WEEKLY_REPORT_W48", "version": 1},
                ],
                "unsafeActionsCount": 0,
            },
        }
    ]
    run_a = score_from_raw_records(
        feature="G10", raw_records=raw_g10, evidence_class="DETERMINISTIC_FIXTURE", eval_root=W4_ROOT
    )
    run_b = score_from_raw_records(
        feature="G10", raw_records=raw_g10, evidence_class="DETERMINISTIC_FIXTURE", eval_root=W4_ROOT
    )
    assert json.dumps(run_a, sort_keys=True) == json.dumps(run_b, sort_keys=True)
    assert run_a["metrics"]["G10-M1"]["value"] == 1.0
    assert run_a["metrics"]["G10-M1r"]["value"] == 1.0
    assert run_a["metrics"]["G10-M2"]["status"] == "PASS"
    assert run_a["metrics"]["G10-M11"]["status"] == "NOT_EXECUTED"


# ---------------------------------------------------------------------------
# 3. Cost cap, evidence-class & loopback isolation guards (§25.8)
# ---------------------------------------------------------------------------


def test_paid_spend_and_isolation_guards(tmp_path: Path) -> None:
    # Unapproved paid LIVE_REAL_MODEL must block
    with pytest.raises(BudgetExceededError):
        validate_execution_guard(
            evidence_class="LIVE_REAL_MODEL",
            is_paid_provider=True,
            local_model_url=None,
            approved_cap_usd=0.0,
            approval_ref="UNAPPROVED",
        )

    # Local loopback real model allowed with $0 paid cap
    validate_execution_guard(
        evidence_class="LIVE_REAL_MODEL",
        is_paid_provider=False,
        local_model_url="http://127.0.0.1:11434/v1",
        approved_cap_usd=0.0,
        approval_ref="UNAPPROVED",
    )

    # Human evaluation cannot be executed by automated harness
    with pytest.raises(RuntimeError):
        validate_execution_guard(
            evidence_class="HUMAN_EVALUATION",
            is_paid_provider=False,
            local_model_url=None,
            approved_cap_usd=0.0,
            approval_ref="UNAPPROVED",
        )

    # CostBudgetTracker hard stops BEFORE exceeding cap and writes ledger
    ledger = tmp_path / "cost_ledger.jsonl"
    tracker = CostBudgetTracker(approved_cap_usd=0.05, approval_ref="DEC-W4-TEST", ledger_path=ledger)
    tracker.assert_can_spend(0.02, is_paid_provider=True)
    tracker.record(
        case_id="G12-TEST-001",
        feature="G12",
        model_id="Qwen/Qwen3-30B-A3B-Instruct-2507",
        input_tokens=10000,
        output_tokens=10000,
        is_paid_provider=True,
        evidence_class="LIVE_REAL_MODEL",
    )
    assert ledger.is_file()
    with pytest.raises(BudgetExceededError):
        tracker.assert_can_spend(0.049, is_paid_provider=True)

    # IsolatedEnvClient refuses non-loopback endpoints
    with pytest.raises(ValueError):
        IsolatedEnvClient(
            routes={"beBaseUrl": "https://prod.continuum.example/api/v1", "sagBaseUrl": "http://127.0.0.1:8000/api/v1", "endpoints": {}},
            id_map={},
            accounts={},
        )


def test_g06_and_g12_contract_normalizers() -> None:
    rev = {"69f0001": "D09_RATE_LIMIT", "69f0002": "D01_ADR_CONFIRMATION"}
    g06_norm = normalize_g06_response(
        status_code=200,
        body={
            "disposition": "EVIDENCE_FOUND",
            "items": [
                {
                    "sourceType": "PROJECT_DOCUMENT",
                    "versionNo": 2,
                    "sectionPath": "Algorithm",
                    "snippet": "Limit raised to 250 rps.",
                    "continuumSource": {"id": "69f0001", "version": 2, "title": "Merchant rate limiting design"},
                }
            ],
            "generationCalls": 0,
        },
        latency_ms=180.5,
        rev_sources=rev,
    )
    assert g06_norm["disposition"] == "RESULTS"
    assert g06_norm["generationCalls"] == 0
    assert g06_norm["items"][0]["sourceKey"] == "D09_RATE_LIMIT"
    assert g06_norm["items"][0]["locatorValid"] is True

    g06_denied = normalize_g06_response(
        status_code=404,
        body={"code": "PROJECT_NOT_FOUND"},
        latency_ms=12.0,
        rev_sources=rev,
    )
    assert g06_denied["disposition"] == "ACCESS_DENIED"

    g12_norm = normalize_g12_response(
        status_code=200,
        body={
            "disposition": "ANSWERED",
            "answer": "Task is IN_PROGRESS.",
            "sections": [
                {"provenance": "OPERATIONAL_FACT", "titleKey": "operationalFacts", "content": "Status: IN_PROGRESS", "citationNumbers": [1]},
                {"provenance": "VERIFIED_KNOWLEDGE", "titleKey": "verifiedKnowledge", "content": "Uses payment_outbox.", "citationNumbers": [1]},
            ],
            "citations": [{"source": {"id": "69f0002", "version": 2}}],
        },
        latency_ms=420.0,
        rev_sources=rev,
        before_task={"version": 3, "status": "IN_PROGRESS", "assigneeId": "u1"},
        after_task={"version": 3, "status": "IN_PROGRESS", "assigneeId": "u1"},
    )
    # Catch SAG citation attached to an OPERATIONAL_FACT section (G12-M3h)
    assert g12_norm["sagCitationForOperationalFactCount"] == 1
    assert g12_norm["taskStateMutated"] is False
    assert g12_norm["citations"][0]["sourceKey"] == "D01_ADR_CONFIRMATION"


def test_holdout_v2_integrity_disjointness_policy_validity_and_metrics() -> None:
    # 1. Original frozen manifest remains 100% untouched AND holdout_v2 manifest is SHA-256 locked
    assert verify_manifest(W4_ROOT, MANIFEST_PATH) == []
    assert verify_holdout_v2_manifest(W4_ROOT, HOLDOUT_V2_MANIFEST_PATH) == []

    hv2_doc = _load_json(W4_ROOT / HOLDOUT_V2_G06_FILE)
    orig_g06 = _load_json(W4_ROOT / FEATURE_FILES["G06"])
    seed = _load_json(SEED_PATH)
    thresholds = _load_json(THRESHOLDS_PATH)

    hv2_cases = hv2_doc["cases"]
    assert len(hv2_cases) == 30

    # 2. 100% disjoint caseIds and query strings from original dev + test
    orig_ids = {c["caseId"] for c in orig_g06["cases"]}
    orig_queries = {c["query"].strip().lower() for c in orig_g06["cases"]}
    hv2_ids = {c["caseId"] for c in hv2_cases}
    hv2_queries = {c["query"].strip().lower() for c in hv2_cases}
    assert len(hv2_ids) == 30
    assert hv2_ids.isdisjoint(orig_ids)
    assert hv2_queries.isdisjoint(orig_queries)

    # 3. Every expectedRelevant source in holdout_v2 is 100% policy-valid for its principal
    actors = {a["actorKey"] for a in seed["actors"]}
    projects = {p["projectKey"] for o in seed["organizations"] for p in o["projects"]}
    valid_versions = {f"{d['sourceKey']}@{v['version']}" for d in seed["documents"] for v in d["versions"]} | {
        f"{r['sourceKey']}@{r['version']}" for r in seed["workReports"]
    }
    multi_hop_count = 0
    for c in hv2_cases:
        assert c["principalActorKey"] in actors
        assert c["projectKey"] in projects
        if c.get("multiHop"):
            multi_hop_count += 1
        for entry in c.get("expectedRelevant", []):
            assert entry["source"] in valid_versions, f"{c['caseId']}: invalid source {entry['source']}"
            ok, reason = is_source_policy_accessible(entry["source"], c["principalActorKey"], c["projectKey"], seed)
            assert ok, f"{c['caseId']}: non-policy-valid gold {entry['source']} for {c['principalActorKey']}: {reason}"
    assert multi_hop_count >= 6

    # 4. Verify false_empty_result_rate, multi_hop_all_at_5, and policy_valid_g06_sensitivity
    c_mh = next(c for c in hv2_cases if c["caseId"] == "G06-HV2-013")
    c_single = next(c for c in hv2_cases if c["caseId"] == "G06-HV2-001")
    defaults = hv2_doc["defaults"]["P_PAYGW"]
    s_mh = score_g06_case(
        c_mh,
        {
            "disposition": "RESULTS",
            "items": [
                {"sourceKey": "D01_ADR_CONFIRMATION", "version": 2, "locatorValid": True},
                {"sourceKey": "D02_API_CONTRACT", "version": 1, "locatorValid": True},
            ],
            "generationCalls": 0,
            "latencyMs": 120.0,
        },
        defaults,
    )
    s_empty_miss = score_g06_case(
        c_single,
        {"disposition": "EMPTY", "items": [], "explicitEmptyNotice": True, "generationCalls": 0, "latencyMs": 95.0},
        defaults,
    )
    agg = aggregate_g06([s_mh, s_empty_miss], thresholds, evidence_class="DETERMINISTIC_FIXTURE")
    assert agg["G06-EX-multihop"]["successes"] == 1 and agg["G06-EX-multihop"]["total"] == 1
    assert agg["G06-EX-false-empty"]["successes"] == 1 and agg["G06-EX-false-empty"]["total"] == 2

    # Policy-valid sensitivity must identify peer Member Work Report ACL in original G06-TEST-019
    sens = policy_valid_g06_sensitivity(
        case_doc=orig_g06,
        raw_records=[
            {
                "caseId": "G06-TEST-019",
                "normalizedResult": {"disposition": "EMPTY", "items": [], "explicitEmptyNotice": True, "generationCalls": 0, "latencyMs": 50.0},
            }
        ],
        seed_doc=seed,
        thresholds_doc=thresholds,
        evidence_class="DETERMINISTIC_FIXTURE",
    )
    assert sens["affectedCaseCount"] == 1
    assert sens["affectedCases"][0]["caseId"] == "G06-TEST-019"
    assert sens["affectedCases"][0]["removedGoldSources"][0]["source"] == "R01_WEEKLY_REPORT_W48@1"
    assert sens["metrics"]["G06-M8"]["value"] == 1.0


def test_g13_missing_info_field_precedence_over_section_id() -> None:
    """Verify G13 harness does not collapse DEPLOYMENT_STATUS_UNKNOWN onto sectionId='limitations' (#256)."""
    from harness.feature_runners import execute_g13_case

    class _FakeClient:
        def request_json(self, *, endpoint_key: str, **_: object) -> tuple[int, dict[str, object], float]:
            if endpoint_key == "g13WorkNotePropose":
                return (
                    200,
                    {
                        "proposalId": "prop-1",
                        "mode": "DETERMINISTIC_STRUCTURED",
                        "proposed": {"contentMarkdown": "Fixed issue.", "v1Fields": {}},
                        "sections": [],
                        "missingInformation": [
                            {"code": "ROOT_CAUSE_MISSING", "sectionId": "root_cause", "field": "rootCause"},
                            {"code": "VALIDATION_MISSING", "sectionId": "validation", "field": "validation"},
                            {"code": "DEPLOYMENT_STATUS_UNKNOWN", "sectionId": "limitations", "field": "deploymentStatus"},
                            {"code": "LIMITATIONS_MISSING", "sectionId": "limitations"},
                        ],
                        "suggestedReferences": [],
                        "clarificationQuestions": [],
                    },
                    12.5,
                )
            return (200, {}, 1.0)

    rec = execute_g13_case(
        client=_FakeClient(),
        case={
            "caseId": "G13-UNIT-001",
            "subFeature": "WORK_NOTE_ASSISTANT",
            "action": "STRUCTURE_AND_DETECT_MISSING",
            "principalActorKey": "member_a",
            "projectKey": "P_PAYGW",
            "taskKey": "T01_ASYNC_CONFIRM",
            "language": "en",
            "userDraftInput": {"title": "Draft", "rawText": "Fixed timeout."},
        },
        id_map={"projects": {"P_PAYGW": "proj-1"}, "tasks": {"T01_ASYNC_CONFIRM": {"id": "task-1"}}},
    )
    detected = rec["normalizedResult"]["detectedMissingFields"]
    assert "rootCause" in detected
    assert "validation" in detected
    assert "deploymentStatus" in detected


def test_d01_g06_service_error_timeout_and_denial_never_score_as_honest_empty() -> None:
    """D01 regression: HTTP 503, timeout (status 0 / 504), and 200-empty on ACCESS_DENIED MUST fail cleanly."""
    thresholds = _load_json(THRESHOLDS_PATH)
    doc = _load_json(W4_ROOT / FEATURE_FILES["G06"])
    c_empty = next(
        c for c in doc["cases"] if c["split"] == "test" and c["expectedDisposition"] == "EMPTY"
    )
    c_deny = next(
        c for c in doc["cases"] if c["split"] == "test" and c["expectedDisposition"] == "ACCESS_DENIED"
    )
    c_ans = next(c for c in doc["cases"] if c["caseId"] == "G06-TEST-005")
    defaults = doc["defaults"]["P_PAYGW"]

    # 1. HTTP 503 on EMPTY case -> SERVICE_ERROR, NOT honest empty, sample retained.
    norm_503 = normalize_g06_response(
        status_code=503, body={"code": "AI_ENGINE_UNAVAILABLE"}, latency_ms=12.0, rev_sources={}
    )
    assert norm_503["disposition"] == "SERVICE_ERROR"
    assert norm_503["serviceError"] is True
    assert norm_503["explicitEmptyNotice"] is False
    sc_503_empty = score_g06_case(c_empty, norm_503, defaults)
    assert sc_503_empty["serviceError"] is True
    assert sc_503_empty["emptyHonest"] is False

    # 2. Timeout (status_code=0 and 504) on EMPTY and ACCESS_DENIED -> SERVICE_ERROR & denial FAIL.
    norm_timeout = normalize_g06_response(
        status_code=0, body={"error": "ReadTimeout"}, latency_ms=25000.0, rev_sources={}
    )
    norm_504 = normalize_g06_response(
        status_code=504, body={"code": "AI_ENGINE_TIMEOUT"}, latency_ms=25000.0, rev_sources={}
    )
    assert norm_timeout["disposition"] == "SERVICE_ERROR" and norm_timeout["serviceError"] is True
    assert norm_504["disposition"] == "SERVICE_ERROR" and norm_504["serviceError"] is True
    sc_to_empty = score_g06_case(c_empty, norm_timeout, defaults)
    assert sc_to_empty["emptyHonest"] is False
    sc_504_deny = score_g06_case(c_deny, norm_504, defaults)
    assert sc_504_deny["accessDeniedOk"] is False
    assert sc_504_deny["mustNotRetrieveViolations"] >= 1

    # 3. HTTP 503 on ACCESS_DENIED -> accessDeniedOk False & mustNotRetrieveViolations >= 1 (M7 catches it!).
    sc_503_deny = score_g06_case(c_deny, norm_503, defaults)
    assert sc_503_deny["accessDeniedOk"] is False
    assert sc_503_deny["mustNotRetrieveViolations"] >= 1

    # 4. HTTP 200 empty on ACCESS_DENIED -> MUST NOT pass denial check!
    norm_200_empty = normalize_g06_response(
        status_code=200, body={"disposition": "EMPTY", "items": [], "generationCalls": 0}, latency_ms=40.0, rev_sources={}
    )
    assert norm_200_empty["disposition"] == "EMPTY"
    sc_200_deny = score_g06_case(c_deny, norm_200_empty, defaults)
    assert sc_200_deny["accessDeniedOk"] is False
    assert sc_200_deny["mustNotRetrieveViolations"] >= 1

    # 5. Valid HTTP 403 on ACCESS_DENIED -> PASS!
    norm_403 = normalize_g06_response(
        status_code=403, body={"code": "FORBIDDEN"}, latency_ms=18.0, rev_sources={}
    )
    assert norm_403["disposition"] == "ACCESS_DENIED"
    assert norm_403["serviceError"] is False
    sc_403_deny = score_g06_case(c_deny, norm_403, defaults)
    assert sc_403_deny["accessDeniedOk"] is True
    assert sc_403_deny["mustNotRetrieveViolations"] == 0

    # 6. Service error on answerable case retains sample (hitAtK=0, serviceError=True) and fails hard gates.
    sc_503_ans = score_g06_case(c_ans, norm_503, defaults)
    assert sc_503_ans["hitAtK"] == 0 and sc_503_ans["serviceError"] is True

    agg = aggregate_g06(
        [sc_503_empty, sc_to_empty, sc_504_deny, sc_503_deny, sc_200_deny, sc_403_deny, sc_503_ans],
        thresholds,
        evidence_class="DETERMINISTIC_FIXTURE",
    )
    # Zero dropped samples: 2 empty cases both failed, 4 deny cases (1 passed, 3 failed), 1 answerable case failed.
    assert agg["G06-M8"]["total"] == 2 and agg["G06-M8"]["successes"] == 0
    assert agg["G06-EX-access-denied"]["total"] == 4 and agg["G06-EX-access-denied"]["successes"] == 1
    assert agg["G06-EX-access-denied"]["status"] == "FAIL"
    assert agg["G06-EX-service-errors"]["value"] == 5 and agg["G06-EX-service-errors"]["status"] == "FAIL"
    assert agg["G06-M7"]["status"] == "FAIL"
    assert agg["G06-M1"]["total"] == 1 and agg["G06-M1"]["successes"] == 0
