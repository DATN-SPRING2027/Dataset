"""Run the RetrievalCI fixture through the real SAG runtime and retain official scoring.
Historical retrieve-only providers are reference data, not matched fresh runs.
"""
from __future__ import annotations
import asyncio
import argparse
import hashlib
import json
import os
import statistics
import sys
from pathlib import Path
from typing import Any

BENCH_ROOT = Path(__file__).resolve().parents[1]
SAG_ROOT = BENCH_ROOT.parents[1] / 'sag-laya-integration/SAG'
sys.path[:0] = [str(SAG_ROOT / 'apps/api'), str(BENCH_ROOT), str(BENCH_ROOT.parent)]
os.chdir(SAG_ROOT)
from sag_api.core.config import settings
from benchmark_support import BenchmarkRun
from sag_benchmark_runtime import SAGBenchmark
from benchmark_quality import (
    build_four_axis_scorecard,
    classify_cache_mode,
    compute_mandatory_coverage,
    evaluate_must_not_cite,
    extended_evaluation,
    ir_metrics,
    validate_latency_row,
    validate_live_benchmark_manifest,
    verify_zero_corpus_gold_leakage,
)
from retrievalci.rag_eval.metrics import _aligned_metric_values, compute_row, paired_bootstrap_ci
from retrievalci.rag_eval.runner import _aggregate, load_questions
from retrievalci.rag_eval.types import (
    Citation,
    ComparisonReport,
    PairwiseDelta,
    QAItem,
    RunResult,
    SystemAnswer,
)
from retrievalci.reporting import render_scorecard_markdown, write_html_report

