"""Read a content-free case projection from a completed native SAG benchmark."""

from __future__ import annotations

import json
import math
import re
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field, StrictBool

from retrievalci.rag_eval.regression import load_report
from retrievalci.rag_eval.types import Tier

if TYPE_CHECKING:
    from pathlib import Path

_SYSTEM = "sag_engine"
_SAFE_ID = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$"
_SHA256 = r"^[a-f0-9]{64}$"


class SagCaseError(ValueError):
    """A safe error describing why an artifact could not be projected."""


class _JudgeProtocol(BaseModel):
    judge_enabled: StrictBool


class _QualityLatency(BaseModel):
    protocol: _JudgeProtocol


class _Manifest(BaseModel):
    benchmark: Literal["retrievalci_v0"]
    status: Literal["COMPLETED"]
    run_id: str = Field(pattern=_SAFE_ID)
    questions_sha256: str = Field(pattern=_SHA256)
    questions: int = Field(gt=0)
    schema_name: str = Field(alias="schema")
    project_id: str
    quality_latency: _QualityLatency | None = None


class _Response(BaseModel):
    answer_status: Literal["answered", "no_answer"]
    summary: str
    sections: list[dict[str, object]] | None = None
    citations: list[dict[str, object]] | None = None


class _Diagnostics(BaseModel):
    question_id: str
    tier: Tier
    expected_abstain: StrictBool
    unanswerable: StrictBool
    ground_truth_citations: list[str]
    retrieved_unique_docs: list[str]
    retrieval_source_precision: float | None
    retrieval_source_recall: float | None
    abstention_correctness: float | None
    error: object
    response: _Response


def _metric(value: int | float | None, missing_reason: str = "not_measured") -> dict[str, object]:
    if value is None:
        return {"status": "unavailable", "value": None, "reason": missing_reason}
    if not math.isfinite(value):
        raise SagCaseError("The SAG case contains a non-finite metric.")
    return {"status": "measured", "value": value}


def read_sag_case(run_dir: Path, case_id: str) -> dict[str, object]:
    """Return allowlisted facts and scores for one case, without reading the corpus."""
    if re.fullmatch(_SAFE_ID, case_id) is None:
        raise SagCaseError("Invalid case ID.")

    try:
        manifest = _Manifest.model_validate_json((run_dir / "run_manifest.json").read_text(encoding="utf-8"))
        report = load_report(run_dir / "bench_v0_with_sag.json")
        diagnostics = json.loads((run_dir / "bench_v0_sag_diagnostics.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise SagCaseError("Expected readable artifacts from a completed native SAG benchmark.") from None

    if not isinstance(diagnostics, dict):
        raise SagCaseError("Invalid SAG diagnostics index.")
    rows = [row for row in report.rows if row.system == _SYSTEM]
    row_ids = {row.question_id for row in rows}
    if len(rows) != manifest.questions or len(row_ids) != len(rows) or row_ids != diagnostics.keys():
        raise SagCaseError("SAG report, manifest and diagnostics disagree on case coverage.")
    if case_id not in row_ids:
        raise SagCaseError("The requested case is absent from the SAG run.")
    row = next(row for row in rows if row.question_id == case_id)
    try:
        diag = _Diagnostics.model_validate(diagnostics[case_id])
    except ValueError:
        raise SagCaseError("The selected case has invalid SAG diagnostics.") from None

    answer = row.answer
    corpus_hash = answer.corpus_version_hash
    unique_docs = list(dict.fromkeys(citation.source_path for citation in answer.retrieved_sources))
    if (
        diag.question_id != case_id
        or diag.tier != row.tier
        or diag.error
        or corpus_hash is None
        or re.fullmatch(_SHA256, corpus_hash) is None
        or answer.index_build_id != f"sag://{manifest.schema_name}/{manifest.project_id}"
        or answer.answer != diag.response.summary
        or answer.refused != (diag.response.answer_status == "no_answer")
        or unique_docs != diag.retrieved_unique_docs
        or row.retrieval_source_precision != diag.retrieval_source_precision
        or row.retrieval_source_recall != diag.retrieval_source_recall
        or row.abstention_correctness != diag.abstention_correctness
    ):
        raise SagCaseError("SAG report, manifest and diagnostics disagree for the requested case.")

    sections = diag.response.sections
    citations = diag.response.citations
    if (sections is not None and len(sections) != len(answer.retrieved_sources)) or (
        citations is not None and len(citations) != len(answer.answer_citations)
    ):
        raise SagCaseError("SAG report and diagnostics disagree on section or citation counts.")
    quality_latency = manifest.quality_latency
    judge_disabled = quality_latency is not None and not quality_latency.protocol.judge_enabled
    if judge_disabled and (row.faithfulness is not None or row.relevance is not None):
        raise SagCaseError("SAG report contains judge scores for a run with judging disabled.")

    judge_missing_reason = "judge_disabled" if judge_disabled else "not_measured"
    return {
        "schema_version": "retrievalci.sag_case.v1",
        "origin": {
            "benchmark": manifest.benchmark,
            "run_id": manifest.run_id,
            "system": _SYSTEM,
            "case_id": case_id,
            "questions_sha256": manifest.questions_sha256,
            "corpus_version_hash": corpus_hash,
        },
        "tier": row.tier,
        "answer_status": diag.response.answer_status,
        "expected_abstain": diag.expected_abstain,
        "unanswerable": diag.unanswerable,
        "metrics": {
            "retrieved_source_count": _metric(len(unique_docs)),
            "ground_truth_source_count": _metric(len(set(diag.ground_truth_citations))),
            "retrieval_source_precision": _metric(row.retrieval_source_precision, "no_retrieved_sources"),
            "retrieval_source_recall": _metric(row.retrieval_source_recall, "no_ground_truth_sources"),
            "retrieved_section_count": _metric(
                len(sections) if sections is not None else None, "not_recorded"
            ),
            "retrieval_section_precision": _metric(None, "no_ground_truth_sections"),
            "retrieval_section_recall": _metric(None, "no_ground_truth_sections"),
            "answer_citation_count": _metric(
                len(citations) if citations is not None else None, "not_recorded"
            ),
            "answer_citation_precision": _metric(row.answer_citation_precision, "no_answer_citations"),
            "answer_citation_recall": _metric(row.answer_citation_recall, "no_ground_truth_sources"),
            "abstention_correctness": _metric(row.abstention_correctness, "not_applicable"),
            "faithfulness": _metric(row.faithfulness, judge_missing_reason),
            "relevance": _metric(row.relevance, judge_missing_reason),
        },
    }
