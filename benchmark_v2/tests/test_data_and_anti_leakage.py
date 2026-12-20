"""Unit tests for Layer 1: Clean Data Loaders and Fail-Closed Anti-Leakage Gate."""

from __future__ import annotations

import pytest

from benchmark_v2.data.anti_leakage import run_anti_leakage_gate, scan_documents_for_leakage
from benchmark_v2.data.loader import SUPPORTED_DATASETS, load_clean_dataset
from benchmark_v2.schemas import CorpusDocument, EvalQuestion


@pytest.mark.parametrize("dataset_key", SUPPORTED_DATASETS)
def test_all_seven_datasets_load_clean_and_pass_anti_leakage_gate(dataset_key: str) -> None:
    ds = load_clean_dataset(dataset_key, split="all")
    assert len(ds.documents) > 0
    assert len(ds.questions) > 0
    assert ds.corpus_sha256
    assert ds.questions_sha256

    raw_lengths = ds.provenance.get("raw_source_lengths")
    report = run_anti_leakage_gate(ds, raw_source_lengths=raw_lengths, strict=True)
    assert report.passed is True
    assert report.violations == []
    assert report.documents_scanned == len(ds.documents)
    assert report.questions_scanned == len(ds.questions)

    # RetrievalCI, VN-MTEB, and enterprise datasets must preserve multi-doc gold sets.
    if dataset_key in {"retrievalci_v0", "vn_mteb", "org2_nova", "org3_cloudops", "org4_mediflow"}:
        assert report.stats["multi_gold_questions"] > 0, f"{dataset_key} collapsed multi-gold citations"


def test_retrievalci_v0_expected_shape() -> None:
    ds = load_clean_dataset("retrievalci_v0")
    assert len(ds.documents) == 81
    assert len(ds.questions) == 50
    tiers = {}
    for q in ds.questions:
        tiers[q.tier] = tiers.get(q.tier, 0) + 1
    assert tiers["single_hop"] == 25
    assert tiers["multi_hop"] == 15
    assert tiers["contradiction"] == 5
    assert tiers["unanswerable"] == 5
    assert sum(1 for q in ds.questions if q.should_abstain) == 5


def test_anti_leakage_gate_fails_closed_on_all_contamination_modes() -> None:
    q = EvalQuestion(
        question_id="RAG-001",
        dataset_key="synthetic",
        question="What is the exact maximum upload file size limit configured for API multipart endpoints?",
        gold_doc_ids=("DOC-1",),
        ground_truth_answer="The maximum upload file size limit is 10 MiB per file.",
    )

    # 1. Empty corpus fails closed
    empty_rep = scan_documents_for_leakage([], [q])
    assert empty_rep.passed is False
    assert any(v["type"] == "empty_corpus" for v in empty_rep.violations)

    # 2. Classic injected marker + QA trace + case_id caught
    dirty_doc = CorpusDocument(
        doc_id="DOC-1",
        title="Dirty",
        content=(
            "# Policy\n"
            "- **Verified Policy & Specification Reference (`RAG-001`)**: "
            "Q: *What is the exact maximum upload file size limit configured for API multipart endpoints?* "
            "-> Authoritative Answer (`DOC-1`): 10 MiB\n"
        ),
        source_path="dirty.md",
    )
    dirty_rep = scan_documents_for_leakage([dirty_doc], [q])
    assert dirty_rep.passed is False
    vtypes = {v["type"] for v in dirty_rep.violations}
    assert "forbidden_injection_marker" in vtypes
    assert "qa_trace_line_detected" in vtypes
    assert "eval_case_id_in_corpus" in vtypes
    assert "verbatim_question_in_corpus_header" in vtypes

    # 3. Distractor truncation caught
    trunc_doc = CorpusDocument(
        doc_id="DOC-1",
        title="Truncated",
        content="Shortened body only.",
        source_path="trunc.md",
    )
    trunc_rep = scan_documents_for_leakage([trunc_doc], [q], raw_source_lengths={"DOC-1": 2000})
    assert trunc_rep.passed is False
    assert any(v["type"] == "distractor_truncation_detected" for v in trunc_rep.violations)

    # 4. Missing gold doc ID caught
    missing_gold_q = EvalQuestion(
        question_id="Q-MISSING",
        dataset_key="synthetic",
        question="Short?",
        gold_doc_ids=("DOC-DOES-NOT-EXIST",),
    )
    clean_doc = CorpusDocument(doc_id="DOC-1", title="Clean", content="Normal text.", source_path="c.md")
    miss_rep = scan_documents_for_leakage([clean_doc], [missing_gold_q])
    assert miss_rep.passed is False
    assert any(v["type"] == "missing_gold_doc_ids" for v in miss_rep.violations)
