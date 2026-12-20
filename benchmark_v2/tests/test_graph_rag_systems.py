"""Unit tests for S5_graphrag, S6_hipporag_ppr, S7_raptor_tree, and SAG_prod wiring."""

from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Sequence

from benchmark_v2.schemas import CleanDataset, CorpusDocument, EvalQuestion
from benchmark_v2.systems.base import EmbedResult, GenerationResult
from benchmark_v2.systems.graph_rag import (
    GraphRAGSystem,
    HippoRAGPPRSystem,
    RAPTORTreeSystem,
)
from benchmark_v2.systems.sag_adapter import SAG_PROFILES


class _KeywordEmbedder:
    """Deterministic bag-of-topics unit-vector embedder for offline tests."""

    model = "mock-embed"
    _TOPICS = (
        ("nova", "leave", "pto", "vacation", "hr"),
        ("aurora", "k8s", "kubernetes", "failover", "cluster", "sre"),
        ("mediflow", "hipaa", "clinic", "patient", "triage"),
        ("northstar", "checkout", "payment", "stripe", "refund"),
        ("quantum", "teleport", "mars", "nonexistent"),
    )

    async def embed_batch(self, texts: Sequence[str]) -> EmbedResult:
        vecs: list[list[float]] = []
        toks = 0
        for t in texts:
            low = (t or "").lower()
            toks += max(1, len(low.split()))
            raw = [
                float(sum(low.count(kw) for kw in topic)) + 0.05
                for topic in self._TOPICS
            ]
            norm = math.sqrt(sum(x * x for x in raw)) or 1.0
            vecs.append([x / norm for x in raw])
        return EmbedResult(vectors=vecs, tokens_used=toks)


class _MockGraphGenerator:
    """Deterministic generator supporting KG extraction, OpenIE, summaries, NER, and cited RAG answers."""

    model = "mock-gen"

    async def complete(
        self,
        messages: Sequence[dict[str, str]],
        *,
        max_tokens: int = 512,
        temperature: float = 0.0,
        json_mode: bool = False,
    ) -> GenerationResult:
        del max_tokens, temperature
        sys_msg = messages[0]["content"].lower()
        user_msg = messages[-1]["content"]
        low = user_msg.lower()

        if "knowledge graph extractor" in sys_msg:
            if "aurora" in low:
                payload = {
                    "entities": [
                        {"name": "Aurora Cluster", "type": "SYSTEM", "description": "Primary Kubernetes cluster"},
                        {"name": "Failover Runbook", "type": "DOC", "description": "RTO 15 minutes failover policy"},
                    ],
                    "relations": [
                        {"source": "Aurora Cluster", "target": "Failover Runbook", "description": "governed by", "weight": 5}
                    ],
                }
            elif "northstar" in low or "checkout" in low:
                payload = {
                    "entities": [
                        {"name": "Northstar Checkout", "type": "SYSTEM", "description": "Stripe payment gateway"},
                        {"name": "Refund Policy", "type": "POLICY", "description": "14-day refund window"},
                    ],
                    "relations": [
                        {"source": "Northstar Checkout", "target": "Refund Policy", "description": "enforces", "weight": 4}
                    ],
                }
            else:
                payload = {
                    "entities": [
                        {"name": "Nova HR", "type": "ORG", "description": "Annual leave policy"},
                        {"name": "PTO Balance", "type": "POLICY", "description": "18 days per year"},
                    ],
                    "relations": [
                        {"source": "Nova HR", "target": "PTO Balance", "description": "defines", "weight": 3}
                    ],
                }
            txt = json.dumps(payload)
            return GenerationResult(text=txt, first_token_ms=5.0, total_ms=5.0, prompt_tokens=60, completion_tokens=40, total_tokens=100)

        if "openie triples" in sys_msg:
            if "aurora" in low:
                payload = {"entities": ["Aurora Cluster", "Failover Runbook"], "triples": [["Aurora Cluster", "has_rto", "Failover Runbook"]]}
            elif "northstar" in low:
                payload = {"entities": ["Northstar Checkout", "Refund Policy"], "triples": [["Northstar Checkout", "uses", "Refund Policy"]]}
            else:
                payload = {"entities": ["Nova HR", "PTO Balance"], "triples": [["Nova HR", "grants", "PTO Balance"]]}
            txt = json.dumps(payload)
            return GenerationResult(text=txt, first_token_ms=4.0, total_ms=4.0, prompt_tokens=50, completion_tokens=30, total_tokens=80)

        if "extract the key named entities" in sys_msg:
            if "aurora" in low:
                ents = ["Aurora Cluster", "Failover Runbook"]
            elif "northstar" in low:
                ents = ["Northstar Checkout", "Refund Policy"]
            else:
                ents = ["Quantum Mars"]
            txt = json.dumps({"entities": ents})
            return GenerationResult(text=txt, first_token_ms=3.0, total_ms=3.0, prompt_tokens=20, completion_tokens=10, total_tokens=30)

        # Community or RAPTOR cluster summary
        txt = f"Summary of cluster content: {user_msg[:120]}"
        return GenerationResult(text=txt, first_token_ms=5.0, total_ms=5.0, prompt_tokens=80, completion_tokens=35, total_tokens=115)

    async def generate(
        self,
        messages: Sequence[dict[str, str]],
        *,
        max_tokens: int = 512,
        temperature: float = 0.0,
    ) -> GenerationResult:
        del max_tokens, temperature
        user_msg = messages[-1]["content"]
        low = user_msg.lower()
        if "mars" in low or "quantum" in low:
            txt = "REFUSE: The provided context does not contain information about Mars quantum teleportation."
        elif "aurora" in low and "[doc:doc_sre.md]" in user_msg:
            txt = "Aurora Cluster failover RTO is 15 minutes [doc:doc_sre.md]."
        elif "northstar" in low and "[doc:doc_pay.md]" in user_msg:
            txt = "Northstar Checkout allows 14-day refunds [doc:doc_pay.md]."
        else:
            txt = "Annual PTO is 18 days [doc:doc_hr.md]."
        return GenerationResult(text=txt, first_token_ms=8.0, total_ms=20.0, prompt_tokens=120, completion_tokens=25, total_tokens=145)