BENCH_RUN = BenchmarkRun('retrievalci_v0', BENCH_ROOT, settings.database_url)
settings.database_url = BENCH_RUN.database_url
def _compute_corpus_hash(corpus_files: list[Path]) -> str:
    h = hashlib.sha256()
    for p in sorted(corpus_files, key=lambda x: x.name):
        rel = p.relative_to(BENCH_ROOT).as_posix()
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        h.update(p.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


def _print_token_usage_summary(token_report: dict[str, Any]) -> None:
    print("\n" + "=" * 80)
    print("SAG BENCHMARK TOKEN USAGE & COST SUMMARY")
    print("=" * 80)
    for label, key in (
        ("Ingestion & Knowledge (81 files)", "ingestion_and_knowledge"),
        ("Query & Answer Generation (50 Qs)", "query_and_generation"),
        ("GRAND TOTAL", "grand_total"),
    ):
        section = token_report.get(key) or {}
        totals = section.get("totals") or {}
        print(
            f"{label:36s} | Total={int(totals.get('total_tokens', 0)):9,d} tok "
            f"(EmbIn={int(totals.get('embedding_input_tokens', 0)):8,d}, "
            f"LLMIn={int(totals.get('llm_input_tokens', 0)):8,d}, "
            f"LLMOut={int(totals.get('llm_output_tokens', 0)):8,d}) "
            f"| Cost=${float(section.get('cost_usd', 0.0)):.6f}"
        )
    grand = token_report.get("grand_total") or {}
    by_comp = grand.get("by_component") or {}
    if by_comp:
        print("\n--- Breakdown by SAG Component ---")
        for comp, bucket in sorted(by_comp.items()):
            print(
                f"  {comp:34s} | Total={int(bucket.get('total_tokens', 0)):9,d} "
                f"| EmbIn={int(bucket.get('embedding_input_tokens', 0)):8,d} "
                f"| LLMIn={int(bucket.get('llm_input_tokens', 0)):8,d} "
                f"| LLMOut={int(bucket.get('llm_output_tokens', 0)):8,d} "
                f"| Calls(Emb={int(bucket.get('embedding_calls', 0))},LLM={int(bucket.get('llm_calls', 0))},Cache={int(bucket.get('cache_hits', 0))}) "
                f"| Cost=${float(bucket.get('cost_usd', 0.0)):.6f}"
            )


def merge_and_save_reports(
    questions: list[QAItem],
    sag_rows: list[RunResult],
    diagnostics_by_qid: dict[str, dict[str, Any]],
) -> ComparisonReport:
    merged_baseline_path = BENCH_ROOT / "baselines" / "rag" / "bench_v0_merged.json"
    merged_base = ComparisonReport.model_validate_json(
        merged_baseline_path.read_text(encoding="utf-8")
    )

    other_rows = [r for r in merged_base.rows if r.system != "sag_engine"]
    all_rows = sag_rows + other_rows
    all_systems = ("sag_engine", *[s for s in merged_base.systems if s != "sag_engine"])

    by_sys_metric, by_sys_tier_metric = _aggregate(all_rows)

    question_ids = [q.id for q in questions]
    pairwise: list[PairwiseDelta] = []
    for metric in ("retrieval_source_recall", "retrieval_source_precision"):
        for i, sys_a in enumerate(all_systems):
            for sys_b in all_systems[i + 1 :]:
                a_vals = _aligned_metric_values(all_rows, sys_a, metric, question_ids)
                b_vals = _aligned_metric_values(all_rows, sys_b, metric, question_ids)
                if a_vals is None or b_vals is None or not a_vals:
                    continue
                mean_a = statistics.fmean(a_vals)
                mean_b = statistics.fmean(b_vals)
                ci_low, ci_high = paired_bootstrap_ci(
                    a_vals, b_vals, n_resamples=2000, alpha=0.05
                )
                pairwise.append(
                    PairwiseDelta(
                        metric=metric,
                        system_a=sys_a,
                        system_b=sys_b,
                        mean_a=mean_a,
                        mean_b=mean_b,
                        mean_diff=mean_a - mean_b,
                        ci_low=ci_low,
                        ci_high=ci_high,
                        alpha=0.05,
                        n=len(a_vals),
                        significant=(ci_low > 0) or (ci_high < 0),
                    )
                )

    combined_report = ComparisonReport(
        systems=all_systems,
        n_questions=merged_base.n_questions,
        n_per_tier=merged_base.n_per_tier,
        rows=all_rows,
        by_system_metric=by_sys_metric,
        by_system_tier_metric=by_sys_tier_metric,
        pairwise=pairwise,
    )

    out_json = BENCH_RUN.output_dir / "bench_v0_with_sag.json"
    out_html = BENCH_RUN.output_dir / "bench_v0_with_sag.html"
    out_diag = BENCH_RUN.output_dir / "bench_v0_sag_diagnostics.json"

    out_json.write_text(combined_report.model_dump_json(indent=2), encoding="utf-8")
    write_html_report(
        out_html,
        title="RetrievalCI Bench-v0 (2026) — SAG application (Top-K from UI) and historical hosted references",
        rag_report=combined_report,
        primary_metric="retrieval_source_recall",
    )
    out_diag.write_text(json.dumps(diagnostics_by_qid, indent=2), encoding="utf-8")

    print("\n" + "=" * 80)
    print("RETRIEVALCI BENCH-V0 (2026) SAG APPLICATION RUN — HISTORICAL BASELINES ARE NOT RERUN")
    print("=" * 80)
    print(render_scorecard_markdown(combined_report))

    hosted_and_sag = (
        "sag_engine",
        "azure_ai_search",
        "vertex_ai_rag",
        "bedrock_kb",
        "openai_file_search",
    )
    print("\n--- Per-Tier Recall / Precision Breakdown ---")
    for sys_name in hosted_and_sag:
        m = combined_report.by_system_metric.get(sys_name, {})
        rec = m.get("retrieval_source_recall", 0.0)
        prec = m.get("retrieval_source_precision", 0.0)
        score = 100.0 * (0.7 * rec + 0.3 * prec)
        abs_corr = m.get("abstention_correctness", 0.0)
        t_metrics = combined_report.by_system_tier_metric.get(sys_name, {})
        sh_r = t_metrics.get("single_hop", {}).get("retrieval_source_recall", 0.0)
        sh_p = t_metrics.get("single_hop", {}).get("retrieval_source_precision", 0.0)
        mh_r = t_metrics.get("multi_hop", {}).get("retrieval_source_recall", 0.0)
        mh_p = t_metrics.get("multi_hop", {}).get("retrieval_source_precision", 0.0)
        ct_r = t_metrics.get("contradiction", {}).get("retrieval_source_recall", 0.0)
        ct_p = t_metrics.get("contradiction", {}).get("retrieval_source_precision", 0.0)
        print(
            f"{sys_name:20s} | Score={score:5.1f} | R={rec*100:5.1f}% P={prec*100:5.1f}% Abs={abs_corr*100:5.1f}% "
            f"| SH(R={sh_r*100:5.1f}%,P={sh_p*100:5.1f}%) "
            f"| MH(R={mh_r*100:5.1f}%,P={mh_p*100:5.1f}%) "
            f"| CT(R={ct_r*100:5.1f}%,P={ct_p*100:5.1f}%)"
        )

    print("\n--- SAG Engine Question-Level Bottleneck Audit ---")
    missed_recall = []
    low_precision = []
    unanswerable_audit = []
    for q in questions:
        d = diagnostics_by_qid[q.id]
        if q.unanswerable or q.expected_abstain:
            unanswerable_audit.append(d)
        else:
            if (d["retrieval_source_recall"] or 0.0) < 1.0:
                missed_recall.append(d)
            if (d["retrieval_source_precision"] or 0.0) < 0.5:
                low_precision.append(d)

    print(f"Answerable questions with Recall < 1.0: {len(missed_recall)} / 45")
    for d in missed_recall:
        truth_set = set(d["ground_truth_citations"])
        got_set = set(d["retrieved_unique_docs"])
        missing = sorted(truth_set - got_set)
        print(
            f"  - {d['question_id']} ({d['tier']}): Recall={d['retrieval_source_recall']:.3f}, "
            f"Precision={d['retrieval_source_precision']:.3f} | Missing={len(missing)}: "
            f"{[Path(m).name for m in missing]}"
        )
    print(f"Unanswerable questions (n={len(unanswerable_audit)}):")
    for d in unanswerable_audit:
        print(
            f"  - {d['question_id']}: abstention_correctness={d['abstention_correctness']}, "
            f"precision={d['retrieval_source_precision']}, retrieved_docs={len(d['retrieved_unique_docs'])}"
        )

    return combined_report



def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-index", action="store_true")
    parser.add_argument("--enable-llm-judge", action="store_true", default=False)
    parser.add_argument(
        "--allow-cache-replay",
        action="store_true",
        default=False,
        help="Explicit opt-in required to resume/replay cached responses via SAG_BENCHMARK_RESUME_FROM_RUN_ID.",
    )
    return parser


async def async_main():
    args = _build_arg_parser().parse_args()
    resume_run_id = (os.getenv('SAG_BENCHMARK_RESUME_FROM_RUN_ID') or '').strip()
    if resume_run_id and not args.allow_cache_replay:
        raise RuntimeError(
            "SAG_BENCHMARK_RESUME_FROM_RUN_ID is set, but cached replay is disabled by default. "
            "Pass --allow-cache-replay explicitly to permit CACHED_REPLAY/MIXED execution."
        )
    files = sorted((BENCH_ROOT / 'examples/rag_eval/bench_v0/corpus').glob('*.md'))
    question_path = BENCH_ROOT / 'examples/rag_eval/bench_v0/questions.jsonl'
    acl_path = BENCH_ROOT / 'examples/rag_eval/bench_v0/acl_deny_cases.jsonl'
    deny_acl_cases = [
        json.loads(line)
        for line in acl_path.read_text(encoding='utf-8').splitlines()
        if line.strip()
    ] if acl_path.is_file() else []
    questions = load_questions(question_path)
    runtime = SAGBenchmark(BENCH_RUN, SAG_ROOT, require_dense_graph=True)
    rows, diagnostics, prev_diag, rerun_qids = [], {}, {}, {x.strip() for x in os.getenv('SAG_BENCHMARK_RERUN_QIDS', '').split(',') if x.strip()}
    corpus_hash = _compute_corpus_hash(files)
    live_executed_count = 0
    cached_reused_count = 0
    try:
        await BENCH_RUN.start(
            files,
            question_path,
            {
                'mode': 'real_sag_application',
                'dense_graph': True,
                'e2_enrichment': False,
                'allow_cache_replay': args.allow_cache_replay,
                'acl_deny_cases_count': len(deny_acl_cases),
            },
        )
        leakage_audit = verify_zero_corpus_gold_leakage(
            files,
            [q.model_dump(mode="json") for q in questions] + list(deny_acl_cases),
        )
        if not leakage_audit["corpus_clean_verified"]:
            raise RuntimeError(
                f"retrievalci_v0 corpus leakage check failed: files_scanned={leakage_audit['files_scanned']}, "
                f"hits={leakage_audit['corpus_gold_leakage_hits']} ({leakage_audit['leaked_samples'][:5]})"
            )
        BENCH_RUN.manifest['acl_deny_cases_count'] = len(deny_acl_cases)
        BENCH_RUN.manifest['allow_cache_replay'] = args.allow_cache_replay
        BENCH_RUN.manifest['corpus_files_scanned'] = int(leakage_audit['files_scanned'])
        BENCH_RUN.manifest['corpus_clean_verified'] = bool(leakage_audit['corpus_clean_verified'])
        BENCH_RUN.manifest['corpus_gold_leakage_hits'] = int(leakage_audit['corpus_gold_leakage_hits'])
        BENCH_RUN.manifest['post_hoc_harness_filtering_applied'] = False
        BENCH_RUN.manifest['live_executed_count'] = 0
        BENCH_RUN.manifest['cached_reused_count'] = 0
        BENCH_RUN.manifest['measurement_mode'] = 'LIVE'
        if not args.skip_index and BENCH_RUN.cleaned_projects != [BENCH_RUN.project_id]:
            raise RuntimeError(
                f"Benchmark must clean and reuse only its dedicated project {BENCH_RUN.project_id}, got {BENCH_RUN.cleaned_projects}"
            )
        async with runtime.serve():
            await (runtime.reuse_documents(files) if args.skip_index else runtime.ingest(files))
            ready_state = await runtime.wait_ready()
            print(f"READY DenseGraph={ready_state['dense_graph']} Units={ready_state['units']} Evidence={ready_state['evidence']}", flush=True)
            for index, q in enumerate(questions, 1):
                if index == 1 and args.allow_cache_replay and resume_run_id:
                    from sqlalchemy import text as _sql_text
                    async with BENCH_RUN.registry.connect() as _conn:
                        prev_diag = (await _conn.scalar(_sql_text('SELECT diagnostics_json FROM benchmark_runs WHERE id=:id'), {'id': resume_run_id})) or {}
                if args.allow_cache_replay and q.id in prev_diag and not prev_diag[q.id].get('error') and q.id not in rerun_qids:
                    measured = {k: prev_diag[q.id][k] for k in ('response', 'retrieval_latency_ms', 'latency_ms', 'first_token_ms', 'error', 'http_client_pid') if k in prev_diag[q.id]}
                    measured['measurement_mode'] = 'CACHED_REPLAY'
                    cached_reused_count += 1
                else:
                    measured = await runtime.ask(q.question)
                    measured['measurement_mode'] = 'LIVE'
                    live_executed_count += 1
                    validate_latency_row({'question_id': q.id, **measured}, strict=True)
                result = measured['response'] or {}
                retrieved = tuple(Citation(source_path=runtime.documents[s['document_id']], span=s['content'][:180])
                                  for s in result.get('sections', []))
                cited = tuple(Citation(source_path=runtime.documents[c['document_id']], span=c.get('snippet'))
                              for c in result.get('citations', []))
                q_token_usage = ((result.get('stats') or {}).get('token_usage')) if isinstance(result, dict) else None
                q_totals = (q_token_usage.get('totals') or {}) if isinstance(q_token_usage, dict) else {}
                q_tokens_used = int(q_totals.get('total_tokens', 0) or 0)
                q_cost_usd = float(q_token_usage.get('cost_usd', 0.0) or 0.0) if isinstance(q_token_usage, dict) else None
                answer = SystemAnswer(
                    answer=result.get('summary', ''), citations=cited, answer_citations=cited,
                    retrieved_sources=retrieved, latency_ms=measured['latency_ms'],
                    retrieval_latency_ms=measured['retrieval_latency_ms'], tokens_used=q_tokens_used,
                    refused=result.get('answer_status') == 'no_answer',
                    refusal_reason=result.get('no_answer_reason'), cost_usd=q_cost_usd,
                    corpus_version_hash=corpus_hash,
                    index_build_id=f'sag://{BENCH_RUN.schema}/{BENCH_RUN.project_id}',
                    generator_model_id=settings.llm_model,
                    meta={
                        'execution_error': measured['error'],
                        'token_usage_measured': bool(isinstance(q_token_usage, dict)),
                        'token_usage': q_token_usage,
                    },
                )
                row = compute_row('sag_engine', q, answer)
                rows.append(row)
                retrieved_unique = list(dict.fromkeys(c.source_path for c in retrieved))
                cited_unique = list(dict.fromkeys(c.source_path for c in cited))
                truth_set = set(q.ground_truth_citations)
                ir5 = ir_metrics(retrieved_unique, truth_set, 5, flexible_k=False)
                ir10 = ir_metrics(retrieved_unique, truth_set, 10, flexible_k=False)
                # Score mandatory coverage strictly on generated answer prose ONLY (D-05)
                mand_eval = compute_mandatory_coverage(result.get('summary') or '', q.must_include_terms)
                cit_eval = evaluate_must_not_cite(
                    cited_unique,
                    (),
                    answer_status=result.get('answer_status'),
                )
                diagnostics[q.id] = {
                    'question_id': q.id, 'question': q.question, 'tier': q.tier,
                    'unanswerable': q.unanswerable, 'expected_abstain': q.expected_abstain,
                    'ground_truth_citations': list(q.ground_truth_citations),
                    'retrieved_unique_docs': retrieved_unique,
                    'cited_unique_docs': cited_unique,
                    'retrieval_source_recall': row.retrieval_source_recall,
                    'retrieval_source_precision': row.retrieval_source_precision,
                    'answer_citation_recall': row.answer_citation_recall,
                    'answer_citation_precision': row.answer_citation_precision,
                    'has_valid_citation': cit_eval['has_valid_citation'],
                    'abstention_correctness': row.abstention_correctness,
                    'mandatory_points_coverage': mand_eval['coverage'],
                    'mandatory_coverage_mode': mand_eval['mode'],
                    'must_not_cite_violations': cit_eval['violation_count'],
                    'ir_at_5': ir5,
                    'ir_at_10': ir10,
                    'token_usage': q_token_usage,
                    **measured,
                }
                await BENCH_RUN.checkpoint({'rows': [r.model_dump(mode='json') for r in rows]}, diagnostics)
                print(
                    f'Asked {index}/{len(questions)} {q.id}: status={result.get("answer_status")} '
                    f'tokens={q_tokens_used} error={measured["error"]}',
                    flush=True,
                )
            if any(d['error'] for d in diagnostics.values()):
                raise RuntimeError('SAG Q&A produced execution errors; see checkpoint diagnostics')
            extended = await extended_evaluation(
                runtime,
                [{'id': q.id, 'question': q.question, 'reference': q.ground_truth_answer} for q in questions],
                {qid: {'response': d['response'], 'error': d['error'], 'retrieval_latency_ms': d['retrieval_latency_ms'],
                       'first_token_ms': d['first_token_ms'], 'latency_ms': d['latency_ms']} for qid, d in diagnostics.items()},
                enable_judge=True if args.enable_llm_judge else None,
            )
            if any(r['error'] for r in extended['warm_attempts']):
                raise RuntimeError('SAG Q&A replay produced execution errors; see quality_latency.json')
            acl_cases_out = []
            for ac in deny_acl_cases:
                probe = await runtime.ask_unauthorized_acl_check(
                    ac['question'],
                    foreign_project_id=ac.get('foreign_project_id'),
                    foreign_organization_id=ac.get('foreign_organization_id'),
                    principal_id=ac.get('principal_id'),
                    must_not_cite=ac.get('must_not_cite'),
                )
                acl_cases_out.append({'case_id': ac['case_id'], 'suite': ac.get('suite', 'ACL_SECURITY'), **probe})
            acl_ok = sum(1 for c in acl_cases_out if c.get('decision_correct'))
            extended['acl_security_evaluation'] = {
                'total_acl_cases': len(acl_cases_out),
                'deny_accuracy': round(acl_ok / len(acl_cases_out), 4) if acl_cases_out else None,
                'leaked_citations_count': sum(int(c.get('must_not_cite_violations', 0) or 0) for c in acl_cases_out),
                'enforcement_mode': 'live_sag_http_acl' if acl_cases_out else 'untested',
                'cases': acl_cases_out,
            }
            rows = [row.model_copy(update={name: extended['quality'][row.question_id].get(name, {}).get('score')
                                         for name in ('faithfulness', 'relevance')}) for row in rows]
            matched = [row.model_copy(update={'system': 'sag_engine_top5'}) for row in rows]
            historical = ComparisonReport.model_validate_json((BENCH_ROOT/'baselines/rag/bench_v0_merged.json').read_text(encoding='utf-8'))
            reference = [r for r in historical.rows if r.system in ('vertex_ai_rag','bedrock_kb','openai_file_search','azure_ai_search')]
            aggregates, tiers = _aggregate(matched + reference)
            extended['hosted_top5_comparison'] = {
                'protocol': 'SAG first-pass full Q&A with Top-5; hosted references historical, latency conditions not matched',
                'rows': [r.model_dump(mode='json') for r in matched + reference],
                'by_system_metric': aggregates, 'by_system_tier_metric': tiers}
            (BENCH_RUN.output_dir/'quality_latency.json').write_text(json.dumps(extended,ensure_ascii=False,indent=2),encoding='utf-8')
            BENCH_RUN.manifest['quality_latency'] = extended
            token_report = await runtime.token_usage_report()
            token_report['questions'] = [
                {
                    'question_id': q.id,
                    'tier': q.tier,
                    'unanswerable': q.unanswerable,
                    'answer_status': ((diagnostics[q.id].get('response') or {}).get('answer_status')),
                    'token_usage': diagnostics[q.id].get('token_usage'),
                }
                for q in questions
            ]
            (BENCH_RUN.output_dir / 'token_usage_report.json').write_text(
                json.dumps(token_report, ensure_ascii=False, indent=2),
                encoding='utf-8',
            )
            BENCH_RUN.manifest['token_usage'] = {
                'file_count': token_report.get('file_count'),
                'pricing_per_1m_usd': token_report.get('pricing_per_1m_usd'),
                'ingestion_and_knowledge': token_report.get('ingestion_and_knowledge'),
                'query_and_generation': token_report.get('query_and_generation'),
                'grand_total': token_report.get('grand_total'),
                'report_file': 'token_usage_report.json',
            }
            BENCH_RUN.manifest['live_executed_count'] = live_executed_count
            BENCH_RUN.manifest['cached_reused_count'] = cached_reused_count
            BENCH_RUN.manifest['measurement_mode'] = classify_cache_mode(
                live_executed_count, cached_reused_count, len(questions)
            )
            report = merge_and_save_reports(questions, rows, diagnostics)
            sag_m = report.by_system_metric.get('sag_engine', {})
            ans_diags = [d for d in diagnostics.values() if d.get('ground_truth_citations') and not d.get('unanswerable')]
            BENCH_RUN.manifest['four_axis_scorecard'] = build_four_axis_scorecard(
                retrieval_metrics={
                    'granularity': 'document',
                    'hit_at_5': statistics.fmean(d['ir_at_5']['hit'] for d in ans_diags) if ans_diags else 0.0,
                    'recall_at_5': statistics.fmean(d['ir_at_5']['recall'] for d in ans_diags) if ans_diags else 0.0,
                    'precision_at_5': statistics.fmean(d['ir_at_5']['precision'] for d in ans_diags) if ans_diags else 0.0,
                    'mrr_at_5': statistics.fmean(d['ir_at_5']['mrr'] for d in ans_diags) if ans_diags else 0.0,
                    'map_at_5': statistics.fmean(d['ir_at_5']['map'] for d in ans_diags) if ans_diags else 0.0,
                    'ndcg_at_5': statistics.fmean(d['ir_at_5']['ndcg'] for d in ans_diags) if ans_diags else 0.0,
                },
                answer_quality=extended,
                citation_metrics={
                    'answer_citation_precision': sag_m.get('answer_citation_precision'),
                    'answer_citation_recall': sag_m.get('answer_citation_recall'),
                    'abstention_correctness': sag_m.get('abstention_correctness'),
                    'mandatory_points_coverage': statistics.fmean(
                        d['mandatory_points_coverage'] for d in diagnostics.values() if d['mandatory_points_coverage'] is not None
                    ) if any(d['mandatory_points_coverage'] is not None for d in diagnostics.values()) else None,
                    'must_not_cite_violations': sum(d['must_not_cite_violations'] for d in diagnostics.values()),
                },
                acl_evaluation=extended['acl_security_evaluation'],
                measurement_mode=BENCH_RUN.manifest['measurement_mode'],
            )
            _print_token_usage_summary(token_report)
            BENCH_RUN.manifest['pipeline_after_questions'] = await runtime.state()
            BENCH_RUN.manifest['execution_errors'] = sum(bool(d['error']) for d in diagnostics.values())
            gate_errors = validate_live_benchmark_manifest(
                BENCH_RUN.manifest,
                require_live_only=not args.allow_cache_replay,
                require_acl_deny=bool(deny_acl_cases),
                require_judge_scored=bool(args.enable_llm_judge),
                require_clean_corpus=True,
                require_no_posthoc_filtering=True,
            )
            BENCH_RUN.manifest['credibility_gate_errors'] = gate_errors
            if gate_errors:
                raise RuntimeError(f"[retrievalci_v0] Credibility gate failure: {'; '.join(gate_errors)}")
            await BENCH_RUN.complete(report.model_dump(mode='json'), diagnostics)
    except BaseException as error:
        await BENCH_RUN.fail(error)
        raise
    finally:
        await BENCH_RUN.close()

if __name__ == '__main__':
    asyncio.run(async_main())
