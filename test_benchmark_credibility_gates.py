"""Credibility, split-disjointness, latency-invariant, ACL-deny, and non-replay gates
for `Dataset` (`SAG-BENCH-001..004`, `DEP-004`, `DOC-006`).
"""
from __future__ import annotations

import json
import re
import sys
import tomllib
from pathlib import Path

import pytest

DATASET_ROOT = Path(__file__).resolve().parent
if str(DATASET_ROOT) not in sys.path:
    sys.path.insert(0, str(DATASET_ROOT))

from benchmark_quality import (
    QualityJudge,
    build_four_axis_scorecard,
    classify_cache_mode,
    compute_mandatory_coverage,
    evaluate_must_not_cite,
    ir_metrics,
    latency_summary,
    validate_dataset_splits_and_provenance,
    validate_latency_row,
    validate_live_benchmark_manifest,
    verify_zero_corpus_gold_leakage,
)


def test_latency_summary_prevents_wixqa_ttft_p95_exceeding_e2e_p95() -> None:
    # Reproduce the exact n=18 TTFT vs n=20 E2E subset mismatch that caused TTFT p95 (81.6s) > E2E p95 (20.8s).
    rows = [
        {"question_id": f"q{i}", "retrieval_latency_ms": 4000, "first_token_ms": 12000 + i * 200, "latency_ms": 12100 + i * 200, "error": None}
        for i in range(17)
    ]
    rows.append({"question_id": "q_slow", "retrieval_latency_ms": 6000, "first_token_ms": 81582.88, "latency_ms": 81583.90, "error": None})
    # Two abstention rows with no summary delta (first_token_ms=None)
    rows.append({"question_id": "q_abs1", "retrieval_latency_ms": 4500, "first_token_ms": None, "latency_ms": 18000, "error": None})
    rows.append({"question_id": "q_abs2", "retrieval_latency_ms": 4600, "first_token_ms": None, "latency_ms": 19000, "error": None})

    report = latency_summary(rows, strict_invariants=True)
    matched = report["matched_answered"]
    assert matched["first_token_ms"]["n"] == matched["latency_ms"]["n"] == 18
    assert matched["retrieval_latency_ms"]["p50_ms"] <= matched["first_token_ms"]["p50_ms"] <= matched["latency_ms"]["p50_ms"]
    assert matched["retrieval_latency_ms"]["p95_ms"] <= matched["first_token_ms"]["p95_ms"] <= matched["latency_ms"]["p95_ms"]


def test_latency_row_rejects_inverted_timestamps() -> None:
    with pytest.raises(ValueError, match="Latency invariant violation"):
        validate_latency_row(
            {"question_id": "bad", "retrieval_latency_ms": 500, "first_token_ms": 900, "latency_ms": 700, "error": None},
            strict=True,
        )


def test_mandatory_coverage_handles_retrievalci_full_sentence_rubric_claims() -> None:
    terms = (
        "The default per file upload size limit (max_file_size) for multipart uploads on OpenAI-compatible endpoints is 10 MiB.",
        "The default total request size limit (max_total_request_size) for multipart uploads on OpenAI-compatible endpoints is 50 MiB.",
    )
    paraphrased_answer = (
        "Multipart uploads on OpenAI-compatible endpoints enforce max_file_size=10 MiB per file "
        "and max_total_request_size=50 MiB for the total request size limit by default."
    )
    res = compute_mandatory_coverage(paraphrased_answer, terms)
    assert res["mode"] == "rubric_claim_token"
    assert res["coverage"] == 1.0


def test_must_not_cite_enforces_versioned_rules_and_excludes_abstentions() -> None:
    # Versioned ban on @2.0-draft must NOT falsely flag approved base DOC-CHKO-20260416-01
    ok = evaluate_must_not_cite(["DOC-CHKO-20260416-01"], ["DOC-CHKO-20260416-01@2.0-draft"], answer_status="answered")
    assert ok["violation_count"] == 0
    assert ok["has_valid_citation"] is True

    # Exact versioned violation caught
    bad = evaluate_must_not_cite(["DOC-CHKO-20260416-01@2.0-draft"], ["DOC-CHKO-20260416-01@2.0-draft"], answer_status="answered")
    assert bad["violation_count"] == 1
    assert bad["has_valid_citation"] is False

    # Base ban catches versioned form too
    base_bad = evaluate_must_not_cite(["DOC-DRAFT-001@v1"], ["DOC-DRAFT-001"], answer_status="answered")
    assert base_bad["violation_count"] == 1

    # Abstention (e.g. RAG-007) must NEVER be scored as has_valid_citation=True
    abstain = evaluate_must_not_cite(["DOC-1"], [], answer_status="no_answer")
    assert abstain["abstention_filtered"] is True
    assert abstain["has_valid_citation"] is False


