"""End-to-end Clean Benchmark Suite v2 Orchestrator.

Execution lifecycle per dataset:
1. Load CleanDataset & run fail-closed Anti-Leakage Gate (aborts immediately on any violation).
2. For each BenchmarkSystem (sequentially, isolated):
   a. Ingest clean corpus -> record IngestStats (throughput, tokens, peak VRAM).
   b. Run dummy warm-up queries (NEVER eval questions, so eval query caches stay cold).
   c. Run Pass 1 live evaluation across all EvalQuestions -> persist raw JSONL immediately.
   d. Optional Pass 2..N rotated warm-latency repeats (latency telemetry only; never picks best score).
   e. Close & tear down system cleanly before next system starts.
3. Score all systems with identical strict IR (@1/@3/@5/@10, fixed-K), RAG, Latency Invariants,
   Bootstrap 95% CIs, and Paired Bootstrap Significance tests.
4. Optional Phase B: Independent Cross-Family LLM-as-a-Judge (Pointwise + Blind Pairwise A/B).
5. Write immutable `run_manifest.json`, `benchmark_report.json`, `scorecard.md`, and `pareto.csv`.
"""

from __future__ import annotations

import csv
import json
import os
import platform
import statistics
import subprocess
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from benchmark_v2.data.anti_leakage import AntiLeakageReport, run_anti_leakage_gate
from benchmark_v2.metrics.ir import DEFAULT_K_VALUES, aggregate_ir_metrics, multi_k_ir_metrics
from benchmark_v2.metrics.judge import IndependentLLMJudge
from benchmark_v2.metrics.rag import (
    aggregate_latency_distributions,
    aggregate_rag_metrics,
    score_rag_measurement,
)
from benchmark_v2.metrics.stats import bootstrap_ci, paired_bootstrap_test
from benchmark_v2.reporting import render_scorecard_markdown
from benchmark_v2.schemas import (
    CleanDataset,
    EvalQuestion,
    HardwareSpec,
    IngestStats,
    QueryMeasurement,
)
from benchmark_v2.systems.base import BenchmarkSystem

_DUMMY_WARMUP_QUERIES: tuple[str, ...] = (
    "Warmup calibration probe alpha: verify retrieval and streaming pipeline latency.",
    "Warmup calibration probe beta: inspect steady-state throughput and memory pool.",
    "Warmup calibration probe gamma: confirm deterministic decoding readiness.",
)


def _git_sha(repo_dir: Path | None) -> str:
    if repo_dir is None or not repo_dir.exists():
        return ""
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_dir), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return proc.stdout.strip() if proc.returncode == 0 else ""
    except Exception:
        return ""


def collect_hardware_spec(
    *,
    dataset_repo: Path | None = None,
    sag_repo: Path | None = None,
    qdrant_mode: str = "local_loopback",
    postgres_mode: str = "local_loopback",
) -> HardwareSpec:
    gpu_name: str | None = None
    gpu_vram_gb: float | None = None
    cuda_version: str | None = None
    vllm_version: str | None = None
    ram_gb: float | None = None

    try:
        import torch  # type: ignore[import-not-found]

        if torch.cuda.is_available():
            props = torch.cuda.get_device_properties(0)
            gpu_name = props.name
            gpu_vram_gb = round(props.total_memory / (1024**3), 2)
            cuda_version = str(torch.version.cuda)
    except Exception:
        pass

    if gpu_name is None:
        try:
            proc = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                parts = [p.strip() for p in proc.stdout.splitlines()[0].split(",")]
                if len(parts) >= 2:
                    gpu_name = parts[0]
                    gpu_vram_gb = round(float(parts[1]) / 1024.0, 2)
        except Exception:
            pass

    try:
        import vllm  # type: ignore[import-not-found]

        vllm_version = str(getattr(vllm, "__version__", ""))
    except Exception:
        pass

    try:
        if hasattr(os, "sysconf") and "SC_PHYS_PAGES" in os.sysconf_names:
            ram_bytes = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
            ram_gb = round(ram_bytes / (1024**3), 2)
    except Exception:
        pass

    return HardwareSpec(
        platform=f"{platform.system()} {platform.release()} ({platform.machine()})",
        gpu_name=gpu_name,
        gpu_vram_gb=gpu_vram_gb,
        cpu_count=os.cpu_count() or 1,
        ram_gb=ram_gb,
        python_version=platform.python_version(),
        cuda_version=cuda_version,
        vllm_version=vllm_version,
        qdrant_mode=qdrant_mode,
        postgres_mode=postgres_mode,
        dataset_git_sha=_git_sha(dataset_repo),
        sag_git_sha=_git_sha(sag_repo),
    )


