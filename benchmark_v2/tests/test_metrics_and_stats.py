"""Unit tests for Layer 4: Strict IR metrics, RAG scoring, Bootstrap stats, and Cross-Family Judge."""

from __future__ import annotations

import asyncio
import math

import pytest

from benchmark_v2.metrics.ir import aggregate_ir_metrics, ir_metrics_at_k, multi_k_ir_metrics
from benchmark_v2.metrics.judge import IndependentLLMJudge, detect_model_family
from benchmark_v2.metrics.rag import (
    aggregate_latency_distributions,
    aggregate_rag_metrics,
    parse_inline_doc_citations,
    score_rag_measurement,
)
from benchmark_v2.metrics.stats import bootstrap_ci, paired_bootstrap_test
from benchmark_v2.schemas import EvalQuestion, QueryMeasurement


def test_ir_metrics_strict_fixed_k_never_inflates_precision_or_duplicates() -> None:
    # 1 gold doc returned at rank 1 ONLY -> Precision@5 MUST be 1/5 = 0.20 (NOT 1.0!)
    m5 = ir_metrics_at_k(["DOC-1"], {"DOC-1"}, 5)
    assert m5["recall"] == pytest.approx(1.0)
    assert m5["precision"] == pytest.approx(0.2)
    assert m5["mrr"] == pytest.approx(1.0)
    assert m5["map"] == pytest.approx(1.0)
    assert m5["ndcg"] == pytest.approx(1.0)
    assert m5["hit"] == pytest.approx(1.0)
    assert m5["returned_docs"] == pytest.approx(1.0)

    # Duplicate chunks from the same doc MUST deduplicate BEFORE @K
    dup = ir_metrics_at_k(["DOC-1", "DOC-1", "DOC-1", "DOC-X", "DOC-2"], {"DOC-1", "DOC-2"}, 5)
    assert dup["recall"] == pytest.approx(1.0)
    assert dup["precision"] == pytest.approx(2.0 / 5.0)
    # Ranks after dedup: 1=DOC-1 (rel), 2=DOC-X (non), 3=DOC-2 (rel)
    expected_dcg = 1.0 / math.log2(2) + 1.0 / math.log2(4)
    expected_idcg = 1.0 / math.log2(2) + 1.0 / math.log2(3)
    assert dup["ndcg"] == pytest.approx(expected_dcg / expected_idcg)
    assert dup["map"] == pytest.approx((1.0 / 1.0 + 2.0 / 3.0) / 2.0)

    mk = multi_k_ir_metrics(["DOC-X", "DOC-1", "DOC-2"], {"DOC-1", "DOC-2"}, (1, 3, 5))
    assert mk["@1"]["recall"] == 0.0
    assert mk["@3"]["recall"] == 1.0
    assert mk["@5"]["precision"] == pytest.approx(2.0 / 5.0)
    agg = aggregate_ir_metrics([mk], (1, 3, 5))
    assert agg["@3"]["recall"] == pytest.approx(1.0)


def test_rag_scoring_enforces_raw_citations_answer_only_mandatory_and_abstention_f1() -> None:
    q_ans = EvalQuestion(
        question_id="Q1",
        dataset_key="demo",
        question="What is the upload size limit?",
        gold_doc_ids=("DOC-A", "DOC-B"),
        must_include_terms=("10 MiB", "50 MiB"),
        must_not_cite=("DOC-DRAFT@v2",),
    )
    # Answer mentions only 10 MiB (50 MiB is only in retrieved chunk, NOT answer -> must NOT get credit!)
    # Answer citations empty -> citation precision/recall MUST be 0.0 (never fallback to ranked_doc_ids[0]!)
    m_ans = QueryMeasurement(
        question_id="Q1",
        system_name="sys",
        ranked_doc_ids=["DOC-A", "DOC-B"],
        retrieved_chunks=[{"doc_id": "DOC-A", "text": "max_file_size is 10 MiB and max_total is 50 MiB."}],
        answer="The per-file limit is 10 MiB.",
        answer_citations=[],
        refused=False,
        retrieval_latency_ms=10.0,
        first_token_ms=25.0,
        latency_ms=40.0,
    )
    s_ans = score_rag_measurement(q_ans, m_ans)
    assert s_ans["answer_citation_precision"] == 0.0
    assert s_ans["answer_citation_recall"] == 0.0
    assert s_ans["mandatory_points_coverage"] == pytest.approx(0.5)
    assert s_ans["abstention_outcome"] == "tn_answered"

    q_unans = EvalQuestion(
        question_id="Q2",
        dataset_key="demo",
        question="What is the secret blockchain address?",
        gold_doc_ids=(),
        unanswerable=True,
        expected_abstain=True,
    )
    m_unans = QueryMeasurement(
        question_id="Q2",
        system_name="sys",
        ranked_doc_ids=["DOC-A"],
        retrieved_chunks=[],
        answer="REFUSE: Not present in corpus.",
        answer_citations=[],
        refused=True,
        retrieval_latency_ms=12.0,
        first_token_ms=20.0,
        latency_ms=30.0,
    )
    s_unans = score_rag_measurement(q_unans, m_unans)
    assert s_unans["abstention_outcome"] == "tp_refusal"
    assert s_unans["mandatory_points_coverage"] is None

    agg = aggregate_rag_metrics([s_ans, s_unans])
    assert agg["abstention_recall"] == pytest.approx(1.0)
    assert agg["abstention_precision"] == pytest.approx(1.0)
    assert agg["abstention_f1"] == pytest.approx(1.0)
    assert agg["false_refusal_rate"] == pytest.approx(0.0)

    lat = aggregate_latency_distributions([m_ans, m_unans], strict_invariants=True)
    assert lat["invariant_violations"] == []
    assert lat["matched_answered"]["retrieval_ms"]["p50_ms"] <= lat["matched_answered"]["ttft_ms"]["p50_ms"]
    assert lat["matched_answered"]["ttft_ms"]["p50_ms"] <= lat["matched_answered"]["e2e_ms"]["p50_ms"]

    assert parse_inline_doc_citations("See [doc:a/b.md#chunk-2] and [doc:c.md].") == ["a/b.md", "c.md"]


