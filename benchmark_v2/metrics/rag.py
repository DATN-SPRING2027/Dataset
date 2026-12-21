"""Standardized RAG End-to-End, Citation, Abstention, Governance, and Latency metrics.

Strict anti-gaming guarantees:
- Citation metrics use ONLY raw `measurement.answer_citations` parsed from the generated answer
  (NEVER falls back to retrieved_docs[0]).
- Mandatory points coverage evaluates ONLY `measurement.answer` (NEVER concatenates retrieved chunks).
- Abstention separates True Refusal F1 (on unanswerable) from False Refusal Rate (on answerable).
- Latency distributions enforce physical invariants `0 <= retrieval <= first_token <= latency`
  on matched-answered samples.
"""

from __future__ import annotations

import math
import re
import statistics
from collections.abc import Sequence
from typing import Any

from benchmark_quality import (
    compute_mandatory_coverage,
    evaluate_must_not_cite,
    validate_latency_row,
)
from benchmark_v2.schemas import EvalQuestion, QueryMeasurement

_CITED_DOC_RE = re.compile(r"\[doc:([^\]]+)\]")


def parse_inline_doc_citations(answer_text: str) -> list[str]:
    """Extract unique doc IDs cited inline via `[doc:...]` tokens, stripping `#chunk-N` suffixes."""
    seen: set[str] = set()
    out: list[str] = []
    for match in _CITED_DOC_RE.finditer(answer_text or ""):
        token = match.group(1).strip()
        doc_id = token.split("#chunk-", 1)[0].strip()
        if doc_id and doc_id not in seen:
            seen.add(doc_id)
            out.append(doc_id)
    return out


def _f1(p: float, r: float) -> float:
    return (2.0 * p * r / (p + r)) if (p + r) > 0 else 0.0


def score_rag_measurement(
    question: EvalQuestion,
    measurement: QueryMeasurement,
) -> dict[str, Any]:
    """Score one raw (question, measurement) pair without any post-hoc filtering."""
    gold_set = set(question.gold_doc_ids)
    # Use raw answer citations ONLY (never substitute ranked_doc_ids[0])
    cited_list = list(dict.fromkeys(str(c).strip() for c in measurement.answer_citations if str(c).strip()))
    cited_set = set(cited_list)

    if question.should_abstain or not gold_set:
        cit_p = None
        cit_r = None
        cit_f1 = None
    else:
        intersect = cited_set & gold_set
        cit_p = (len(intersect) / len(cited_set)) if cited_set else 0.0
        cit_r = len(intersect) / len(gold_set)
        cit_f1 = _f1(cit_p, cit_r)

    # Abstention confusion cell
    if question.should_abstain:
        abstention_outcome = "tp_refusal" if measurement.refused else "fn_missed_refusal"
    else:
        abstention_outcome = "fp_false_refusal" if measurement.refused else "tn_answered"

    # Mandatory points coverage strictly on generated answer prose ONLY
    mandatory_res = compute_mandatory_coverage(measurement.answer, question.must_include_terms)
    if question.should_abstain:
        mandatory_cov = None
    else:
        mandatory_cov = mandatory_res["coverage"]

    # Must-not-cite violations on raw answer citations
    answer_status = "no_answer" if measurement.refused else "answered"
    mnc_res = evaluate_must_not_cite(
        cited_list,
        question.must_not_cite,
        answer_status=answer_status,
    )

    return {
        "question_id": question.question_id,
        "tier": question.tier,
        "should_abstain": question.should_abstain,
        "refused": measurement.refused,
        "abstention_outcome": abstention_outcome,
        "answer_citation_precision": cit_p,
        "answer_citation_recall": cit_r,
        "answer_citation_f1": cit_f1,
        "mandatory_points_coverage": mandatory_cov,
        "mandatory_points_mode": mandatory_res["mode"],
        "must_not_cite_violations": mnc_res["violation_count"],
        "has_valid_citation": mnc_res["has_valid_citation"],
        "answer_length_chars": len(measurement.answer or ""),
        "error": measurement.error,
    }


