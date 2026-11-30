from __future__ import annotations

import json
import sys

import pytest
from retrievalci.cli import main
from retrievalci.rag_eval.metrics import compute_row
from retrievalci.rag_eval.sag_case import SagCaseError, read_sag_case
from retrievalci.rag_eval.types import Citation, ComparisonReport, QAItem, SystemAnswer

CASE_ID = "fixture_0001"
PRIVATE_SOURCE = "private-fixture-source.md"
PRIVATE_ANSWER = "private-fixture-answer"
PRIVATE_PROJECT = "private-fixture-project"


def _write_json(path, value) -> None:
    path.write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def sag_run(tmp_path):
    case = QAItem(
        id=CASE_ID,
        tier="single_hop",
        question="private-fixture-question",
        ground_truth_answer="private-fixture-label",
        ground_truth_citations=(PRIVATE_SOURCE,),
    )
    answer = SystemAnswer(
        answer=PRIVATE_ANSWER,
        citations=(),
        retrieved_sources=(Citation(source_path=PRIVATE_SOURCE),),
        latency_ms=1.0,
        tokens_used=0,
        refused=True,
        corpus_version_hash="b" * 64,
        index_build_id=f"sag://sag/{PRIVATE_PROJECT}",
    )
    row = compute_row("sag_engine", case, answer)
    historical = row.model_copy(update={"system": "historical_provider", "retrieval_source_recall": 0.0})
    report = ComparisonReport(
        systems=(historical.system, row.system),
        n_questions=1,
        n_per_tier={"single_hop": 1},
        rows=[historical, row],
    )
    (tmp_path / "bench_v0_with_sag.json").write_text(report.model_dump_json(), encoding="utf-8")
    _write_json(
        tmp_path / "run_manifest.json",
        {
            "benchmark": "retrievalci_v0",
            "status": "COMPLETED",
            "run_id": "fixture-sag-run",
            "questions_sha256": "a" * 64,
            "questions": 1,
            "schema": "sag",
            "project_id": PRIVATE_PROJECT,
            "user_id": "private-fixture-user",
            "quality_latency": {"protocol": {"judge_enabled": False}},
        },
    )
    _write_json(
        tmp_path / "bench_v0_sag_diagnostics.json",
        {
            CASE_ID: {
                "question_id": CASE_ID,
                "tier": case.tier,
                "question": case.question,
                "ground_truth_citations": list(case.ground_truth_citations),
                "retrieved_unique_docs": [PRIVATE_SOURCE],
                "expected_abstain": case.expected_abstain,
                "unanswerable": case.unanswerable,
                "retrieval_source_precision": row.retrieval_source_precision,
                "retrieval_source_recall": row.retrieval_source_recall,
                "abstention_correctness": row.abstention_correctness,
                "error": None,
                "response": {
                    "answer_status": "no_answer",
                    "summary": PRIVATE_ANSWER,
                    "sections": [{"content": "private-fixture-section"}],
                    "citations": [],
                },
            },
        },
    )
    return tmp_path


def test_sag_case_cli_only_emits_allowlisted_metrics(sag_run, monkeypatch, capsys) -> None:
    monkeypatch.setattr(
        sys, "argv", ["retrievalci", "rag", "sag-case", "--run-dir", str(sag_run), "--case-id", CASE_ID]
    )
    with pytest.raises(SystemExit) as exit_info:
        main()
    assert exit_info.value.code == 0
    captured = capsys.readouterr()
    assert "private-fixture" not in captured.out
    case = json.loads(captured.out)
    assert case["origin"]["system"] == "sag_engine"
    assert case["origin"]["run_id"] == "fixture-sag-run"
    assert case["answer_status"] == "no_answer"
    metrics = case["metrics"]
    assert metrics["retrieval_source_recall"] == {"status": "measured", "value": 1.0}
    assert metrics["retrieved_section_count"] == {"status": "measured", "value": 1}
    assert metrics["retrieval_section_recall"] == {
        "status": "unavailable",
        "value": None,
        "reason": "no_ground_truth_sections",
    }
    assert metrics["answer_citation_count"] == {"status": "measured", "value": 0}
    assert metrics["answer_citation_recall"] == {"status": "measured", "value": 0.0}
    assert metrics["answer_citation_precision"] == {
        "status": "unavailable",
        "value": None,
        "reason": "no_answer_citations",
    }
    assert metrics["abstention_correctness"] == {"status": "measured", "value": 0.0}
    judge_disabled = {
        "status": "unavailable",
        "value": None,
        "reason": "judge_disabled",
    }
    assert metrics["faithfulness"] == judge_disabled
    assert metrics["relevance"] == judge_disabled


def test_sag_case_reports_missing_observation_separately_from_zero(sag_run) -> None:
    path = sag_run / "bench_v0_sag_diagnostics.json"
    diagnostics = json.loads(path.read_text(encoding="utf-8"))
    del diagnostics[CASE_ID]["response"]["citations"]
    _write_json(path, diagnostics)

    metrics = read_sag_case(sag_run, CASE_ID)["metrics"]
    assert metrics["answer_citation_count"] == {
        "status": "unavailable",
        "value": None,
        "reason": "not_recorded",
    }
    assert metrics["answer_citation_recall"] == {"status": "measured", "value": 0.0}


@pytest.mark.parametrize("file_name", ["run_manifest.json", "bench_v0_sag_diagnostics.json"])
def test_sag_case_rejects_artifacts_from_different_runs(sag_run, file_name) -> None:
    path = sag_run / file_name
    payload = json.loads(path.read_text(encoding="utf-8"))
    if file_name == "run_manifest.json":
        payload["project_id"] = "another-private-project"
    else:
        payload[CASE_ID]["response"]["summary"] = "another-private-answer"
    _write_json(path, payload)

    with pytest.raises(SagCaseError, match="disagree for the requested case"):
        read_sag_case(sag_run, CASE_ID)


def test_sag_case_missing_from_sag_run_does_not_select_historical_row(sag_run) -> None:
    path = sag_run / "bench_v0_with_sag.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    report["rows"][0]["question_id"] = "historical_only"
    _write_json(path, report)

    with pytest.raises(SagCaseError, match="absent from the SAG run"):
        read_sag_case(sag_run, "historical_only")
