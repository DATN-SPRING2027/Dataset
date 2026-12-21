"""Markdown Scorecard renderer strictly separating Same-Hardware Controlled vs External Reference tables."""

from __future__ import annotations

from typing import Any


def _pct(val: float | None) -> str:
    return f"{val * 100:.2f}%" if val is not None else "—"


def _num(val: float | None, digits: int = 2) -> str:
    return f"{val:.{digits}f}" if val is not None else "—"


def render_scorecard_markdown(report: dict[str, Any]) -> str:
    m = report["manifest"]
    hw = m.get("hardware") or {}
    models = m.get("models") or {}
    systems: dict[str, dict[str, Any]] = report["systems"]
    sys_order: list[str] = m["systems_evaluated"]

    lines: list[str] = [
        f"# Clean RAG & SAG Benchmark v2 — {m['dataset_name']}",
        "",
        "## 1. Provenance, Anti-Leakage Certificate & Pinned Hardware",
        f"- **Dataset Key**: `{m['dataset_key']}` (`split={m['split']}`, `{m['corpus_documents']}` docs, `{m['questions_total']}` questions)",
        f"- **Corpus SHA-256**: `{m['corpus_sha256'][:16]}...` | **Questions SHA-256**: `{m['questions_sha256'][:16]}...`",
        f"- **Integrity Gates**: `anti_leakage_passed={m['anti_leakage_passed']}` | `flexible_k_used={m['flexible_k_used']}` | `post_hoc_harness_filtering={m['post_hoc_harness_filtering_applied']}` | `cache_replay_used={m['cache_replay_used']}`",
        f"- **Hardware (Shared Single-Node)**: GPU=`{hw.get('gpu_name') or 'CPU-only'}` ({hw.get('gpu_vram_gb') or 'N/A'} GB VRAM) | CPU=`{hw.get('cpu_count')}` cores | RAM=`{hw.get('ram_gb') or 'N/A'}` GB | Qdrant=`{hw.get('qdrant_mode')}` | Postgres=`{hw.get('postgres_mode')}`",
        f"- **Shared Model Stack**: Embedder=`{models.get('embedder', 'N/A')}` | Reranker=`{models.get('reranker', 'N/A')}` | Generator=`{models.get('generator', 'N/A')}` (`temp=0.0`) | Judge=`{models.get('judge', 'disabled')}`",
        f"- **Protocol**: `top_k={m['top_k']}` | Warmup=`{m['warmup_queries']}` dummy queries | Latency Passes=`{m['latency_repeats']}`",
        "",
        "## 2. Same-Hardware Controlled Retrieval Scorecard (Strict Fixed-K BEIR/MTEB)",
        "",
        "| System | nDCG@5 (95% CI) | Recall@5 (95% CI) | MRR@5 | MAP@5 | P@5 (Fixed) | nDCG@10 | Recall@10 | Avg Ret. Docs |",
        "| :--- | :--- | :--- | --: | --: | --: | --: | --: | --: |",
    ]

    for name in sys_order:
        s = systems[name]
        ir5 = s["ir_metrics"].get("@5", {})
        ir10 = s["ir_metrics"].get("@10", {})
        ci_n = s["ci95"]["ndcg@5"]
        ci_r = s["ci95"]["recall@5"]
        lines.append(
            f"| `{name}` | "
            f"**{_pct(ir5.get('ndcg'))}** (`{ci_n['ci_low']*100:.1f}–{ci_n['ci_high']*100:.1f}%`) | "
            f"**{_pct(ir5.get('recall'))}** (`{ci_r['ci_low']*100:.1f}–{ci_r['ci_high']*100:.1f}%`) | "
            f"{_pct(ir5.get('mrr'))} | {_pct(ir5.get('map'))} | {_pct(ir5.get('precision'))} | "
            f"{_pct(ir10.get('ndcg'))} | {_pct(ir10.get('recall'))} | {_num(ir5.get('returned_docs'), 2)} |"
        )

    lines.extend(
        [
            "",
            "## 3. End-to-End RAG Quality, Grounding & Independent Judge (Same Hardware)",
            "",
            "| System | Cit. P | Cit. R | Cit. F1 | Mandatory Cov. (Ans-Only) | Abstention F1 | False Refusal | Must-Not-Cite Viol. | Faithfulness (1–5) | Relevance (1–5) | Correctness (1–5) |",
            "| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |",
        ]
    )

    for name in sys_order:
        s = systems[name]
        rag = s["rag_metrics"]
        jdg = s["judge"] or {}
        lines.append(
            f"| `{name}` | {_pct(rag['answer_citation_precision'])} | {_pct(rag['answer_citation_recall'])} | "
            f"{_pct(rag['answer_citation_f1'])} | {_pct(rag['mandatory_points_coverage'])} | "
            f"{_pct(rag['abstention_f1'])} | {_pct(rag['false_refusal_rate'])} | "
            f"{rag['must_not_cite_violations']} | {_num(jdg.get('faithfulness_mean'))} | "
            f"{_num(jdg.get('relevance_mean'))} | {_num(jdg.get('correctness_mean'))} |"
        )

    lines.extend(
        [
            "",
            "## 4. Hardware Performance & Efficiency (Single-Node Loopback)",
            "",
            "| System | Ingest (s) | Ingest docs/s | Ingest LLM Tok | Retrieval p50 / p95 (ms) | TTFT p50 / p95 (ms) | E2E p50 / p95 (ms) | Avg Tokens/Q | Peak VRAM (GB) | Errors |",
            "| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: |",
        ]
    )

    for name in sys_order:
        s = systems[name]
        ing = s["ingest"]
        lat = s["latency_combined"]["all_successful"]
        r_l, t_l, e_l = lat["retrieval_ms"], lat["ttft_ms"], lat["e2e_ms"]
        lines.append(
            f"| `{name}` | {_num(ing['elapsed_seconds'], 2)} | {_num(ing['docs_per_second'], 2)} | "
            f"{int(ing.get('llm_tokens') or 0):,} | "
            f"{_num(r_l['p50_ms'], 1)} / {_num(r_l['p95_ms'], 1)} | "
            f"{_num(t_l['p50_ms'], 1)} / {_num(t_l['p95_ms'], 1)} | "
            f"{_num(e_l['p50_ms'], 1)} / {_num(e_l['p95_ms'], 1)} | "
            f"{_num(s['tokens']['avg_total_tokens_per_query'], 1)} | "
            f"{_num(ing['peak_vram_gb'], 2)} | {s['rag_metrics']['errors']} |"
        )

    # Per-tier breakdown
    all_tiers = sorted({t for s in systems.values() for t in (s.get("ir_by_tier") or {})})
    if all_tiers:
        lines.extend(["", "## 5. Per-Tier Breakdown (nDCG@5 / Recall@5)", ""])
        header = "| System | " + " | ".join(f"{t} (nDCG@5 / R@5)" for t in all_tiers) + " |"
        sep = "| :--- | " + " | ".join("--:" for _ in all_tiers) + " |"
        lines.extend([header, sep])
        for name in sys_order:
            tmap = systems[name].get("ir_by_tier") or {}
            cells = []
            for t in all_tiers:
                trow = (tmap.get(t) or {}).get("metrics", {}).get("@5", {})
                cells.append(f"{_pct(trow.get('ndcg'))} / {_pct(trow.get('recall'))}" if trow else "—")
            lines.append(f"| `{name}` | " + " | ".join(cells) + " |")

    # Paired Bootstrap Statistical Significance (highlighting nDCG@5 and Recall@5)
    sig_rows = [
        r for r in (report.get("pairwise_significance") or [])
        if r["metric"] in {"ndcg@5", "recall@5"}
    ]
    if sig_rows:
        lines.extend(
            [
                "",
                "## 6. Paired Bootstrap Statistical Significance (95% CI, Two-Sided p-value)",
                "",
                "| Metric | System A vs System B | n | Mean A | Mean B | Delta (A - B) | 95% CI | p-value | Significant? |",
                "| :--- | :--- | --: | --: | --: | --: | :--- | --: | :-: |",
            ]
        )
        for r in sig_rows:
            sig_mark = "YES" if r["significant"] else "no"
            lines.append(
                f"| `{r['metric']}` | `{r['system_a']}` vs `{r['system_b']}` | {r['n']} | "
                f"{_pct(r['mean_a'])} | {_pct(r['mean_b'])} | {r['delta']*100:+.2f}% | "
                f"`[{r['ci_low']*100:+.2f}%, {r['ci_high']*100:+.2f}%]` | {r['p_value']:.4f} | **{sig_mark}** |"
            )

    # Blind Bidirectional Pairwise Judge Results
    pw_judge = report.get("judge_pairwise") or []
    if pw_judge:
        lines.extend(
            [
                "",
                "## 7. Blind Bidirectional Pairwise Judge (A/B + B/A Anti-Position-Bias)",
                "",
                "| Pair (A vs B) | Judge Model | Wins A | Wins B | Ties | Rejected (Pos-Bias) | Win Rate A (Decided) | Pos-Bias Rate |",
                "| :--- | :--- | --: | --: | --: | --: | --: | --: |",
            ]
        )
        for p in pw_judge:
            lines.append(
                f"| `{p['system_a']}` vs `{p['system_b']}` | `{p['judge_model']}` | "
                f"{p['wins_a']} | {p['wins_b']} | {p['ties']} | {p['inconsistent_position_bias']} | "
                f"{_pct(p['win_rate_a_excluding_bias'])} | {_pct(p['position_bias_rate'])} |"
            )

    # Strictly separated External Reference Appendix
    ext_refs = report.get("external_references_non_matched") or []
    if ext_refs:
        lines.extend(
            [
                "",
                "## 8. Appendix — External Historical References (NON-MATCHED Hardware/Protocol)",
                "",
                "> **Warning:** The figures below come from published/historical runs on different hardware, embedders, networks, or retrieval-only modes. They are NOT directly comparable to the Same-Hardware tables above.",
                "",
                "| Reference System | Source / Protocol | Reported Recall | Reported Precision | Notes |",
                "| :--- | :--- | --: | --: | :--- |",
            ]
        )
        for ref in ext_refs:
            lines.append(
                f"| `{ref.get('system', 'unknown')}` | {ref.get('protocol', 'historical')} | "
                f"{_pct(ref.get('recall'))} | {_pct(ref.get('precision'))} | {ref.get('notes', '')} |"
            )

    return "\n".join(lines) + "\n"
