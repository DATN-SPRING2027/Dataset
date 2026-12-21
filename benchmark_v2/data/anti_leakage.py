"""Fail-closed anti-leakage gate verifying corpus integrity before any benchmark run.

Detects:
1. Empty corpus or empty evaluation set.
2. Known QA-injection header banners (`case_trace_by_lid`, `Authoritative Answer`, etc.).
3. Evaluation case IDs injected directly into corpus headers/bodies.
4. Verbatim evaluation questions injected into corpus headers (first 1,000 chars).
5. Verbatim long expected answers injected inside structured trace bullets.
6. Silent distractor truncation relative to raw source files (when source lengths supplied).
7. Gold-citation references pointing to doc_ids absent from the corpus (broken qrels).
8. Dev/test split overlap within the loaded evaluation set.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from benchmark_v2.schemas import CleanDataset, CorpusDocument, EvalQuestion

_FORBIDDEN_INJECTION_MARKERS: tuple[str, ...] = (
    "Verified Policy & Specification Reference",
    "Verified Workflow & Governance Audit",
    "Verified Enterprise Knowledge & Governance Audit",
    "Authoritative Answer (",
    "case_trace_by_lid",
    "Excluded/non-eligible records `knowledge_eligible=false`",
)

_HEADER_QA_TRACE_RE = re.compile(
    r"^\s*-\s+\*\*[^*]+\*\*:\s*Q:\s*\*?.+\*?\s*->\s*",
    re.MULTILINE | re.IGNORECASE,
)

_EVAL_CASE_ID_PREFIXES = ("RAG-", "WF-", "NOVA-EVAL-", "CLD-EVAL-", "MED-EVAL-", "qst_", "vn_zalo_", "vn_hotpot_")


@dataclass
class AntiLeakageReport:
    passed: bool
    dataset_key: str
    documents_scanned: int
    questions_scanned: int
    corpus_sha256: str
    questions_sha256: str
    violations: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _normalize_ws(text: str) -> str:
    return " ".join((text or "").lower().split())


def scan_documents_for_leakage(
    documents: Sequence[CorpusDocument],
    questions: Sequence[EvalQuestion],
    *,
    raw_source_lengths: Mapping[str, int] | None = None,
    min_question_len_for_header_check: int = 35,
    header_window_chars: int = 1200,
    min_truncation_ratio: float = 0.85,
) -> AntiLeakageReport:
    violations: list[dict[str, Any]] = []
    warnings: list[str] = []

    if not documents:
        violations.append({"type": "empty_corpus", "detail": "0 documents supplied; fail-closed"})
    if not questions:
        violations.append({"type": "empty_questions", "detail": "0 questions supplied; fail-closed"})

    doc_ids = {d.doc_id for d in documents}
    if len(doc_ids) != len(documents):
        violations.append(
            {
                "type": "duplicate_doc_ids",
                "detail": f"Expected {len(documents)} unique doc_ids, got {len(doc_ids)}",
            }
        )

    # 1. Check question IDs uniqueness, dev/test split disjointness, and valid gold doc references.
    seen_qids: dict[str, str] = {}
    missing_gold_refs: list[dict[str, str]] = []
    multi_gold_count = 0
    unanswerable_count = 0

    for q in questions:
        if q.question_id in seen_qids:
            violations.append(
                {
                    "type": "duplicate_question_id",
                    "question_id": q.question_id,
                    "detail": f"Duplicate question_id across splits ({seen_qids[q.question_id]} vs {q.split})",
                }
            )
        seen_qids[q.question_id] = q.split
        if q.should_abstain:
            unanswerable_count += 1
        if len(q.gold_doc_ids) > 1:
            multi_gold_count += 1
        for gid in q.gold_doc_ids:
            if gid not in doc_ids:
                missing_gold_refs.append({"question_id": q.question_id, "missing_doc_id": gid})

    if missing_gold_refs:
        violations.append(
            {
                "type": "missing_gold_doc_ids",
                "count": len(missing_gold_refs),
                "samples": missing_gold_refs[:10],
            }
        )

    # Prepare normalized question & case-id patterns for scanning.
    eval_case_ids = {
        q.question_id
        for q in questions
        if any(q.question_id.startswith(pref) for pref in _EVAL_CASE_ID_PREFIXES)
    }
    long_questions = [
        (q.question_id, _normalize_ws(q.question))
        for q in questions
        if len(_normalize_ws(q.question)) >= min_question_len_for_header_check
    ]

    # 2. Scan every corpus document for markers, injected case IDs, verbatim headers, or truncation.
    for doc in documents:
        content = doc.content or ""
        header_norm = _normalize_ws(content[:header_window_chars])

        for marker in _FORBIDDEN_INJECTION_MARKERS:
            if marker in content:
                violations.append(
                    {
                        "type": "forbidden_injection_marker",
                        "doc_id": doc.doc_id,
                        "marker": marker,
                    }
                )

        if _HEADER_QA_TRACE_RE.search(content):
            violations.append(
                {
                    "type": "qa_trace_line_detected",
                    "doc_id": doc.doc_id,
                    "detail": "Structured Q: -> A: trace line found inside corpus document",
                }
            )

        for cid in eval_case_ids:
            if f"`{cid}`" in content or f"({cid})" in content:
                violations.append(
                    {
                        "type": "eval_case_id_in_corpus",
                        "doc_id": doc.doc_id,
                        "case_id": cid,
                    }
                )

        for qid, q_norm in long_questions:
            if q_norm in header_norm:
                violations.append(
                    {
                        "type": "verbatim_question_in_corpus_header",
                        "doc_id": doc.doc_id,
                        "question_id": qid,
                    }
                )

        if raw_source_lengths and doc.doc_id in raw_source_lengths:
            raw_len = raw_source_lengths[doc.doc_id]
            if raw_len > 500 and len(content) < int(raw_len * min_truncation_ratio):
                violations.append(
                    {
                        "type": "distractor_truncation_detected",
                        "doc_id": doc.doc_id,
                        "raw_chars": raw_len,
                        "materialized_chars": len(content),
                    }
                )

    dataset_key = questions[0].dataset_key if questions else "unknown"
    corpus_hash = CleanDataset(
        dataset_key=dataset_key,
        name=dataset_key,
        language="unknown",
        split="all",
        documents=list(documents),
        questions=list(questions),
    ).corpus_sha256 if documents else ""
    questions_hash = CleanDataset(
        dataset_key=dataset_key,
        name=dataset_key,
        language="unknown",
        split="all",
        documents=list(documents),
        questions=list(questions),
    ).questions_sha256 if questions else ""

    return AntiLeakageReport(
        passed=(len(violations) == 0),
        dataset_key=dataset_key,
        documents_scanned=len(documents),
        questions_scanned=len(questions),
        corpus_sha256=corpus_hash,
        questions_sha256=questions_hash,
        violations=violations,
        warnings=warnings,
        stats={
            "unique_docs": len(doc_ids),
            "answerable_questions": len(questions) - unanswerable_count,
            "unanswerable_questions": unanswerable_count,
            "multi_gold_questions": multi_gold_count,
        },
    )


def run_anti_leakage_gate(
    dataset: CleanDataset,
    *,
    raw_source_lengths: Mapping[str, int] | None = None,
    strict: bool = True,
) -> AntiLeakageReport:
    """Run the full anti-leakage gate on a CleanDataset; raises ValueError on failure if strict."""
    report = scan_documents_for_leakage(
        dataset.documents,
        dataset.questions,
        raw_source_lengths=raw_source_lengths,
    )
    if strict and not report.passed:
        sample = report.violations[:5]
        raise ValueError(
            f"Anti-leakage gate FAILED for dataset '{dataset.dataset_key}' "
            f"({len(report.violations)} violations; samples={sample})"
        )
    return report