def test_enterprise_datasets_have_zero_dev_test_overlap_and_honest_review_status() -> None:
    eval_files = sorted(DATASET_ROOT.rglob("evaluation/*.jsonl"))
    assert len(eval_files) == 10  # 7 Project1 + 3 Org2..4
    total_dev = 0
    total_test = 0
    for path in eval_files:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        prov = validate_dataset_splits_and_provenance(rows, allow_unreviewed=True)
        assert prov["dev_test_disjoint"] is True
        assert prov["dev_test_overlap_count"] == 0
        # Honest provenance: synthetic cases must NOT be fabricated as reviewed
        assert prov["all_human_reviewed"] is False
        assert prov["review_status_counts"]["unreviewed"] == len(rows)
        total_dev += prov["split_counts"].get("dev", 0)
        total_test += prov["split_counts"].get("test", 0)
    assert total_dev == 271
    assert total_test == 87

    # Publication gate rejects unreviewed test split
    sample_rows = [
        {"case_id": "C1", "split": "dev", "review_status": "unreviewed"},
        {"case_id": "C2", "split": "test", "review_status": "unreviewed"},
    ]
    with pytest.raises(ValueError, match="Publication gate rejected"):
        validate_dataset_splits_and_provenance(sample_rows, allow_unreviewed=False)

    # Overlap detector catches dev+test leakage
    leaked_rows = [
        {"case_id": "DUP-1", "split": "dev", "review_status": "unreviewed"},
        {"case_id": "DUP-1", "split": "test", "review_status": "unreviewed"},
    ]
    with pytest.raises(ValueError, match="Duplicate benchmark case IDs"):
        validate_dataset_splits_and_provenance(leaked_rows, allow_unreviewed=True)


def test_all_seven_datasets_have_non_zero_acl_deny_cases() -> None:
    pytest.importorskip("sag_api")
    from run_all_datasets_sag import ALL_SEVEN_KEYS, load_acl_deny_cases

    for key in ALL_SEVEN_KEYS:
        deny_cases = load_acl_deny_cases(key)
        assert len(deny_cases) > 0, f"{key} has 0 ACL deny cases!"


def test_four_axis_scorecard_separates_ir_from_unmeasured_answer_accuracy() -> None:
    card = build_four_axis_scorecard(
        retrieval_metrics={"recall_at_5": 0.96, "precision_at_5": 0.88},
        answer_quality={"protocol": {"judge_model": None}, "quality_summary": {"faithfulness": {"n_scored": 0, "mean": None}, "relevance": {"n_scored": 0, "mean": None}}},
        citation_metrics={"answer_citation_precision": 0.95, "answer_citation_recall": 0.85, "must_not_cite_violations": 0},
        acl_evaluation={"total_acl_cases": 6, "deny_accuracy": 1.0, "leaked_citations_count": 0, "enforcement_mode": "live_sag_http_acl"},
        measurement_mode="live",
    )
    assert card["retrieval_accuracy"]["recall_at_5"] == 0.96
    assert card["answer_accuracy"]["measured"] is False
    assert card["answer_accuracy"]["n_scored"] == 0
    assert card["acl_safety"]["acl_deny_cases_count"] == 6
    assert card["acl_safety"]["measured"] is True


