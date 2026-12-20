"""In-container benchmark execution entrypoint (runs under `/opt/sag-venv/bin/python`).

Supports two clean phases to guarantee process isolation between systems and 100% VRAM
reclamation before launching the cross-family LLM Judge:
1. `--mode run-system --system <NAME>`
   Executes ONE system in a fresh Python process (ingest -> dummy warmup -> pass 1 -> repeats),
   persisting raw JSONL measurements to `--output-dir/raw_measurements/`.
2. `--mode finalize-and-judge`
   Loads all raw system measurements from `--output-dir/raw_measurements/`, computes strict
   fixed-K IR metrics, RAG metrics, latency invariants, Bootstrap 95% CIs, Paired Bootstrap
   p-values, optionally runs the Independent Cross-Family Judge (Pointwise + Blind Pairwise),
   and writes `run_manifest.json`, `benchmark_report.json`, `scorecard.md`, and `pareto.csv`.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import statistics
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Ensure Dataset root and SAG API root are importable when invoked as a script.
DATASET_ROOT = Path(__file__).resolve().parents[2]
if str(DATASET_ROOT) not in sys.path:
    sys.path.insert(0, str(DATASET_ROOT))
_SAG_API_ENV = os.getenv("SAG_API_ROOT")
if _SAG_API_ENV and _SAG_API_ENV not in sys.path:
    sys.path.insert(0, _SAG_API_ENV)

from benchmark_v2.data.anti_leakage import run_anti_leakage_gate  # noqa: E402
from benchmark_v2.data.loader import load_clean_dataset  # noqa: E402
from benchmark_v2.metrics.ir import DEFAULT_K_VALUES, aggregate_ir_metrics, multi_k_ir_metrics  # noqa: E402
from benchmark_v2.metrics.judge import IndependentLLMJudge  # noqa: E402
from benchmark_v2.metrics.rag import (  # noqa: E402
    aggregate_latency_distributions,
    aggregate_rag_metrics,
    score_rag_measurement,
)
from benchmark_v2.metrics.stats import bootstrap_ci, paired_bootstrap_test  # noqa: E402
from benchmark_v2.reporting import render_scorecard_markdown  # noqa: E402
from benchmark_v2.runner import _DUMMY_WARMUP_QUERIES, _write_jsonl, collect_hardware_spec  # noqa: E402
from benchmark_v2.schemas import EvalQuestion, IngestStats, QueryMeasurement  # noqa: E402
from benchmark_v2.systems.base import (  # noqa: E402
    BenchmarkSystem,
    HTTPRerankerClient,
    OpenAIEmbedderClient,
    OpenAIGeneratorClient,
    QdrantVectorStore,
)
from benchmark_v2.systems.baselines import (  # noqa: E402
    BM25RAGSystem,
    DenseRAGSystem,
    HybridRerankRAGSystem,
    HybridRRFRAGSystem,
    VanillaRAGSystem,
)
from benchmark_v2.systems.graph_rag import (  # noqa: E402
    GraphRAGSystem,
    HippoRAGPPRSystem,
    RAPTORTreeSystem,
)
from benchmark_v2.systems.sag_adapter import SAGBenchmarkSystem  # noqa: E402

ALL_SYSTEM_NAMES: tuple[str, ...] = (
    "S0_bm25",
    "S4_vanilla_rag",
    "S2_hybrid_rrf",
    "S3_hybrid_rerank",
    "S5_graphrag",
    "S6_hipporag_ppr",
    "S7_raptor_tree",
    "SAG_prod",
)


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _build_system(
    system_name: str,
    *,
    llm_base_url: str,
    llm_model: str,
    embed_base_url: str,
    embed_model: str,
    rerank_model: str,
    qdrant_url: str,
    database_url: str,
    max_answer_tokens: int,
) -> tuple[BenchmarkSystem, list[Any]]:
    closables: list[Any] = []
    if system_name in {"SAG_base", "SAG_graph_tree", "SAG_prod", "SAG_full"}:
        # Must set env vars BEFORE sag_api.core.db initializes SQLAlchemy engine!
        os.environ["DATABASE_URL"] = database_url
        os.environ["SAG_QDRANT_URL"] = qdrant_url
        os.environ["SAG_LLM_PROVIDER"] = "openai"
        os.environ["SAG_LLM_BASE_URL"] = llm_base_url
        os.environ["SAG_LLM_API_KEY"] = "sk-benchv2-local"
        os.environ["SAG_LLM_MODEL"] = llm_model
        os.environ["SAG_EMBEDDING_BASE_URL"] = embed_base_url
        os.environ["SAG_EMBEDDING_API_KEY"] = "sk-benchv2-local"
        os.environ["SAG_EMBEDDING_MODEL"] = embed_model
        os.environ["SAG_AUTH_MODE"] = "continuum"
        os.environ["SAG_BFF_SERVICE_TOKEN"] = "bench-v2-local-bff-service-token-0123456789abcdef"
        sys_obj: BenchmarkSystem = SAGBenchmarkSystem(
            profile_name=system_name,  # type: ignore[arg-type]
            database_url=database_url,
            qdrant_url=qdrant_url,
            llm_base_url=llm_base_url,
            llm_model=llm_model,
            embedding_base_url=embed_base_url,
            embedding_model=embed_model,
            max_answer_tokens=max_answer_tokens,
        )
        return sys_obj, closables

    gen = OpenAIGeneratorClient(model=llm_model, base_url=llm_base_url, api_key="EMPTY")
    closables.append(gen)
    if system_name == "S0_bm25":
        return BM25RAGSystem(generator=gen, max_answer_tokens=max_answer_tokens), closables

    emb = OpenAIEmbedderClient(model=embed_model, base_url=embed_base_url, api_key="EMPTY")
    store = QdrantVectorStore(url=qdrant_url)
    closables.extend([emb, store])

    if system_name == "S1_dense":
        return DenseRAGSystem(embedder=emb, generator=gen, vector_store=store, max_answer_tokens=max_answer_tokens), closables
    if system_name == "S2_hybrid_rrf":
        return HybridRRFRAGSystem(embedder=emb, generator=gen, vector_store=store, max_answer_tokens=max_answer_tokens), closables
    if system_name == "S3_hybrid_rerank":
        rr = HTTPRerankerClient(model=rerank_model, base_url=embed_base_url, api_key="EMPTY")
        closables.append(rr)
        return (
            HybridRerankRAGSystem(
                embedder=emb,
                reranker=rr,
                generator=gen,
                vector_store=store,
                max_answer_tokens=max_answer_tokens,
            ),
            closables,
        )
    if system_name == "S4_vanilla_rag":
        return VanillaRAGSystem(embedder=emb, generator=gen, vector_store=store, max_answer_tokens=max_answer_tokens), closables
    if system_name == "S5_graphrag":
        return GraphRAGSystem(embedder=emb, generator=gen, max_answer_tokens=max_answer_tokens), closables
    if system_name == "S6_hipporag_ppr":
        return HippoRAGPPRSystem(embedder=emb, generator=gen, max_answer_tokens=max_answer_tokens), closables
    if system_name == "S7_raptor_tree":
        return RAPTORTreeSystem(embedder=emb, generator=gen, max_answer_tokens=max_answer_tokens), closables

    raise ValueError(f"Unknown system name: {system_name}")


async def _run_single_system(args: argparse.Namespace) -> None:
    out_dir = Path(args.output_dir)
    raw_dir = out_dir / "raw_measurements"
    raw_dir.mkdir(parents=True, exist_ok=True)

    ds = load_clean_dataset(args.dataset, dataset_root=Path(args.dataset_root), split=args.split)
    if args.max_questions > 0:
        ds = type(ds)(
            dataset_key=ds.dataset_key,
            name=ds.name,
            language=ds.language,
            split=f"{ds.split}_head{args.max_questions}",
            documents=ds.documents,
            questions=ds.questions[: args.max_questions],
            acl_deny_cases=ds.acl_deny_cases,
            provenance=ds.provenance,
        )

    leak_report = run_anti_leakage_gate(
        ds,
        raw_source_lengths=ds.provenance.get("raw_source_lengths"),
        strict=True,
    )
    (out_dir / "anti_leakage_certificate.json").write_text(
        json.dumps(leak_report.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    system, closables = _build_system(
        args.system,
        llm_base_url=args.llm_base_url,
        llm_model=args.generator_model,
        embed_base_url=args.embed_base_url,
        embed_model=args.embed_model,
        rerank_model=args.rerank_model,
        qdrant_url=args.qdrant_url,
        database_url=args.database_url,
        max_answer_tokens=args.max_answer_tokens,
    )

    try:
        print(f"\n[Entrypoint] === RUN SYSTEM: {system.name} | {ds.dataset_key} ({len(ds.documents)} docs, {len(ds.questions)} Qs) ===", flush=True)
        ingest_stats: IngestStats = await system.ingest(ds)
        (raw_dir / f"{system.name}_ingest.json").write_text(
            json.dumps(ingest_stats.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(
            f"  [{system.name}] Ingested {ingest_stats.doc_count} docs ({ingest_stats.chunk_count} units) "
            f"in {ingest_stats.elapsed_seconds:.2f}s ({ingest_stats.docs_per_second:.1f} docs/s)",
            flush=True,
        )

        # Dummy warm-up queries (NEVER evaluation queries)
        for w_idx in range(args.warmup_queries):
            dummy_q = EvalQuestion(
                question_id=f"__warmup_{w_idx}",
                dataset_key=ds.dataset_key,
                question=_DUMMY_WARMUP_QUERIES[w_idx % len(_DUMMY_WARMUP_QUERIES)],
                gold_doc_ids=(),
            )
            await system.query(dummy_q, top_k=args.top_k)

        # Pass 1: Quality + Steady-State Latency
        pass1: list[QueryMeasurement] = []
        for idx, q in enumerate(ds.questions, start=1):
            m = await system.query(q, top_k=args.top_k)
            pass1.append(m)
            if idx % 10 == 0 or idx == len(ds.questions):
                print(
                    f"  [{system.name}] Pass 1: {idx}/{len(ds.questions)} {q.question_id} "
                    f"ret={m.retrieval_latency_ms:.0f}ms ttft={m.first_token_ms}ms e2e={m.latency_ms:.0f}ms err={m.error}",
                    flush=True,
                )
        _write_jsonl(raw_dir / f"{system.name}_pass1.jsonl", [m.to_dict() for m in pass1])

        # Pass 2..N: Rotated warm latency repeats
        repeats: list[QueryMeasurement] = []
        for rep in range(2, args.latency_repeats + 1):
            offset = (rep - 1) % max(1, len(ds.questions))
            rotated = list(ds.questions[offset:]) + list(ds.questions[:offset])
            for q in rotated:
                m_rep = await system.query(q, top_k=args.top_k)
                m_rep.meta["repeat_pass"] = rep
                repeats.append(m_rep)
            print(f"  [{system.name}] Latency repeat {rep}/{args.latency_repeats} complete.", flush=True)
        if repeats:
            _write_jsonl(raw_dir / f"{system.name}_repeats.jsonl", [m.to_dict() for m in repeats])
    finally:
        await system.close()
        for obj in closables:
            if hasattr(obj, "close"):
                await obj.close()


async def _finalize_and_judge(args: argparse.Namespace) -> None:
    out_dir = Path(args.output_dir)
    raw_dir = out_dir / "raw_measurements"
    ds = load_clean_dataset(args.dataset, dataset_root=Path(args.dataset_root), split=args.split)
    if args.max_questions > 0:
        ds = type(ds)(
            dataset_key=ds.dataset_key,
            name=ds.name,
            language=ds.language,
            split=f"{ds.split}_head{args.max_questions}",
            documents=ds.documents,
            questions=ds.questions[: args.max_questions],
            acl_deny_cases=ds.acl_deny_cases,
            provenance=ds.provenance,
        )

    leak_report = run_anti_leakage_gate(
        ds,
        raw_source_lengths=ds.provenance.get("raw_source_lengths"),
        strict=True,
    )
    sys_names = [s.strip() for s in args.systems.split(",") if s.strip()]
    q_by_id = {q.question_id: q for q in ds.questions}

    pass1_by_sys: dict[str, list[QueryMeasurement]] = {}
    repeats_by_sys: dict[str, list[QueryMeasurement]] = {}
    ingest_by_sys: dict[str, dict[str, Any]] = {}

    for sys_name in sys_names:
        ingest_path = raw_dir / f"{sys_name}_ingest.json"
        pass1_path = raw_dir / f"{sys_name}_pass1.jsonl"
        if not pass1_path.exists():
            raise FileNotFoundError(f"Missing pass1 measurements for system '{sys_name}': {pass1_path}")
        ingest_by_sys[sys_name] = json.loads(ingest_path.read_text(encoding="utf-8")) if ingest_path.exists() else {}
        pass1_by_sys[sys_name] = [QueryMeasurement(**r) for r in _load_jsonl(pass1_path)]
        repeats_by_sys[sys_name] = [QueryMeasurement(**r) for r in _load_jsonl(raw_dir / f"{sys_name}_repeats.jsonl")]

    # Deterministic IR, RAG, Latency & Bootstrap CIs
    system_summaries: dict[str, dict[str, Any]] = {}
    per_sys_metric_by_qid: dict[str, dict[str, dict[str, float | None]]] = {}

    for sys_name in sys_names:
        measurements = pass1_by_sys[sys_name]
        ir_rows_ans: list[dict[str, dict[str, float]]] = []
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
        audit_rows: list[dict[str, Any]] = []
        for m in measurements:
            q = q_by_id[m.question_id]
            rag_score = score_rag_measurement(q, m)
            rag_rows.append(rag_score)
            metric_maps["answer_citation_f1"][q.question_id] = rag_score["answer_citation_f1"]
            metric_maps["mandatory_points_coverage"][q.question_id] = rag_score["mandatory_points_coverage"]

            ir_mk = None
            if not q.should_abstain and q.gold_doc_ids:
                ir_mk = multi_k_ir_metrics(m.ranked_doc_ids, set(q.gold_doc_ids), DEFAULT_K_VALUES)
                ir_rows_ans.append(ir_mk)
                ir_by_tier.setdefault(q.tier, []).append(ir_mk)
                metric_maps["ndcg@5"][q.question_id] = ir_mk["@5"]["ndcg"]
                metric_maps["recall@5"][q.question_id] = ir_mk["@5"]["recall"]
                metric_maps["mrr@5"][q.question_id] = ir_mk["@5"]["mrr"]
                metric_maps["ndcg@10"][q.question_id] = ir_mk["@10"]["ndcg"]
                metric_maps["recall@10"][q.question_id] = ir_mk["@10"]["recall"]

            audit_rows.append(
                {
                    "question_id": q.question_id,
                    "tier": q.tier,
                    "gold_doc_ids": list(q.gold_doc_ids),
                    "ranked_doc_ids": m.ranked_doc_ids,
                    "answer_citations": m.answer_citations,
                    "ir": ir_mk,
                    "rag": rag_score,
                    "latency_ms": {"retrieval": m.retrieval_latency_ms, "ttft": m.first_token_ms, "e2e": m.latency_ms},
                    "tokens": {"prompt": m.prompt_tokens, "completion": m.completion_tokens, "embedding": m.embedding_tokens, "total": m.total_tokens},
                }
            )
        _write_jsonl(out_dir / f"audit_{sys_name}.jsonl", audit_rows)

        all_lat = measurements + repeats_by_sys[sys_name]
        per_sys_metric_by_qid[sys_name] = metric_maps
        system_summaries[sys_name] = {
            "system_name": sys_name,
            "ingest": ingest_by_sys[sys_name],
            "ir_metrics": aggregate_ir_metrics(ir_rows_ans, DEFAULT_K_VALUES),
            "ir_by_tier": {
                t: {"n": len(rows_t), "metrics": aggregate_ir_metrics(rows_t, DEFAULT_K_VALUES)}
                for t, rows_t in sorted(ir_by_tier.items())
            },
            "ci95": {
                "ndcg@5": bootstrap_ci([v for v in metric_maps["ndcg@5"].values() if v is not None]).to_dict(),
                "recall@5": bootstrap_ci([v for v in metric_maps["recall@5"].values() if v is not None]).to_dict(),
                "mrr@5": bootstrap_ci([v for v in metric_maps["mrr@5"].values() if v is not None]).to_dict(),
            },
            "rag_metrics": aggregate_rag_metrics(rag_rows),
            "latency_pass1": aggregate_latency_distributions(measurements, strict_invariants=True),
            "latency_combined": aggregate_latency_distributions(all_lat, strict_invariants=True),
            "tokens": {
                "avg_total_tokens_per_query": round(statistics.fmean(m.total_tokens for m in measurements), 1) if measurements else 0.0,
                "sum_prompt_tokens": sum(m.prompt_tokens for m in measurements),
                "sum_completion_tokens": sum(m.completion_tokens for m in measurements),
                "sum_embedding_tokens": sum(m.embedding_tokens for m in measurements),
                "sum_total_tokens": sum(m.total_tokens for m in measurements),
            },
            "judge": None,
        }

    # Optional Cross-Family Judge Phase
    pairwise_summary: list[dict[str, Any]] = []
    if args.enable_judge:
        judge = IndependentLLMJudge(
            model=args.judge_model,
            base_url=args.judge_base_url,
            api_key="EMPTY",
            generator_model=args.generator_model,
        )
        print(
            f"\n[Entrypoint] === PHASE B: INDEPENDENT JUDGE {judge.model} "
            f"(cross_family={judge.cross_family_independent}) ===",
            flush=True,
        )
        for sys_name in sys_names:
            verdicts = []
            for idx, m in enumerate(pass1_by_sys[sys_name], start=1):
                q = q_by_id[m.question_id]
                v = await judge.score_pointwise(q, m)
                verdicts.append(v)
                per_sys_metric_by_qid[sys_name]["faithfulness"][q.question_id] = v.faithfulness
                per_sys_metric_by_qid[sys_name]["relevance"][q.question_id] = v.relevance
                per_sys_metric_by_qid[sys_name]["correctness"][q.question_id] = v.correctness
                if idx % 15 == 0 or idx == len(pass1_by_sys[sys_name]):
                    print(f"  [Judge:{sys_name}] {idx}/{len(pass1_by_sys[sys_name])} status={v.status}", flush=True)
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

        # Blind Bidirectional Pairwise A/B comparing SAG profiles against strongest baseline S3_hybrid_rerank
        anchors: list[tuple[str, str]] = []
        if "SAG_full" in sys_names and "S3_hybrid_rerank" in sys_names:
            anchors.append(("SAG_full", "S3_hybrid_rerank"))
        if "SAG_graph_tree" in sys_names and "S3_hybrid_rerank" in sys_names:
            anchors.append(("SAG_graph_tree", "S3_hybrid_rerank"))
        if "SAG_full" in sys_names and "SAG_base" in sys_names:
            anchors.append(("SAG_full", "SAG_base"))

        for sys_a, sys_b in anchors:
            by_a = {m.question_id: m for m in pass1_by_sys[sys_a]}
            by_b = {m.question_id: m for m in pass1_by_sys[sys_b]}
            pws = []
            for q in ds.questions:
                if q.question_id in by_a and q.question_id in by_b:
                    pws.append(await judge.score_pairwise(q, by_a[q.question_id], by_b[q.question_id]))
            _write_jsonl(raw_dir / f"judge_pairwise_{sys_a}_vs_{sys_b}.jsonl", [v.to_dict() for v in pws])
            wins_a = sum(1 for v in pws if v.winner == "A")
            wins_b = sum(1 for v in pws if v.winner == "B")
            ties = sum(1 for v in pws if v.winner == "tie")
            inconsistent = sum(1 for v in pws if v.winner == "inconsistent_position_bias")
            errors = sum(1 for v in pws if v.winner == "error")
            decided = wins_a + wins_b + ties
            pairwise_summary.append(
                {
                    "system_a": sys_a,
                    "system_b": sys_b,
                    "judge_model": judge.model,
                    "total_pairs": len(pws),
                    "wins_a": wins_a,
                    "wins_b": wins_b,
                    "ties": ties,
                    "inconsistent_position_bias": inconsistent,
                    "errors": errors,
                    "win_rate_a_excluding_bias": round(wins_a / decided, 4) if decided > 0 else None,
                    "win_rate_b_excluding_bias": round(wins_b / decided, 4) if decided > 0 else None,
                    "position_bias_rate": round(inconsistent / len(pws), 4) if pws else 0.0,
                }
            )

    # Paired Bootstrap Statistical Significance
    sig_rows: list[dict[str, Any]] = []
    metrics_for_sig = ["ndcg@5", "recall@5", "mrr@5", "answer_citation_f1"]
    if args.enable_judge:
        metrics_for_sig.extend(["faithfulness", "correctness"])
    for i, sa in enumerate(sys_names):
        for sb in sys_names[i + 1 :]:
            for mname in metrics_for_sig:
                res = paired_bootstrap_test(
                    mname,
                    sa,
                    sb,
                    per_sys_metric_by_qid[sa].get(mname, {}),
                    per_sys_metric_by_qid[sb].get(mname, {}),
                )
                if res is not None:
                    sig_rows.append(res.to_dict())

    # External non-matched historical references (strictly separated into Appendix!)
    ext_refs: list[dict[str, Any]] = []
    if ds.dataset_key == "retrievalci_v0":
        ext_refs = [
            {"system": "Azure AI Search (Gemini embed)", "protocol": "Historical Mode A retrieve-only", "recall": 0.909, "precision": 0.678, "notes": "Different cloud/embedder/date; not comparable on latency"},
            {"system": "Vertex AI RAG Engine", "protocol": "Historical Mode A retrieve-only", "recall": 0.945, "precision": 0.547, "notes": "Different cloud/embedder/date; not comparable on latency"},
            {"system": "AWS Bedrock KB (Cohere embed)", "protocol": "Historical Mode A retrieve-only", "recall": 0.879, "precision": 0.701, "notes": "Different cloud/embedder/date; not comparable on latency"},
            {"system": "OpenAI File Search", "protocol": "Historical Mode A retrieve-only", "recall": 0.893, "precision": 0.534, "notes": "Different cloud/embedder/date; not comparable on latency"},
        ]

    sag_env_root = os.getenv("SAG_API_ROOT", "").strip()
    sag_repo_path: Path | None = None
    if sag_env_root:
        p = Path(sag_env_root).resolve()
        sag_repo_path = p.parents[2] if len(p.parents) > 2 else p

    if getattr(args, "hardware_from_manifest", ""):
        src_manifest = json.loads(Path(args.hardware_from_manifest).read_text(encoding="utf-8"))
        hw_dict = src_manifest["hardware"]
    else:
        hw = collect_hardware_spec(
            dataset_repo=Path(args.dataset_root),
            sag_repo=sag_repo_path,
            qdrant_mode="local_loopback_127.0.0.1:6333",
            postgres_mode="local_loopback_127.0.0.1:5432",
        )
        hw_dict = hw.to_dict()
    manifest = {
        "benchmark_version": "2.0.0",
        "dataset_key": ds.dataset_key,
        "dataset_name": ds.name,
        "language": ds.language,
        "split": ds.split,
        "corpus_documents": len(ds.documents),
        "questions_total": len(ds.questions),
        "corpus_sha256": ds.corpus_sha256,
        "questions_sha256": ds.questions_sha256,
        "anti_leakage_passed": leak_report.passed,
        "post_hoc_harness_filtering_applied": False,
        "flexible_k_used": False,
        "cache_replay_used": False,
        "top_k": args.top_k,
        "k_values": list(DEFAULT_K_VALUES),
        "warmup_queries": args.warmup_queries,
        "latency_repeats": args.latency_repeats,
        "systems_evaluated": sys_names,
        "models": {
            "embedder": args.embed_model,
            "reranker": args.rerank_model,
            "generator": args.generator_model,
            "judge": args.judge_model if args.enable_judge else "disabled",
        },
        "hardware": hw_dict,
        "finished_at": datetime.now(UTC).isoformat(),
    }

    full_report = {
        "manifest": manifest,
        "anti_leakage": leak_report.to_dict(),
        "systems": system_summaries,
        "pairwise_significance": sig_rows,
        "judge_pairwise": pairwise_summary,
        "external_references_non_matched": ext_refs,
    }

    (out_dir / "run_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "benchmark_report.json").write_text(json.dumps(full_report, ensure_ascii=False, indent=2), encoding="utf-8")

    with (out_dir / "pareto.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow([
            "system", "ndcg_at_5", "recall_at_5", "mrr_at_5", "precision_at_5_fixed",
            "citation_f1", "abstention_f1", "faithfulness_1_5", "correctness_1_5",
            "retrieval_p50_ms", "ttft_p50_ms", "e2e_p50_ms", "avg_tokens_per_query",
            "ingest_seconds", "ingest_docs_per_s", "ingest_llm_tokens", "peak_vram_gb",
        ])
        for sys_name in sys_names:
            s = system_summaries[sys_name]
            ir5 = s["ir_metrics"].get("@5", {})
            rag = s["rag_metrics"]
            jdg = s["judge"] or {}
            lat = s["latency_combined"]["all_successful"]
            ing = s["ingest"]
            writer.writerow([
                sys_name, ir5.get("ndcg"), ir5.get("recall"), ir5.get("mrr"), ir5.get("precision"),
                rag.get("answer_citation_f1"), rag.get("abstention_f1"),
                jdg.get("faithfulness_mean"), jdg.get("correctness_mean"),
                lat["retrieval_ms"].get("p50_ms"), lat["ttft_ms"].get("p50_ms"), lat["e2e_ms"].get("p50_ms"),
                s["tokens"]["avg_total_tokens_per_query"],
                ing.get("elapsed_seconds"), ing.get("docs_per_second"), ing.get("llm_tokens"), ing.get("peak_vram_gb"),
            ])

    scorecard = render_scorecard_markdown(full_report)
    (out_dir / "scorecard.md").write_text(scorecard, encoding="utf-8")
    print("\n" + scorecard, flush=True)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Clean Benchmark v2 In-Container Runner")
    p.add_argument("--mode", choices=["run-system", "finalize-and-judge"], required=True)
    p.add_argument("--dataset", default="retrievalci_v0")
    p.add_argument("--dataset-root", default=str(DATASET_ROOT))
    p.add_argument("--split", default="all")
    p.add_argument("--max-questions", type=int, default=0)
    p.add_argument("--system", default="S0_bm25")
    p.add_argument("--systems", default=",".join(ALL_SYSTEM_NAMES))
    p.add_argument("--output-dir", required=True)
    p.add_argument("--top-k", type=int, default=5)
    p.add_argument("--warmup-queries", type=int, default=3)
    p.add_argument("--latency-repeats", type=int, default=2)
    p.add_argument("--max-answer-tokens", type=int, default=512)
    p.add_argument("--llm-base-url", default="http://127.0.0.1:8001/v1")
    p.add_argument("--embed-base-url", default="http://127.0.0.1:8002/v1")
    p.add_argument("--judge-base-url", default="http://127.0.0.1:8001/v1")
    p.add_argument("--qdrant-url", default="http://127.0.0.1:6333")
    p.add_argument("--database-url", default="postgresql+asyncpg://sag:sag@127.0.0.1:5432/sag")
    p.add_argument("--generator-model", default="Qwen/Qwen2.5-7B-Instruct")
    p.add_argument("--embed-model", default="Qwen/Qwen3-Embedding-0.6B")
    p.add_argument("--rerank-model", default="BAAI/bge-reranker-v2-m3")
    p.add_argument("--judge-model", default="NousResearch/Hermes-3-Llama-3.1-8B")
    p.add_argument("--enable-judge", action="store_true")
    p.add_argument("--hardware-from-manifest", default="")
    return p


def main() -> None:
    args = build_parser().parse_args()
    if args.mode == "run-system":
        asyncio.run(_run_single_system(args))
    else:
        asyncio.run(_finalize_and_judge(args))


if __name__ == "__main__":
    main()
