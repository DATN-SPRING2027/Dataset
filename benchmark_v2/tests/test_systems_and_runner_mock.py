"""End-to-end local mock integration tests for Layer 3 baselines and Layer 5 runner/reporting."""

from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Sequence
from pathlib import Path

from benchmark_v2.data.loader import load_clean_dataset
from benchmark_v2.metrics.judge import IndependentLLMJudge
from benchmark_v2.runner import run_benchmark_suite
from benchmark_v2.systems.base import EmbedResult, GenerationResult, InMemoryVectorStore
from benchmark_v2.systems.baselines import (
    BM25RAGSystem,
    DenseRAGSystem,
    HybridRerankRAGSystem,
    HybridRRFRAGSystem,
    VanillaRAGSystem,
    tokenize_multilingual,
)


class _DeterministicHashEmbedder:
    """Deterministic bag-of-tokens hash embedder (128-dim) implementing EmbedderClient."""

    model = "mock-hash-embed-128"

    async def embed_batch(self, texts: Sequence[str]) -> EmbedResult:
        dim = 128
        vecs: list[list[float]] = []
        tokens = 0
        for text in texts:
            v = [0.0] * dim
            toks = tokenize_multilingual(text)
            tokens += len(toks)
            for tok in toks:
                v[hash(tok) % dim] += 1.0
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            vecs.append([x / norm for x in v])
        return EmbedResult(vectors=vecs, tokens_used=tokens)


class _DeterministicLexicalReranker:
    """Deterministic overlap reranker implementing RerankerClient."""

    model = "mock-cross-encoder"

    async def rerank(
        self,
        query: str,
        documents: Sequence[str],
        *,
        top_n: int | None = None,
    ) -> list[tuple[int, float]]:
        q_toks = set(tokenize_multilingual(query))
        scored = []
        for idx, doc in enumerate(documents):
            d_toks = set(tokenize_multilingual(doc))
            overlap = len(q_toks & d_toks) / max(1, len(q_toks))
            scored.append((idx, overlap))
        scored.sort(key=lambda item: (-item[1], item[0]))
        return scored[:top_n] if top_n is not None else scored


class _DeterministicMockGenerator:
    """Deterministic mock generator emitting inline [doc:...] citations or REFUSE."""

    model = "mock-qwen-generator"

    async def generate(
        self,
        messages: Sequence[dict[str, str]],
        *,
        max_tokens: int = 512,
        temperature: float = 0.0,
    ) -> GenerationResult:
        del max_tokens, temperature
        user_msg = messages[-1]["content"]
        if "blockchain network" in user_msg.lower() or "fp8 attention" in user_msg.lower():
            text = "REFUSE: The retrieved documents do not contain this information."
        else:
            # Cite the first [doc:...] present in context
            first_doc = ""
            for line in user_msg.splitlines():
                if line.startswith("[doc:") and line.endswith("]"):
                    first_doc = line
                    break
            text = f"Based on the retrieved policy {first_doc}, the documented specification applies."
        return GenerationResult(
            text=text,
            first_token_ms=4.0,
            total_ms=10.0,
            prompt_tokens=120,
            completion_tokens=20,
            total_tokens=140,
        )


def test_full_benchmark_v2_pipeline_runs_end_to_end_on_retrievalci_subset(tmp_path: Path) -> None:
    ds_full = load_clean_dataset("retrievalci_v0")
    # Slice 8 representative questions (5 single-hop, 1 multi-hop, 1 contradiction, 1 unanswerable) for fast CI test
    q_slice = [
        ds_full.questions[0],
        ds_full.questions[1],
        ds_full.questions[2],
        ds_full.questions[25],
        ds_full.questions[40],
        ds_full.questions[47],  # unanswerable
    ]
    ds_mini = type(ds_full)(
        dataset_key=ds_full.dataset_key,
        name=ds_full.name,
        language=ds_full.language,
        split="mini",
        documents=ds_full.documents,
        questions=q_slice,
    )

    embedder = _DeterministicHashEmbedder()
    reranker = _DeterministicLexicalReranker()
    generator = _DeterministicMockGenerator()
    store = InMemoryVectorStore()

    systems = [
        BM25RAGSystem(generator=generator),
        DenseRAGSystem(embedder=embedder, generator=generator, vector_store=store),
        HybridRRFRAGSystem(embedder=embedder, generator=generator, vector_store=store),
        HybridRerankRAGSystem(embedder=embedder, reranker=reranker, generator=generator, vector_store=store),
        VanillaRAGSystem(embedder=embedder, generator=generator, vector_store=store),
    ]

    async def _mock_judge(messages: list[dict[str, str]]) -> str:
        if "Option 1" in messages[-1]["content"]:
            return '{"winner": "tie", "reason": "Both options are equivalent."}'
        return "SCORE: 4\nRATIONALE: Grounded and relevant."

    judge = IndependentLLMJudge(
        model="mock-mistral-judge",
        generator_model=generator.model,
        complete_fn=_mock_judge,
    )

    out_dir = tmp_path / "run_out"
    report = asyncio.run(
        run_benchmark_suite(
            ds_mini,
            systems,
            output_dir=out_dir,
            top_k=5,
            warmup_queries=1,
            latency_repeats=2,
            judge=judge,
            pairwise_anchors=[("S3_hybrid_rerank", "S0_bm25")],
            models_config={
                "embedder": embedder.model,
                "reranker": reranker.model,
                "generator": generator.model,
                "judge": judge.model,
            },
        )
    )

    assert report["manifest"]["anti_leakage_passed"] is True
    assert report["manifest"]["flexible_k_used"] is False
    assert report["manifest"]["post_hoc_harness_filtering_applied"] is False
    assert len(report["systems"]) == 5

    # Verify strict artifacts persisted
    for fname in ("anti_leakage_certificate.json", "run_manifest.json", "benchmark_report.json", "scorecard.md", "pareto.csv"):
        assert (out_dir / fname).is_file(), f"Missing artifact {fname}"

    scorecard = (out_dir / "scorecard.md").read_text(encoding="utf-8")
    assert "Same-Hardware Controlled Retrieval Scorecard" in scorecard
    assert "S3_hybrid_rerank" in scorecard
    assert "Paired Bootstrap Statistical Significance" in scorecard
    assert "Blind Bidirectional Pairwise Judge" in scorecard

    # Verify strict fixed-K precision ceiling (no system can exceed 1.0 or violate latency invariants)
    for _sys_name, s_data in report["systems"].items():
        assert s_data["latency_pass1"]["invariant_violations"] == []
        assert s_data["latency_combined"]["invariant_violations"] == []
        assert 0.0 <= s_data["ir_metrics"]["@5"]["precision"] <= 1.0
        assert s_data["judge"]["cross_family_independent"] is True
        assert s_data["judge"]["faithfulness_blinded_to_reference"] is True

    # Verify JSON report is strictly serializable and valid
    parsed = json.loads((out_dir / "benchmark_report.json").read_text(encoding="utf-8"))
    assert parsed["manifest"]["dataset_key"] == "retrievalci_v0"