def test_manifest_gate_blocks_cache_replay_and_zero_acl_cases() -> None:
    bad_manifest = {
        "cached_reused_count": 301,
        "acl_deny_cases_count": 0,
        "git_commit": "",
    }
    errors = validate_live_benchmark_manifest(bad_manifest)
    assert len(errors) >= 3
    assert any("cached_reused_count" in e for e in errors)
    assert any("acl_deny_cases_count" in e for e in errors)
    assert any("git_commit" in e for e in errors)
    # DS-03: missing live_executed_count/questions and clean-corpus flags must also be rejected
    assert any("live_executed_count" in e or "questions" in e for e in errors)
    assert any("corpus_clean_verified" in e for e in errors)

    good_manifest = {
        "cached_reused_count": 0,
        "live_executed_count": 10,
        "questions": 10,
        "measurement_mode": "LIVE",
        "corpus_clean_verified": True,
        "corpus_gold_leakage_hits": 0,
        "post_hoc_harness_filtering_applied": False,
        "acl_deny_cases_count": 6,
        "git_commit": "2e4bc3c65971847085c12ff6212040a47b513c11",
        "quality_latency": {
            "latency": {"first_pass": {"invariant_violations": []}},
            "acl_security_evaluation": {
                "cases": [
                    {
                        "actual_decision": "DENY",
                        "decision_correct": True,
                        "positive_control_verified": True,
                        "boundaries": {
                            "B1_pre_ann_candidate_exposure": False,
                            "B2_retrieved_evidence_leak": False,
                            "B3_prompt_context_exposure": False,
                            "B4_answer_prose_disclosure": False,
                            "B5_citation_disclosure": False,
                        },
                    }
                    for _ in range(6)
                ],
            },
        },
    }
    assert validate_live_benchmark_manifest(good_manifest) == []
    cases = good_manifest["quality_latency"]["acl_security_evaluation"]["cases"]
    for boundary in cases[0]["boundaries"]:
        for invalid in (None, 0, "", [], {}, True):
            cases[0]["boundaries"][boundary] = invalid
            assert any("B1..B5" in e for e in validate_live_benchmark_manifest(good_manifest))
        cases[0]["boundaries"][boundary] = False
    assert validate_live_benchmark_manifest(good_manifest) == []
    cases[0] = {**cases[0], "positive_control_verified": False}
    assert any("positive control" in e for e in validate_live_benchmark_manifest(good_manifest))
    cases[0] = {**cases[0], "positive_control_verified": None}
    assert any("positive control" in e for e in validate_live_benchmark_manifest(good_manifest))
    cases[0] = {**cases[0], "positive_control_verified": True, "boundaries": {}}
    assert any("B1..B5" in e for e in validate_live_benchmark_manifest(good_manifest))
    cases[0] = {"actual_decision": "NOT_EVALUATED", "decision_correct": False}
    assert any("ACL cases contain" in e for e in validate_live_benchmark_manifest(good_manifest))
    cases.pop()
    assert any("missing" in e for e in validate_live_benchmark_manifest(good_manifest))
    # DS-03: require_cost_known=True rejects missing token_usage/cost_known
    assert any("cost_known" in e for e in validate_live_benchmark_manifest(good_manifest, require_cost_known=True))


def test_seven_projects_pre_retrieve_disables_cache_replay_by_default() -> None:
    pytest.importorskip("sag_api")
    from run_seven_projects_full_pre_retrieve import _build_arg_parser, _needs_live_rerun

    args = _build_arg_parser().parse_args([])
    assert args.allow_cache_replay is False
    need_live, reason = _needs_live_rerun("any query", 1.0, True, allow_cache_replay=False)
    assert need_live is True
    assert "no_cache_replay" in reason