def _sample_dataset() -> CleanDataset:
    docs = [
        CorpusDocument("doc_sre.md", "Aurora Cluster SRE Failover", "# Failover Runbook\nAurora Cluster Kubernetes failover target RTO is 15 minutes across regions.", "mock/doc_sre.md"),
        CorpusDocument("doc_sre2.md", "Aurora Cluster Monitoring", "# Alerts\nAurora Cluster Kubernetes nodes emit heartbeat metrics for SRE failover drills.", "mock/doc_sre2.md"),
        CorpusDocument("doc_pay.md", "Northstar Checkout Payments", "# Refund Policy\nNorthstar Checkout Stripe payment gateway supports a 14-day refund window.", "mock/doc_pay.md"),
        CorpusDocument("doc_pay2.md", "Northstar Checkout Billing", "# Settlement\nNorthstar Checkout payment batches settle daily via Stripe.", "mock/doc_pay2.md"),
        CorpusDocument("doc_hr.md", "Nova HR Leave Policy", "# PTO Balance\nNova HR provides 18 days annual leave and vacation PTO per year.", "mock/doc_hr.md"),
        CorpusDocument("doc_hr2.md", "Nova HR Onboarding", "# Benefits\nNova HR vacation and leave requests require manager approval.", "mock/doc_hr2.md"),
        CorpusDocument("doc_med.md", "MediFlow Clinic Triage", "# HIPAA\nMediFlow outpatient clinic enforces HIPAA encryption for patient triage records.", "mock/doc_med.md"),
        CorpusDocument("doc_med2.md", "MediFlow Scheduling", "# Clinic\nMediFlow patient triage queues route urgent clinic appointments.", "mock/doc_med2.md"),
    ]
    qs = [
        EvalQuestion("q1", "mock_ds", "What is the Aurora Cluster failover RTO?", ("doc_sre.md",), tier="single_hop"),
        EvalQuestion("q2", "mock_ds", "What is the Northstar Checkout refund window?", ("doc_pay.md",), tier="single_hop"),
        EvalQuestion("q3", "mock_ds", "What is the Mars quantum teleportation SLA?", (), tier="unanswerable", unanswerable=True, expected_abstain=True),
    ]
    return CleanDataset(dataset_key="mock_ds", name="Mock", language="en", split="all", documents=docs, questions=qs)


def test_s5_graphrag_s6_hipporag_s7_raptor_end_to_end() -> None:
    ds = _sample_dataset()
    embedder = _KeywordEmbedder()
    generator = _MockGraphGenerator()

    async def _run_all() -> None:
        systems = [
            GraphRAGSystem(embedder=embedder, generator=generator, ingest_concurrency=4),
            HippoRAGPPRSystem(embedder=embedder, generator=generator, ingest_concurrency=4),
            RAPTORTreeSystem(embedder=embedder, generator=generator, ingest_concurrency=4, max_cluster_size=4),
        ]
        for sys_obj in systems:
            ing = await sys_obj.ingest(ds)
            assert ing.doc_count == len(ds.documents)
            assert ing.embedding_tokens > 0
            assert ing.llm_tokens > 0, f"{sys_obj.name} must meter LLM tokens consumed during KG/tree ingest"

            m1 = await sys_obj.query(ds.questions[0], top_k=5)
            assert m1.error is None
            assert m1.refused is False
            assert "doc_sre.md" in m1.ranked_doc_ids[:3], f"{sys_obj.name} missed doc_sre.md: {m1.ranked_doc_ids}"
            assert "doc_sre.md" in m1.answer_citations
            assert m1.first_token_ms is not None
            assert 0.0 <= m1.retrieval_latency_ms <= m1.first_token_ms <= m1.latency_ms

            m3 = await sys_obj.query(ds.questions[2], top_k=5)
            assert m3.refused is True
            assert m3.answer_citations == []

            await sys_obj.close()

    asyncio.run(_run_all())


def test_sag_prod_profile_matches_production_config_defaults() -> None:
    p = SAG_PROFILES["SAG_prod"]
    assert p.knowledge_worker_enabled is True
    assert p.search_tree_route_min_docs == 0
    assert p.decision_provider == "disabled"
    assert p.use_adaptive_top_k is False
    assert p.conflict_resolution_job_enabled is False
