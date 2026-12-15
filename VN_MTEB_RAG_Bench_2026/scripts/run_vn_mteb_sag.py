"""Run the complete local VN fixture using real SAG ingestion, workers and streamed Q&A.
This 130-document/50-query fixture is not the full public MTEB leaderboard.
"""
from __future__ import annotations
import asyncio
import argparse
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
    extended_evaluation,
    ir_metrics,
    validate_latency_row,
    validate_live_benchmark_manifest,
    verify_zero_corpus_gold_leakage,
)

BENCH_RUN = BenchmarkRun('vn_mteb', BENCH_ROOT, settings.database_url)
settings.database_url = BENCH_RUN.database_url


def _print_token_usage_summary(token_report: dict[str, Any], doc_count: int, q_count: int) -> None:
    print("\n" + "=" * 80)
    print("SAG VN-MTEB BENCHMARK TOKEN USAGE & COST SUMMARY")
    print("=" * 80)
    for label, key in (
        (f"Ingestion & Knowledge ({doc_count} files)", "ingestion_and_knowledge"),
        (f"Query & Answer Generation ({q_count} Qs)", "query_and_generation"),
        ("GRAND TOTAL", "grand_total"),
    ):
        section = token_report.get(key) or {}
        totals = section.get("totals") or {}
        print(
            f"{label:38s} | Total={int(totals.get('total_tokens', 0)):9,d} tok "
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


async def evaluate_vn_benchmark():
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-index", action="store_true")
    parser.add_argument("--enable-llm-judge", action="store_true", default=False)
    args = parser.parse_args()
    files = sorted((BENCH_ROOT / 'corpus').glob('*.md'))
    question_path = BENCH_ROOT / 'data/questions.jsonl'
    acl_path = BENCH_ROOT / 'data/acl_deny_cases.jsonl'
    deny_acl_cases = [
        json.loads(line)
        for line in acl_path.read_text(encoding='utf-8').splitlines()
        if line.strip()
    ] if acl_path.is_file() else []
    questions = [json.loads(line) for line in question_path.read_text(encoding='utf-8').splitlines() if line.strip()]
    runtime = SAGBenchmark(BENCH_RUN, SAG_ROOT, require_dense_graph=True)
    rows = []
    try:
        await BENCH_RUN.start(
            files,
            question_path,
            {
                'mode': 'real_sag_application',
                'dense_graph': True,
                'e2_enrichment': False,
                'acl_deny_cases_count': len(deny_acl_cases),
            },
        )
        leakage_audit = verify_zero_corpus_gold_leakage(files, list(questions) + list(deny_acl_cases))
        if not leakage_audit["corpus_clean_verified"]:
            raise RuntimeError(
                f"vn_mteb corpus leakage check failed: files_scanned={leakage_audit['files_scanned']}, "
                f"hits={leakage_audit['corpus_gold_leakage_hits']} ({leakage_audit['leaked_samples'][:5]})"
            )
        BENCH_RUN.manifest['acl_deny_cases_count'] = len(deny_acl_cases)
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
                measured = await runtime.ask(q['question'])
                measured['measurement_mode'] = 'LIVE'
                validate_latency_row({'question_id': q['question_id'], **measured}, strict=True)
                result = measured['response'] or {}
                q_token_usage = ((result.get('stats') or {}).get('token_usage')) if isinstance(result, dict) else None
                q_totals = (q_token_usage.get('totals') or {}) if isinstance(q_token_usage, dict) else {}
                q_tokens_used = int(q_totals.get('total_tokens', 0) or 0)
                ranked = list(dict.fromkeys(Path(runtime.documents[s['document_id']]).name for s in result.get('sections', [])))
                relevant = set(q['relevant_doc_ids'])
                rows.append({
                    **q,
                    **measured,
                    'retrieved_docs': ranked,
                    'token_usage': q_token_usage,
                    'metrics': {'5': ir_metrics(ranked, relevant, 5, flexible_k=False)},
                })
                await BENCH_RUN.checkpoint({'questions': rows, 'stage': 'qa'})
                print(
                    f'Asked {index}/{len(questions)} {q["question_id"]}: status={result.get("answer_status")} '
                    f'tokens={q_tokens_used} error={measured["error"]}',
                    flush=True,
                )
            if any(r['error'] for r in rows):
                raise RuntimeError('SAG Q&A produced execution errors; see checkpoint results')
            extended = await extended_evaluation(
                runtime,
                [{'id': q['question_id'], 'question': q['question']} for q in questions],
                {r['question_id']: r for r in rows},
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
            (BENCH_RUN.output_dir / 'quality_latency.json').write_text(json.dumps(extended, ensure_ascii=False, indent=2), encoding='utf-8')
            BENCH_RUN.manifest['quality_latency'] = extended
            token_report = await runtime.token_usage_report()
            token_report['questions'] = [
                {
                    'question_id': r['question_id'],
                    'subset': r.get('subset'),
                    'answer_status': ((r.get('response') or {}).get('answer_status')),
                    'token_usage': r.get('token_usage'),
                }
                for r in rows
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
            pipeline = await runtime.state()
            BENCH_RUN.manifest['live_executed_count'] = len(rows)
            BENCH_RUN.manifest['cached_reused_count'] = 0
            BENCH_RUN.manifest['measurement_mode'] = classify_cache_mode(len(rows), 0, len(rows))
            overall_ir5 = {m: statistics.fmean(r['metrics']['5'][m] for r in rows) for m in ('hit', 'recall', 'precision', 'mrr', 'map', 'ndcg')}
            four_axis = build_four_axis_scorecard(
                retrieval_metrics={
                    'granularity': 'document',
                    'hit_at_5': overall_ir5['hit'],
                    'recall_at_5': overall_ir5['recall'],
                    'precision_at_5': overall_ir5['precision'],
                    'mrr_at_5': overall_ir5['mrr'],
                    'map_at_5': overall_ir5['map'],
                    'ndcg_at_5': overall_ir5['ndcg'],
                },
                answer_quality=extended,
                citation_metrics={'must_not_cite_violations': None},
                acl_evaluation=extended['acl_security_evaluation'],
                measurement_mode=BENCH_RUN.manifest['measurement_mode'],
            )
            BENCH_RUN.manifest['four_axis_scorecard'] = four_axis
            report = {
                'protocol': {'name': 'real_sag_application', 'top_k': runtime.policy['top_k'],
                             'latency': 'first pass without explicit query prewarming; real HTTP including generation',
                             'public_leaderboard_comparable': False},
                'summary': {
                    'documents': len(files), 'questions': len(rows),
                    'retrieval': {'5': overall_ir5},
                    'answered': sum((r['response'] or {}).get('answer_status') == 'answered' and not r['error'] for r in rows),
                    'execution_errors': sum(bool(r['error']) for r in rows),
                    'retrieval_p50_ms': statistics.median(r['retrieval_latency_ms'] for r in rows if r['retrieval_latency_ms'] is not None),
                    'qa_p50_ms': statistics.median(r['latency_ms'] for r in rows),
                },
                'four_axis_scorecard': four_axis,
                'token_usage': BENCH_RUN.manifest['token_usage'],
                'questions': rows, 'pipeline': pipeline, 'quality_latency': extended,
                'subsets': {subset: {str(k): {m: statistics.fmean(r['metrics'][str(k)][m] for r in rows if r['subset']==subset)
                                           for m in ('hit','recall','precision','mrr','map','ndcg')} for k in (5,)}
                            for subset in sorted({r['subset'] for r in rows})},
            }
            (BENCH_RUN.output_dir / 'vn_mteb_sag_results.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            _print_token_usage_summary(token_report, len(files), len(rows))
            BENCH_RUN.manifest['pipeline_after_questions'] = pipeline
            gate_errors = validate_live_benchmark_manifest(
                BENCH_RUN.manifest,
                require_live_only=True,
                require_acl_deny=bool(deny_acl_cases),
                require_judge_scored=bool(args.enable_llm_judge),
                require_clean_corpus=True,
                require_no_posthoc_filtering=True,
            )
            BENCH_RUN.manifest['credibility_gate_errors'] = gate_errors
            if gate_errors:
                raise RuntimeError(f"[vn_mteb] Credibility gate failure: {'; '.join(gate_errors)}")
            await BENCH_RUN.complete(report, pipeline)
            print(json.dumps(report['summary'], ensure_ascii=False, indent=2), flush=True)
    except BaseException as error:
        await BENCH_RUN.fail(error)
        raise
    finally:
        await BENCH_RUN.close()


if __name__ == '__main__':
    asyncio.run(evaluate_vn_benchmark())