def test_bootstrap_ci_and_paired_significance() -> None:
    ci = bootstrap_ci([0.8, 0.9, 1.0, 0.85, 0.95], n_resamples=500, seed=42)
    assert ci.ci_low <= ci.mean <= ci.ci_high

    a = {f"q{i}": 1.0 for i in range(25)}
    b = {f"q{i}": 0.4 for i in range(25)}
    sig = paired_bootstrap_test("ndcg@5", "SAG", "BM25", a, b, n_resamples=500, seed=42)
    assert sig is not None
    assert sig.delta == pytest.approx(0.6)
    assert sig.significant is True
    assert sig.p_value < 0.01

    same = paired_bootstrap_test("ndcg@5", "A", "B", a, a, n_resamples=200, seed=42)
    assert same is not None
    assert same.significant is False
    assert same.p_value == pytest.approx(1.0)


def test_independent_judge_blinded_faithfulness_and_position_bias_rejection() -> None:
    assert detect_model_family("Qwen/Qwen2.5-7B-Instruct") == "qwen"
    assert detect_model_family("mistralai/Mistral-Nemo-Instruct-2407") == "mistral"

    prompts_seen: list[str] = []

    async def _mock_pointwise(messages: list[dict[str, str]]) -> str:
        prompts_seen.append(messages[-1]["content"])
        return "SCORE: 4.5\nRATIONALE: Grounded in evidence."

    judge = IndependentLLMJudge(
        model="mistralai/Mistral-Nemo-Instruct-2407",
        generator_model="Qwen/Qwen2.5-7B-Instruct",
        complete_fn=_mock_pointwise,
    )
    assert judge.cross_family_independent is True

    q = EvalQuestion(
        question_id="Q1",
        dataset_key="demo",
        question="What is the limit?",
        gold_doc_ids=("DOC-1",),
        ground_truth_answer="SECRET_REF_TOKEN_999",
    )
    m = QueryMeasurement(
        question_id="Q1",
        system_name="sag",
        ranked_doc_ids=["DOC-1"],
        retrieved_chunks=[{"doc_id": "DOC-1", "text": "Limit is 10 MiB."}],
        answer="Limit is 10 MiB.",
        answer_citations=["DOC-1"],
        refused=False,
    )
    verdict = asyncio.run(judge.score_pointwise(q, m))
    assert verdict.status == "scored"
    assert verdict.faithfulness == pytest.approx(4.5)
    assert verdict.relevance == pytest.approx(4.5)
    assert verdict.correctness == pytest.approx(4.5)
    # Faithfulness prompt (first call) MUST NOT contain SECRET_REF_TOKEN_999
    assert "SECRET_REF_TOKEN_999" not in prompts_seen[0]
    assert "SECRET_REF_TOKEN_999" in prompts_seen[2]

    # Pairwise position bias rejection: always picking "Option 1" means A wins forward and B wins reverse -> rejected!
    async def _always_pick_option1(_messages: list[dict[str, str]]) -> str:
        return '{"winner": "Option 1", "reason": "First option bias."}'

    biased_judge = IndependentLLMJudge(
        model="mistralai/Mistral-Nemo-Instruct-2407",
        complete_fn=_always_pick_option1,
    )
    m2 = QueryMeasurement(
        question_id="Q1",
        system_name="hybrid_rerank",
        ranked_doc_ids=["DOC-1"],
        retrieved_chunks=[{"doc_id": "DOC-1", "text": "Limit is 10 MiB."}],
        answer="The limit is 10 MiB.",
        answer_citations=["DOC-1"],
        refused=False,
    )
    pw = asyncio.run(biased_judge.score_pairwise(q, m, m2))
    assert pw.winner == "inconsistent_position_bias"
