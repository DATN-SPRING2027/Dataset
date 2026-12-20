"""Standardized IR, RAG, statistical significance, and independent LLM Judge metrics."""

from __future__ import annotations

from benchmark_v2.metrics.ir import DEFAULT_K_VALUES, aggregate_ir_metrics, ir_metrics_at_k, multi_k_ir_metrics
from benchmark_v2.metrics.judge import IndependentLLMJudge, PairwiseVerdict, PointwiseVerdict
from benchmark_v2.metrics.rag import (
    aggregate_latency_distributions,
    aggregate_rag_metrics,
    score_rag_measurement,
)
from benchmark_v2.metrics.stats import BootstrapCI, PairedSignificance, bootstrap_ci, paired_bootstrap_test

__all__ = [
    "BootstrapCI",
    "DEFAULT_K_VALUES",
    "IndependentLLMJudge",
    "PairedSignificance",
    "PairwiseVerdict",
    "PointwiseVerdict",
    "aggregate_ir_metrics",
    "aggregate_latency_distributions",
    "aggregate_rag_metrics",
    "bootstrap_ci",
    "ir_metrics_at_k",
    "multi_k_ir_metrics",
    "paired_bootstrap_test",
    "score_rag_measurement",
]
