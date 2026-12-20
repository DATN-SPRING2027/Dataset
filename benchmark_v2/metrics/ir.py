"""Standard BEIR / MTEB Information Retrieval metrics (strict fixed-K, zero flexible-K distortion).

Rules enforced mathematically:
1. Order-preserving deduplication of ranked document IDs BEFORE top-K truncation.
2. Precision@K ALWAYS divides by fixed K (never by len(returned_docs)).
3. Multi-K reporting across K in (1, 3, 5, 10) with nDCG@K as primary ranking metric.
4. No custom invented composite score.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence

DEFAULT_K_VALUES: tuple[int, ...] = (1, 3, 5, 10)


def deduplicate_ranked_docs(ranked_doc_ids: Sequence[str]) -> list[str]:
    """Preserve rank order while removing duplicate document IDs (e.g., multiple chunks from 1 doc)."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in ranked_doc_ids:
        doc_id = str(raw or "").strip()
        if doc_id and doc_id not in seen:
            seen.add(doc_id)
            out.append(doc_id)
    return out


def ir_metrics_at_k(
    ranked_doc_ids: Sequence[str],
    relevant_doc_ids: set[str] | Sequence[str],
    k: int,
) -> dict[str, float]:
    """Compute strict fixed-K binary-relevance IR metrics at cutoff `k`."""
    if k <= 0:
        raise ValueError(f"k must be a positive integer, got {k}")

    rel_set = {str(d).strip() for d in relevant_doc_ids if str(d).strip()}
    deduped = deduplicate_ranked_docs(ranked_doc_ids)
    if not rel_set:
        return {
            "ndcg": 0.0,
            "recall": 0.0,
            "precision": 0.0,
            "mrr": 0.0,
            "map": 0.0,
            "hit": 0.0,
            "returned_docs": float(len(deduped)),
        }

    top_k = deduped[:k]
    hits = [1 if d in rel_set else 0 for d in top_k]
    num_hits = sum(hits)
    num_rel = len(rel_set)

    hit = 1.0 if num_hits > 0 else 0.0
    recall = num_hits / num_rel
    precision = num_hits / float(k)  # Strictly fixed-K denominator

    mrr = 0.0
    for rank, h in enumerate(hits, start=1):
        if h:
            mrr = 1.0 / rank
            break

    ap_sum = 0.0
    running_hits = 0
    for rank, h in enumerate(hits, start=1):
        if h:
            running_hits += 1
            ap_sum += running_hits / rank
    map_k = ap_sum / min(num_rel, k)

    dcg = sum((1.0 / math.log2(rank + 1)) for rank, h in enumerate(hits, start=1) if h)
    idcg = sum((1.0 / math.log2(rank + 1)) for rank in range(1, min(num_rel, k) + 1))
    ndcg = (dcg / idcg) if idcg > 0 else 0.0

    return {
        "ndcg": ndcg,
        "recall": recall,
        "precision": precision,
        "mrr": mrr,
        "map": map_k,
        "hit": hit,
        "returned_docs": float(len(deduped)),
    }


def multi_k_ir_metrics(
    ranked_doc_ids: Sequence[str],
    relevant_doc_ids: set[str] | Sequence[str],
    k_values: Sequence[int] = DEFAULT_K_VALUES,
) -> dict[str, dict[str, float]]:
    return {f"@{k}": ir_metrics_at_k(ranked_doc_ids, relevant_doc_ids, k) for k in k_values}


def aggregate_ir_metrics(
    per_query_multi_k: Sequence[dict[str, dict[str, float]]],
    k_values: Sequence[int] = DEFAULT_K_VALUES,
) -> dict[str, dict[str, float]]:
    """Macro-average IR metrics across all answerable queries with non-empty gold sets."""
    out: dict[str, dict[str, float]] = {}
    metric_keys = ("ndcg", "recall", "precision", "mrr", "map", "hit", "returned_docs")
    for k in k_values:
        k_label = f"@{k}"
        if not per_query_multi_k:
            out[k_label] = {m: 0.0 for m in metric_keys}
            continue
        out[k_label] = {
            m: round(statistics.fmean(row[k_label][m] for row in per_query_multi_k), 6)
            for m in metric_keys
        }
    return out