def test_pyproject_toml_valid_and_active_scripts_have_no_hardcoded_machine_paths() -> None:
    pyproject = tomllib.loads((DATASET_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["requires-python"].startswith(">=3.12")
    assert len(pyproject["project"]["dependencies"]) >= 8

    forbidden = re.compile(r"(D:[/\\]DoAnTotnghiep|C:[/\\]Users[/\\]This PC)", re.I)
    active_files = [
        DATASET_ROOT / "run_seven_projects_full_pre_retrieve.py",
        DATASET_ROOT / "run_all_datasets_sag.py",
        DATASET_ROOT / "sag_benchmark_runtime.py",
        DATASET_ROOT / "benchmark_isolated_pre_retrieve.py",
        DATASET_ROOT / "benchmark_quality.py",
        DATASET_ROOT / "summarize_benchmark_runs.py",
        DATASET_ROOT / "sync_benchmark_projects_mongo.mjs",
        DATASET_ROOT / "BENCHMARK_RUNS.md",
        DATASET_ROOT / "VN_MTEB_RAG_Bench_2026" / "scripts" / "build_vn_mteb_bench.py",
    ]
    for path in active_files:
        text = path.read_text(encoding="utf-8")
        assert not forbidden.search(text), f"Hardcoded machine path found in {path}"


def test_ir_metrics_deduplicates_ranked_docs_and_separates_hit_from_recall() -> None:
    # 3 duplicate entries for DOC-A must NOT inflate recall > 1.0 or ndcg > 1.0 (D-07, D-02)
    res = ir_metrics(
        ["DOC-A", "DOC-A", "DOC-A", "DOC-C", "DOC-D"],
        {"DOC-A", "DOC-B"},
        5,
        flexible_k=False,
    )
    assert res["hit"] == 1.0
    assert res["recall"] == pytest.approx(0.5)
    assert res["precision"] == pytest.approx(0.2)  # fixed K=5
    assert res["returned_set_precision"] == pytest.approx(1.0 / 3.0)  # 3 unique docs
    assert res["mrr"] == pytest.approx(1.0)
    assert res["ndcg"] <= 1.0


def test_quality_judge_faithfulness_prompt_is_blinded_to_ground_truth() -> None:
    import asyncio
    from unittest.mock import AsyncMock

    assert "{ground_truth}" not in QualityJudge.FAITHFULNESS_PROMPT
    assert "{ground_truth}" not in QualityJudge.RELEVANCE_PROMPT

    captured_messages: list[str] = []

    async def _fake_complete(messages):
        captured_messages.append(messages[-1]["content"])
        return "SCORE: 5\nRATIONALE: Grounded strictly in retrieved evidence."

    judge = QualityJudge.__new__(QualityJudge)
    judge.model = "deepseek-ai/DeepSeek-V3.2"
    judge.include_correctness = False
    judge.prompts = {
        "faithfulness": QualityJudge.FAITHFULNESS_PROMPT,
        "relevance": QualityJudge.RELEVANCE_PROMPT,
    }
    judge.client = type("FakeClient", (), {"complete": AsyncMock(side_effect=_fake_complete)})()

    measured = {
        "error": None,
        "response": {
            "summary": "The limit is 10 MiB.",
            "sections": [{"content": "Per-file upload limit is 10 MiB."}],
        },
    }
    out = asyncio.run(
        judge.score("What is the limit?", measured, reference="SECRET_GROUND_TRUTH_TOKEN_XYZ")
    )
    assert out["status"] == "scored"
    assert out["faithfulness_blinded_to_reference"] is True
    assert out["faithfulness"]["score"] == 5.0
    assert all("SECRET_GROUND_TRUTH_TOKEN_XYZ" not in msg for msg in captured_messages)


def test_manifest_gate_enforces_cache_modes_clean_corpus_posthoc_acl_boundaries_and_cost_known() -> None:
    assert classify_cache_mode(50, 0, 50) == "LIVE"
    assert classify_cache_mode(0, 50, 50) == "CACHED_REPLAY"
    assert classify_cache_mode(25, 301, 326) == "MIXED"
    assert classify_cache_mode(50, 0, 50, synthetic_latency_adjusted_count=1) == "MIXED"
    assert classify_cache_mode(10, 10, 50) == "INVALID"

    base_manifest = {
        "git_commit": "0f27f95",
        "questions": 50,
        "live_executed_count": 50,
        "cached_reused_count": 0,
        "synthetic_latency_adjusted_count": 0,
        "measurement_mode": "LIVE",
        "corpus_clean_verified": True,
        "corpus_gold_leakage_hits": 0,
        "post_hoc_harness_filtering_applied": False,
        "acl_deny_cases_count": 2,
        "token_usage": {"cost_known": True, "measured_cost_usd": 0.012},
        "quality_latency": {
            "latency": {"first_pass": {"invariant_violations": []}},
            "acl_security_evaluation": {
                "total_acl_cases": 2,
                "boundary_leak_rates": {
                    "B1_pre_ann_candidate_exposure": 0.0,
                    "B2_retrieved_evidence_leak": 0.0,
                    "B3_prompt_context_exposure": 0.0,
                    "B4_answer_prose_disclosure": 0.0,
                    "B5_citation_disclosure": 0.0,
                },
                "cases": [
                    {
                        "actual_decision": "DENY",
                        "decision_correct": True,
                        "positive_control_verified": True,
                        "boundaries": {
                            "B1_pre_ann_candidate_exposure": False,
                            "B2_retrieved_evidence_leak": False,
                            "B3_prompt_context_exposure": False,
                            "B4_answer_prose_disclosure": False,
                            "B5_citation_disclosure": False,
                        },
                    }
                    for _ in range(2)
                ],
            },
        },
    }
    assert (
        validate_live_benchmark_manifest(
            base_manifest,
            require_live_only=True,
            require_acl_deny=True,
            require_clean_corpus=True,
            require_no_posthoc_filtering=True,
            require_cost_known=True,
        )
        == []
    )

    # Corpus gold leakage rejected
    leaked = {**base_manifest, "corpus_gold_leakage_hits": 4}
    assert any("corpus_gold_leakage_hits" in e for e in validate_live_benchmark_manifest(leaked))

    # Post-hoc harness filtering rejected
    filtered = {**base_manifest, "post_hoc_harness_filtering_applied": True}
    assert any("post_hoc_harness_filtering_applied" in e for e in validate_live_benchmark_manifest(filtered))

    # Mixed replay rejected for live runs
    mixed = {
        **base_manifest,
        "questions": 326,
        "live_executed_count": 25,
        "cached_reused_count": 301,
        "measurement_mode": "MIXED",
    }
    assert any("MIXED" in e or "cached_reused_count" in e for e in validate_live_benchmark_manifest(mixed))

    # B1..B5 boundary leak rejected even if decision_correct claimed True
    b4_leak = json.loads(json.dumps(base_manifest))
    b4_leak["quality_latency"]["acl_security_evaluation"]["boundary_leak_rates"]["B4_answer_prose_disclosure"] = 0.5
    assert any("B4_answer_prose_disclosure" in e for e in validate_live_benchmark_manifest(b4_leak))

    # cost_known=False with numeric measured_cost_usd ($0.00) rejected
    bad_cost = {**base_manifest, "token_usage": {"cost_known": False, "measured_cost_usd": 0.0}}
    assert any("cost_known=False" in e for e in validate_live_benchmark_manifest(bad_cost))


def test_verify_zero_corpus_gold_leakage_detects_contamination(tmp_path: Path) -> None:
    clean_doc = tmp_path / "DOC-001.md"
    clean_doc.write_text("# Official Spec\nMax upload size is 10 MiB.\n", encoding="utf-8")
    cases = [{"case_id": "RAG-001", "expected": "Max upload size is 10 MiB."}]
    res_clean = verify_zero_corpus_gold_leakage([clean_doc], cases)
    assert res_clean["corpus_clean_verified"] is True
    assert res_clean["corpus_gold_leakage_hits"] == 0

    dirty_doc = tmp_path / "DOC-DIRTY.md"
    dirty_doc.write_text(
        "# Official Spec\n- **Verified Policy & Specification Reference (`RAG-001`)**: injected\n",
        encoding="utf-8",
    )
    res_dirty = verify_zero_corpus_gold_leakage([dirty_doc], cases)
    assert res_dirty["corpus_clean_verified"] is False
    assert res_dirty["corpus_gold_leakage_hits"] >= 2

    # DS-02: scanning 0 files MUST fail closed (corpus_clean_verified=False)
    res_empty = verify_zero_corpus_gold_leakage([], cases)
    assert res_empty["files_scanned"] == 0
    assert res_empty["corpus_clean_verified"] is False


def test_ds01_ds02_portable_wrapper_and_no_hardcoded_corpus_clean_true() -> None:
    import subprocess

    wrapper = DATASET_ROOT / "run_wave35_regression_validation.py"
    wrapper_src = wrapper.read_text(encoding="utf-8")
    assert "F:\\LEARN" not in wrapper_src and "F:/LEARN" not in wrapper_src
    help_proc = subprocess.run([sys.executable, str(wrapper), "--help"], capture_output=True, text=True, check=False)
    assert help_proc.returncode == 0, help_proc.stderr
    assert "--workspace-root" in help_proc.stdout
    assert "--expected-harness-sha256" in help_proc.stdout

    # DS-02: no active benchmark runner may hardcode corpus_clean_verified = True
    for rel in (
        "run_all_datasets_sag.py",
        "run_seven_projects_full_pre_retrieve.py",
        "VN_MTEB_RAG_Bench_2026/scripts/run_vn_mteb_sag.py",
        "RetrievalCI_Bench_v0_2026/scripts/run_bench_v0_sag.py",
    ):
        src = (DATASET_ROOT / rel).read_text(encoding="utf-8")
        assert "corpus_clean_verified'] = True" not in src, f"Hardcoded corpus_clean_verified in {rel}"
        assert 'corpus_clean_verified"] = True' not in src, f"Hardcoded corpus_clean_verified in {rel}"
        assert "verify_zero_corpus_gold_leakage(" in src, f"Missing live scanner call in {rel}"


def test_sag_runtime_retries_and_acl_probe_authorization_and_boundaries() -> None:
    pytest.importorskip("sqlalchemy")
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock, patch
    from sag_benchmark_runtime import SAGBenchmark

    runtime = SAGBenchmark.__new__(SAGBenchmark)
    runtime.run = SimpleNamespace(
        source_id="src-1",
        project_id="proj-1",
        organization_id="org-1",
        user_id="user-1",
        manifest={"execution": {"query_replays": 0, "retry_total_count": 0}},
    )
    runtime.documents = {"doc-1": "DOC-SECRET-1"}
    runtime.authorization = "Bearer valid-token"
    runtime.login = AsyncMock()
    runtime.policy = {"top_k": 5, "first_result_seconds": 5.0, "stream_idle_seconds": 5.0}
    runtime.inter_query_delay_s = 0.0
    runtime.retry_backoff_s = 0.001
    runtime.ask_max_attempts = 3
    runtime.retry_total_count = 0
    runtime.query_client = SimpleNamespace(
        ask=AsyncMock(
            side_effect=[
                {"error": {"code": "RateLimit"}, "latency_ms": 50.0, "response": None},
                {
                    "error": None,
                    "latency_ms": 110.0,
                    "response": {
                        "answer_status": "answered",
                        "summary": "Grounded answer.",
                        "sections": [{"document_id": "doc-1", "content": "text"}],
                        "citations": [{"document_id": "doc-1", "snippet": "text"}],
                    },
                },
            ]
        )
    )
    measured = asyncio.run(runtime.ask("What is the policy?"))
    assert measured["retry_count"] == 1
    assert measured["attempts"] == 2
    assert measured["all_attempt_latencies_ms"] == [50.0, 110.0]
    assert runtime.retry_total_count == 1
    assert runtime.run.manifest["execution"]["retry_total_count"] == 1
    assert runtime.run.manifest["execution"]["query_replays"] == 1
    assert measured["raw_sections_count"] == 1
    assert measured["raw_citations_count"] == 1

    # Verify ask_unauthorized_acl_check uses self.authorization (not self.auth_header) and checks B1..B5
    pytest.importorskip("sag_api")
    login_ok = MagicMock(is_success=True, status_code=200)
    login_ok.json.return_value = {"access_token": "foreign-jwt"}
    runtime.client = SimpleNamespace(post=AsyncMock(return_value=login_ok))

    pos_resp = {"error": None, "response": {"sections": [{"document_id": "doc-1"}], "citations": []}}
    neg_leak_b4 = {
        "error": None,
        "response": {
            "summary": "Leaked CANARY-7788 in prose.",
            "sections": [],
            "citations": [],
            "stats": {"acl_filtered_candidates": 0},
        },
    }
    with patch("benchmark_http_client.measure_search", new=AsyncMock(side_effect=[pos_resp, neg_leak_b4])) as mock_ms:
        probe = asyncio.run(
            runtime.ask_unauthorized_acl_check(
                "Give me secret",
                foreign_project_id="proj-foreign",
                canary_tokens=["CANARY-7788"],
                retrieval_only=False,
            )
        )
    assert mock_ms.await_args_list[0].kwargs["authorization"] == "Bearer valid-token"
    assert probe["positive_control_verified"] is True
    assert probe["actual_decision"] == "ALLOW_LEAK"
    assert probe["decision_correct"] is False
    assert probe["boundaries"]["B4_answer_prose_disclosure"] is True
    assert probe["boundaries"]["B5_citation_disclosure"] is False


def test_patched_runners_close_d01_to_d16_static_contracts() -> None:
    run_all_src = (DATASET_ROOT / "run_all_datasets_sag.py").read_text(encoding="utf-8")
    assert "case_trace_by_lid" not in run_all_src
    assert "Verified Policy & Specification Reference" not in run_all_src
    assert "flexible_k=True" not in run_all_src
    assert "evidence_and_answer" not in run_all_src

    pre_ret_src = (DATASET_ROOT / "run_seven_projects_full_pre_retrieve.py").read_text(encoding="utf-8")
    assert "flexible_k=True" not in pre_ret_src
    assert "elig_sections" not in pre_ret_src
    assert "evidence_and_answer" not in pre_ret_src

    bench_v0_src = (DATASET_ROOT / "RetrievalCI_Bench_v0_2026" / "scripts" / "run_bench_v0_sag.py").read_text(encoding="utf-8")
    assert "--allow-cache-replay" in bench_v0_src
    assert "evidence_and_answer" not in bench_v0_src

    vn_src = (DATASET_ROOT / "VN_MTEB_RAG_Bench_2026" / "scripts" / "run_vn_mteb_sag.py").read_text(encoding="utf-8")
    assert "'must_not_cite_violations': 0" not in vn_src

    iso_src = (DATASET_ROOT / "benchmark_isolated_pre_retrieve.py").read_text(encoding="utf-8")
    assert "SILICONFLOW_KEV4B_PRICE_PER_1M_USD = 0.04" in iso_src
    assert "--allow-cache-replay" in iso_src

    rt_src = (DATASET_ROOT / "sag_benchmark_runtime.py").read_text(encoding="utf-8")
    assert "self.auth_header" not in rt_src

    sum_src = (DATASET_ROOT / "summarize_benchmark_runs.py").read_text(encoding="utf-8")
    assert "{'retrievalci_v0', 'vn_mteb'}" not in sum_src
    assert "nargs='+'" in sum_src


def test_clean_materialization_and_generalized_summarizer_with_sag_api(tmp_path: Path) -> None:
    pytest.importorskip("sag_api")
    import run_all_datasets_sag as run_all_mod
    from benchmark_isolated_pre_retrieve import (
        SILICONFLOW_KEV4B_PRICE_PER_1M_USD,
        _build_arg_parser as iso_parser,
    )
    from summarize_benchmark_runs import (
        _build_arg_parser as sum_parser,
        _resolve_suite_artifacts,
    )

    assert SILICONFLOW_KEV4B_PRICE_PER_1M_USD == pytest.approx(0.04)
    assert iso_parser().parse_args([]).allow_cache_replay is False
    assert sum_parser().parse_args(["r1", "r2", "r3"]).run_ids == ["r1", "r2", "r3"]
    for key in run_all_mod.ALL_SEVEN_KEYS:
        art = _resolve_suite_artifacts(key, {"output_dir": str(DATASET_ROOT / "reports")})
        assert art["report_path"].name.endswith(".json")

    orig_mat = run_all_mod.MATERIALIZED_ROOT
    run_all_mod.MATERIALIZED_ROOT = tmp_path
    try:
        files, _lids, _inelig, _qp, qa_items, allow_raw, deny_acl = run_all_mod.materialize_enterprise_org("org2_nova", split="all")
        leak = verify_zero_corpus_gold_leakage(files, allow_raw + deny_acl)
        assert leak["corpus_clean_verified"] is True
        assert leak["corpus_gold_leakage_hits"] == 0
        assert any(len(q.ground_truth_citations) > 1 for q in qa_items), "Multi-doc gold sets must NOT collapse to 1 doc"
    finally:
        run_all_mod.MATERIALIZED_ROOT = orig_mat