def _write_jsonl(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


async def run_benchmark_suite(
    dataset: CleanDataset,
    systems: Sequence[BenchmarkSystem],
    *,
    output_dir: Path,
    top_k: int = 5,
    k_values: Sequence[int] = DEFAULT_K_VALUES,
    warmup_queries: int = 3,
    latency_repeats: int = 1,
    judge: IndependentLLMJudge | None = None,
    pairwise_anchors: Sequence[tuple[str, str]] = (),
    models_config: dict[str, Any] | None = None,
    hardware_spec: HardwareSpec | None = None,
    external_references: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute the full controlled benchmark suite on a CleanDataset and persist all artifacts."""
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_dir = output_dir / "raw_measurements"
    raw_dir.mkdir(parents=True, exist_ok=True)

    # 1. Fail-closed Anti-Leakage Gate BEFORE any system touches data.
    leak_report: AntiLeakageReport = run_anti_leakage_gate(
        dataset,
        raw_source_lengths=dataset.provenance.get("raw_source_lengths"),
        strict=True,
    )
    (output_dir / "anti_leakage_certificate.json").write_text(
        json.dumps(leak_report.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    started_at = datetime.now(UTC).isoformat()
    ingest_by_sys: dict[str, IngestStats] = {}
    pass1_by_sys: dict[str, list[QueryMeasurement]] = {}
    repeats_by_sys: dict[str, list[QueryMeasurement]] = {}

    # 2. Sequential isolated execution of every system on identical hardware & corpus.
    for system in systems:
        print(f"\n[Benchmark v2] === SYSTEM: {system.name} | Dataset: {dataset.dataset_key} ===", flush=True)
        try:
            ingest_stats = await system.ingest(dataset)
            ingest_by_sys[system.name] = ingest_stats
            print(
                f"  Ingested {ingest_stats.doc_count} docs ({ingest_stats.chunk_count} chunks) "
                f"in {ingest_stats.elapsed_seconds:.2f}s ({ingest_stats.docs_per_second:.1f} docs/s)",
                flush=True,
            )

            # Dummy warm-up (NOT evaluation questions)
            for w_idx in range(warmup_queries):
                dummy_q = EvalQuestion(
                    question_id=f"__warmup_{w_idx}",
                    dataset_key=dataset.dataset_key,
                    question=_DUMMY_WARMUP_QUERIES[w_idx % len(_DUMMY_WARMUP_QUERIES)],
                    gold_doc_ids=(),
                )
                await system.query(dummy_q, top_k=top_k)

            # Pass 1: Primary quality + steady-state latency measurement
            sys_pass1: list[QueryMeasurement] = []
            for q_idx, q in enumerate(dataset.questions, start=1):
                m = await system.query(q, top_k=top_k)
                sys_pass1.append(m)
                if q_idx % 10 == 0 or q_idx == len(dataset.questions):
                    print(
                        f"  [{system.name}] Pass 1: {q_idx}/{len(dataset.questions)} "
                        f"({q.question_id}) ret={m.retrieval_latency_ms:.0f}ms e2e={m.latency_ms:.0f}ms err={m.error}",
                        flush=True,
                    )
            pass1_by_sys[system.name] = sys_pass1
            _write_jsonl(raw_dir / f"{system.name}_pass1.jsonl", [m.to_dict() for m in sys_pass1])

            # Optional latency repeats (Pass 2..N) with deterministic rotation
            sys_repeats: list[QueryMeasurement] = []
            for rep in range(2, latency_repeats + 1):
                offset = (rep - 1) % max(1, len(dataset.questions))
                rotated = list(dataset.questions[offset:]) + list(dataset.questions[:offset])
                for q in rotated:
                    m_rep = await system.query(q, top_k=top_k)
                    m_rep.meta["repeat_pass"] = rep
                    sys_repeats.append(m_rep)
                print(f"  [{system.name}] Latency repeat pass {rep}/{latency_repeats} complete.", flush=True)
            repeats_by_sys[system.name] = sys_repeats
            if sys_repeats:
                _write_jsonl(raw_dir / f"{system.name}_repeats.jsonl", [m.to_dict() for m in sys_repeats])
        finally:
            await system.close()

    # 3. Deterministic Evaluation (IR + RAG + Per-Tier + Latency + Bootstrap CIs)
    q_by_id = {q.question_id: q for q in dataset.questions}
    system_summaries: dict[str, dict[str, Any]] = {}
    per_sys_metric_by_qid: dict[str, dict[str, dict[str, float | None]]] = {}

    for sys_name in [s.name for s in systems]:
        measurements = pass1_by_sys[sys_name]
        ir_rows_answerable: list[dict[str, dict[str, float]]] = []
        ir_by_tier: dict[str, list[dict[str, dict[str, float]]]] = {}
        rag_rows: list[dict[str, Any]] = []

        metric_maps: dict[str, dict[str, float | None]] = {
            "ndcg@5": {},
            "recall@5": {},
            "mrr@5": {},
            "ndcg@10": {},
            "recall@10": {},
            "answer_citation_f1": {},
            "mandatory_points_coverage": {},
            "faithfulness": {},
            "relevance": {},
            "correctness": {},
        }

        per_query_audit: list[dict[str, Any]] = []
        for m in measurements:
            q = q_by_id[m.question_id]
            rag_score = score_rag_measurement(q, m)
            rag_rows.append(rag_score)
            metric_maps["answer_citation_f1"][q.question_id] = rag_score["answer_citation_f1"]
            metric_maps["mandatory_points_coverage"][q.question_id] = rag_score["mandatory_points_coverage"]

            ir_mk: dict[str, dict[str, float]] | None = None
            if not q.should_abstain and q.gold_doc_ids:
                ir_mk = multi_k_ir_metrics(m.ranked_doc_ids, set(q.gold_doc_ids), k_values)
                ir_rows_answerable.append(ir_mk)
                ir_by_tier.setdefault(q.tier, []).append(ir_mk)
                if "@5" in ir_mk:
                    metric_maps["ndcg@5"][q.question_id] = ir_mk["@5"]["ndcg"]
                    metric_maps["recall@5"][q.question_id] = ir_mk["@5"]["recall"]
                    metric_maps["mrr@5"][q.question_id] = ir_mk["@5"]["mrr"]
                if "@10" in ir_mk:
                    metric_maps["ndcg@10"][q.question_id] = ir_mk["@10"]["ndcg"]
                    metric_maps["recall@10"][q.question_id] = ir_mk["@10"]["recall"]

            per_query_audit.append(
                {
                    "question_id": q.question_id,
                    "tier": q.tier,
                    "gold_doc_ids": list(q.gold_doc_ids),
                    "ranked_doc_ids": m.ranked_doc_ids,
                    "answer_citations": m.answer_citations,
                    "ir": ir_mk,
                    "rag": rag_score,
                    "latency_ms": {
                        "retrieval": m.retrieval_latency_ms,
                        "ttft": m.first_token_ms,
                        "e2e": m.latency_ms,
                    },
                    "tokens": {
                        "prompt": m.prompt_tokens,
                        "completion": m.completion_tokens,
                        "embedding": m.embedding_tokens,
                        "total": m.total_tokens,
                    },
                }
            )

        _write_jsonl(output_dir / f"audit_{sys_name}.jsonl", per_query_audit)

        ir_agg = aggregate_ir_metrics(ir_rows_answerable, k_values)
        ir_tier_agg = {
            tier: {
                "n": len(rows_t),
                "metrics": aggregate_ir_metrics(rows_t, k_values),
            }
            for tier, rows_t in sorted(ir_by_tier.items())
        }
        rag_agg = aggregate_rag_metrics(rag_rows)
        all_lat_samples = measurements + repeats_by_sys.get(sys_name, [])
        lat_pass1 = aggregate_latency_distributions(measurements, strict_invariants=True)
        lat_all = aggregate_latency_distributions(all_lat_samples, strict_invariants=True)

        avg_total_tok = round(statistics.fmean(m.total_tokens for m in measurements), 1) if measurements else 0.0
        ci95 = {
            "ndcg@5": bootstrap_ci([v for v in metric_maps["ndcg@5"].values() if v is not None]).to_dict(),
            "recall@5": bootstrap_ci([v for v in metric_maps["recall@5"].values() if v is not None]).to_dict(),
            "mrr@5": bootstrap_ci([v for v in metric_maps["mrr@5"].values() if v is not None]).to_dict(),
        }

        per_sys_metric_by_qid[sys_name] = metric_maps
        system_summaries[sys_name] = {
            "system_name": sys_name,
            "ingest": ingest_by_sys[sys_name].to_dict(),
            "ir_metrics": ir_agg,
            "ir_by_tier": ir_tier_agg,
            "ci95": ci95,
            "rag_metrics": rag_agg,
            "latency_pass1": lat_pass1,
            "latency_combined": lat_all,
            "tokens": {
                "avg_total_tokens_per_query": avg_total_tok,
                "sum_prompt_tokens": sum(m.prompt_tokens for m in measurements),
                "sum_completion_tokens": sum(m.completion_tokens for m in measurements),
                "sum_embedding_tokens": sum(m.embedding_tokens for m in measurements),
                "sum_total_tokens": sum(m.total_tokens for m in measurements),
            },
            "judge": None,
        }

    # 4. Optional Phase B: Independent Cross-Family Judge (Pointwise + Blind Pairwise)
    pairwise_summary: list[dict[str, Any]] = []
    if judge is not None:
        print(
            f"\n[Benchmark v2] === INDEPENDENT JUDGE: {judge.model} "
            f"(cross_family={judge.cross_family_independent}) ===",
            flush=True,
        )
        for sys_name in [s.name for s in systems]:
            verdicts = []
            for m in pass1_by_sys[sys_name]:
                q = q_by_id[m.question_id]
                v = await judge.score_pointwise(q, m)
                verdicts.append(v)
                per_sys_metric_by_qid[sys_name]["faithfulness"][q.question_id] = v.faithfulness
                per_sys_metric_by_qid[sys_name]["relevance"][q.question_id] = v.relevance
                per_sys_metric_by_qid[sys_name]["correctness"][q.question_id] = v.correctness
            _write_jsonl(raw_dir / f"judge_pointwise_{sys_name}.jsonl", [v.to_dict() for v in verdicts])

            def _mean_opt(vals: list[float | None]) -> float | None:
                clean = [x for x in vals if x is not None]
                return round(statistics.fmean(clean), 4) if clean else None

            system_summaries[sys_name]["judge"] = {
                "judge_model": judge.model,
                "judge_family": judge.judge_family,
                "cross_family_independent": judge.cross_family_independent,
                "faithfulness_blinded_to_reference": True,
                "n_scored": sum(1 for v in verdicts if v.status == "scored"),
                "n_errors": sum(1 for v in verdicts if v.status == "judge_error"),
                "faithfulness_mean": _mean_opt([v.faithfulness for v in verdicts]),
                "relevance_mean": _mean_opt([v.relevance for v in verdicts]),
                "correctness_mean": _mean_opt([v.correctness for v in verdicts]),
            }

        # Blind Bidirectional Pairwise A/B comparisons
        for sys_a, sys_b in pairwise_anchors:
            if sys_a not in pass1_by_sys or sys_b not in pass1_by_sys:
                continue
            by_q_a = {m.question_id: m for m in pass1_by_sys[sys_a]}
            by_q_b = {m.question_id: m for m in pass1_by_sys[sys_b]}
            pw_verdicts = []
            for q in dataset.questions:
                if q.question_id in by_q_a and q.question_id in by_q_b:
                    pw = await judge.score_pairwise(q, by_q_a[q.question_id], by_q_b[q.question_id])
                    pw_verdicts.append(pw)
            _write_jsonl(raw_dir / f"judge_pairwise_{sys_a}_vs_{sys_b}.jsonl", [v.to_dict() for v in pw_verdicts])
            wins_a = sum(1 for v in pw_verdicts if v.winner == "A")
            wins_b = sum(1 for v in pw_verdicts if v.winner == "B")
            ties = sum(1 for v in pw_verdicts if v.winner == "tie")
            inconsistent = sum(1 for v in pw_verdicts if v.winner == "inconsistent_position_bias")
            errors = sum(1 for v in pw_verdicts if v.winner == "error")
            decided = wins_a + wins_b + ties
            pairwise_summary.append(
                {
                    "system_a": sys_a,
                    "system_b": sys_b,
                    "judge_model": judge.model,
                    "total_pairs": len(pw_verdicts),
                    "wins_a": wins_a,
                    "wins_b": wins_b,
                    "ties": ties,
                    "inconsistent_position_bias": inconsistent,
                    "errors": errors,
                    "win_rate_a_excluding_bias": round(wins_a / decided, 4) if decided > 0 else None,
                    "win_rate_b_excluding_bias": round(wins_b / decided, 4) if decided > 0 else None,
                    "position_bias_rate": round(inconsistent / len(pw_verdicts), 4) if pw_verdicts else 0.0,
                }
            )

    # 5. Paired Bootstrap Statistical Significance across systems
    sys_names = [s.name for s in systems]
    significance_rows: list[dict[str, Any]] = []
    metrics_for_sig = ["ndcg@5", "recall@5", "mrr@5", "answer_citation_f1"]
    if judge is not None:
        metrics_for_sig.extend(["faithfulness", "correctness"])

    for i, sys_a in enumerate(sys_names):
        for sys_b in sys_names[i + 1 :]:
            for metric_name in metrics_for_sig:
                sig = paired_bootstrap_test(
                    metric_name,
                    sys_a,
                    sys_b,
                    per_sys_metric_by_qid[sys_a].get(metric_name, {}),
                    per_sys_metric_by_qid[sys_b].get(metric_name, {}),
                )
                if sig is not None:
                    significance_rows.append(sig.to_dict())

    finished_at = datetime.now(UTC).isoformat()
    hw = hardware_spec or collect_hardware_spec()

    manifest: dict[str, Any] = {
        "benchmark_version": "2.0.0",
        "dataset_key": dataset.dataset_key,
        "dataset_name": dataset.name,
        "language": dataset.language,
        "split": dataset.split,
        "corpus_documents": len(dataset.documents),
        "questions_total": len(dataset.questions),
        "corpus_sha256": dataset.corpus_sha256,
        "questions_sha256": dataset.questions_sha256,
        "anti_leakage_passed": leak_report.passed,
        "post_hoc_harness_filtering_applied": False,
        "flexible_k_used": False,
        "cache_replay_used": False,
        "top_k": top_k,
        "k_values": list(k_values),
        "warmup_queries": warmup_queries,
        "latency_repeats": latency_repeats,
        "systems_evaluated": sys_names,
        "models": models_config or {},
        "hardware": hw.to_dict(),
        "started_at": started_at,
        "finished_at": finished_at,
    }

    full_report: dict[str, Any] = {
        "manifest": manifest,
        "anti_leakage": leak_report.to_dict(),
        "systems": system_summaries,
        "pairwise_significance": significance_rows,
        "judge_pairwise": pairwise_summary,
        "external_references_non_matched": external_references or [],
    }

    (output_dir / "run_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (output_dir / "benchmark_report.json").write_text(
        json.dumps(full_report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # Export Pareto CSV (Accuracy vs Latency vs VRAM vs Tokens)
    pareto_path = output_dir / "pareto.csv"
    with pareto_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "system",
                "ndcg_at_5",
                "recall_at_5",
                "mrr_at_5",
                "precision_at_5_fixed",
                "citation_f1",
                "abstention_f1",
                "faithfulness_1_5",
                "correctness_1_5",
                "retrieval_p50_ms",
                "ttft_p50_ms",
                "e2e_p50_ms",
                "avg_tokens_per_query",
                "ingest_docs_per_s",
                "peak_vram_gb",
            ]
        )
        for sys_name in sys_names:
            s = system_summaries[sys_name]
            ir5 = s["ir_metrics"].get("@5", {})
            rag = s["rag_metrics"]
            jdg = s["judge"] or {}
            lat = s["latency_combined"]["all_successful"]
            ing = s["ingest"]
            writer.writerow(
                [
                    sys_name,
                    ir5.get("ndcg"),
                    ir5.get("recall"),
                    ir5.get("mrr"),
                    ir5.get("precision"),
                    rag.get("answer_citation_f1"),
                    rag.get("abstention_f1"),
                    jdg.get("faithfulness_mean"),
                    jdg.get("correctness_mean"),
                    lat["retrieval_ms"].get("p50_ms"),
                    lat["ttft_ms"].get("p50_ms"),
                    lat["e2e_ms"].get("p50_ms"),
                    s["tokens"]["avg_total_tokens_per_query"],
                    ing.get("docs_per_second"),
                    ing.get("peak_vram_gb"),
                ]
            )

    scorecard_md = render_scorecard_markdown(full_report)
    (output_dir / "scorecard.md").write_text(scorecard_md, encoding="utf-8")
    return full_report