def aggregate_rag_metrics(scored_rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate RAG citation, abstention, mandatory coverage, and governance metrics."""
    cit_p_vals = [r["answer_citation_precision"] for r in scored_rows if r["answer_citation_precision"] is not None]
    cit_r_vals = [r["answer_citation_recall"] for r in scored_rows if r["answer_citation_recall"] is not None]
    cit_f1_vals = [r["answer_citation_f1"] for r in scored_rows if r["answer_citation_f1"] is not None]
    mand_vals = [r["mandatory_points_coverage"] for r in scored_rows if r["mandatory_points_coverage"] is not None]

    tp = sum(1 for r in scored_rows if r["abstention_outcome"] == "tp_refusal")
    fn = sum(1 for r in scored_rows if r["abstention_outcome"] == "fn_missed_refusal")
    fp = sum(1 for r in scored_rows if r["abstention_outcome"] == "fp_false_refusal")
    tn = sum(1 for r in scored_rows if r["abstention_outcome"] == "tn_answered")

    n_unanswerable = tp + fn
    n_answerable = fp + tn
    abs_prec = (tp / (tp + fp)) if (tp + fp) > 0 else (1.0 if n_unanswerable == 0 else 0.0)
    abs_rec = (tp / n_unanswerable) if n_unanswerable > 0 else None
    abs_f1 = _f1(abs_prec, abs_rec) if abs_rec is not None else None
    false_refusal_rate = (fp / n_answerable) if n_answerable > 0 else 0.0

    mnc_total = sum(int(r["must_not_cite_violations"]) for r in scored_rows)
    errors = sum(1 for r in scored_rows if r.get("error"))

    return {
        "n_total": len(scored_rows),
        "n_answerable": n_answerable,
        "n_unanswerable": n_unanswerable,
        "errors": errors,
        "answer_citation_precision": round(statistics.fmean(cit_p_vals), 6) if cit_p_vals else None,
        "answer_citation_recall": round(statistics.fmean(cit_r_vals), 6) if cit_r_vals else None,
        "answer_citation_f1": round(statistics.fmean(cit_f1_vals), 6) if cit_f1_vals else None,
        "mandatory_points_coverage": round(statistics.fmean(mand_vals), 6) if mand_vals else None,
        "abstention_precision": round(abs_prec, 6) if n_unanswerable > 0 else None,
        "abstention_recall": round(abs_rec, 6) if abs_rec is not None else None,
        "abstention_f1": round(abs_f1, 6) if abs_f1 is not None else None,
        "false_refusal_rate": round(false_refusal_rate, 6),
        "abstention_confusion": {"tp": tp, "fn": fn, "fp": fp, "tn": tn},
        "must_not_cite_violations": mnc_total,
    }


def _percentile_stats(samples: Sequence[float]) -> dict[str, Any]:
    if not samples:
        return {"n": 0, "mean_ms": None, "p50_ms": None, "p95_ms": None, "p99_ms": None, "iqr_ms": None}
    ordered = sorted(float(x) for x in samples)
    n = len(ordered)
    q25 = ordered[max(0, math.ceil(0.25 * n) - 1)]
    q75 = ordered[max(0, math.ceil(0.75 * n) - 1)]
    return {
        "n": n,
        "mean_ms": round(statistics.fmean(ordered), 2),
        "p50_ms": round(statistics.median(ordered), 2),
        "p95_ms": round(ordered[max(0, math.ceil(0.95 * n) - 1)], 2),
        "p99_ms": round(ordered[max(0, math.ceil(0.99 * n) - 1)], 2),
        "iqr_ms": round(q75 - q25, 2),
    }


def aggregate_latency_distributions(
    measurements: Sequence[QueryMeasurement],
    *,
    strict_invariants: bool = True,
) -> dict[str, Any]:
    """Compute matched-sample latency distributions and verify physical timing invariants."""
    violations: list[str] = []
    rows = [
        {
            "question_id": m.question_id,
            "retrieval_latency_ms": m.retrieval_latency_ms,
            "first_token_ms": m.first_token_ms,
            "latency_ms": m.latency_ms,
            "error": m.error,
        }
        for m in measurements
    ]
    for row in rows:
        violations.extend(validate_latency_row(row, strict=strict_invariants))

    ok_rows = [r for r in rows if not r.get("error")]
    matched_rows = [
        r
        for r in ok_rows
        if r["retrieval_latency_ms"] is not None
        and r["first_token_ms"] is not None
        and r["latency_ms"] is not None
    ]

    return {
        "n_requests": len(rows),
        "n_errors": len(rows) - len(ok_rows),
        "invariant_violations": violations,
        "all_successful": {
            "retrieval_ms": _percentile_stats([r["retrieval_latency_ms"] for r in ok_rows if r["retrieval_latency_ms"] is not None]),
            "ttft_ms": _percentile_stats([r["first_token_ms"] for r in ok_rows if r["first_token_ms"] is not None]),
            "e2e_ms": _percentile_stats([r["latency_ms"] for r in ok_rows if r["latency_ms"] is not None]),
        },
        "matched_answered": {
            "retrieval_ms": _percentile_stats([r["retrieval_latency_ms"] for r in matched_rows]),
            "ttft_ms": _percentile_stats([r["first_token_ms"] for r in matched_rows]),
            "e2e_ms": _percentile_stats([r["latency_ms"] for r in matched_rows]),
        },
    }
