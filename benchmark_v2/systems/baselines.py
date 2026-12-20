"""Five controlled standard RAG baseline systems sharing identical hardware, models, and prompt.

Systems:
- S0_bm25          : Unicode-aware BM25 lexical retrieval + shared LLM generator
- S1_dense         : Dense embedding search (Qdrant / vector store) + shared LLM generator
- S2_hybrid_rrf    : BM25 + Dense Reciprocal Rank Fusion (k=60) + shared LLM generator
- S3_hybrid_rerank : Hybrid RRF top-20 -> Cross-Encoder Reranker -> top-K + shared LLM generator
- S4_vanilla_rag   : Naive fixed-size window chunking + Dense vector search + shared LLM generator
"""

from __future__ import annotations

import math
import re
import time
import unicodedata
from collections import Counter
from collections.abc import Callable, Sequence
from typing import Any

from benchmark_v2.metrics.ir import deduplicate_ranked_docs
from benchmark_v2.metrics.rag import parse_inline_doc_citations
from benchmark_v2.schemas import CleanDataset, CorpusDocument, EvalQuestion, IngestStats, QueryMeasurement
from benchmark_v2.systems.base import (
    RAG_SYSTEM_PROMPT,
    RAG_USER_TEMPLATE,
    Chunk,
    EmbedderClient,
    GeneratorClient,
    InMemoryVectorStore,
    RerankerClient,
    VectorStore,
    chunk_fixed_window,
    chunk_markdown_structured,
    detect_refusal,
    query_gpu_peak_vram_gb,
)

_TOKEN_RE = re.compile(r"[0-9a-zA-ZÀ-ỹ_./-]+")


def tokenize_multilingual(text: str) -> list[str]:
    """Deterministic EN + VI Unicode tokenizer preserving identifiers (e.g., DOC-PAY-001, a.b_c)."""
    norm = unicodedata.normalize("NFC", (text or "").lower())
    return _TOKEN_RE.findall(norm)


class _BM25Index:
    """Pure-Python Okapi BM25 index (k1=1.5, b=0.75) with deterministic tie-breaking."""

    def __init__(self, chunks: Sequence[Chunk], *, k1: float = 1.5, b: float = 0.75) -> None:
        self.chunks = list(chunks)
        self.k1 = k1
        self.b = b
        self._tfs: list[Counter[str]] = []
        self._doc_lens: list[int] = []
        df: Counter[str] = Counter()

        for ch in self.chunks:
            toks = tokenize_multilingual(ch.text)
            tf = Counter(toks)
            self._tfs.append(tf)
            self._doc_lens.append(len(toks))
            for term in tf:
                df[term] += 1

        n = max(1, len(self.chunks))
        self._avgdl = (sum(self._doc_lens) / n) if self._doc_lens else 1.0
        self._idf: dict[str, float] = {
            term: math.log(1.0 + (n - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    def search(self, query: str, limit: int) -> list[tuple[Chunk, float]]:
        q_terms = tokenize_multilingual(query)
        if not q_terms or not self.chunks:
            return []
        scored: list[tuple[float, int]] = []
        for idx, tf in enumerate(self._tfs):
            dl = self._doc_lens[idx]
            score = 0.0
            for term in q_terms:
                f = tf.get(term, 0)
                if f == 0:
                    continue
                idf = self._idf.get(term, 0.0)
                denom = f + self.k1 * (1.0 - self.b + self.b * (dl / self._avgdl))
                score += idf * (f * (self.k1 + 1.0)) / denom
            if score > 0.0:
                scored.append((score, idx))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [(self.chunks[idx], score) for score, idx in scored[:limit]]


def _build_chunks(
    documents: Sequence[CorpusDocument],
    chunker: Callable[[CorpusDocument], list[Chunk]],
) -> list[Chunk]:
    out: list[Chunk] = []
    for doc in documents:
        out.extend(chunker(doc))
    return out


async def _synthesize_rag_answer(
    generator: GeneratorClient,
    question: EvalQuestion,
    context_chunks: Sequence[Chunk],
    *,
    retrieval_ms: float,
    embedding_tokens: int,
    ranked_doc_ids: list[str],
    system_name: str,
    max_tokens: int = 512,
    extra_meta: dict[str, Any] | None = None,
) -> QueryMeasurement:
    if context_chunks:
        context_str = "\n\n".join(
            f"[doc:{ch.doc_id}]\n{ch.text}"
            for ch in context_chunks
        )
    else:
        context_str = "(No relevant passages retrieved.)"

    messages = [
        {"role": "system", "content": RAG_SYSTEM_PROMPT},
        {"role": "user", "content": RAG_USER_TEMPLATE.format(question=question.question, context=context_str)},
    ]
    gen = await generator.generate(messages, max_tokens=max_tokens, temperature=0.0)
    refused, refusal_reason = detect_refusal(gen.text)
    answer_citations = [] if refused else parse_inline_doc_citations(gen.text)

    first_token_ms = round(retrieval_ms + (gen.first_token_ms or gen.total_ms), 2)
    total_ms = round(retrieval_ms + gen.total_ms, 2)
    if first_token_ms > total_ms:
        first_token_ms = total_ms

    return QueryMeasurement(
        question_id=question.question_id,
        system_name=system_name,
        ranked_doc_ids=ranked_doc_ids,
        retrieved_chunks=[
            {"chunk_id": ch.chunk_id, "doc_id": ch.doc_id, "text": ch.text}
            for ch in context_chunks
        ],
        answer=gen.text,
        answer_citations=answer_citations,
        refused=refused,
        refusal_reason=refusal_reason,
        retrieval_latency_ms=round(retrieval_ms, 2),
        first_token_ms=first_token_ms,
        latency_ms=total_ms,
        prompt_tokens=gen.prompt_tokens,
        completion_tokens=gen.completion_tokens,
        embedding_tokens=embedding_tokens,
        total_tokens=gen.total_tokens + embedding_tokens,
        error=None,
        meta=extra_meta or {},
    )


class BM25RAGSystem:
    """S0: Pure lexical BM25 retrieval + shared LLM generator."""

    name = "S0_bm25"

    def __init__(self, *, generator: GeneratorClient, max_answer_tokens: int = 512) -> None:
        self._generator = generator
        self._max_answer_tokens = max_answer_tokens
        self._bm25: _BM25Index | None = None

    async def ingest(self, dataset: CleanDataset) -> IngestStats:
        t0 = time.perf_counter()
        chunks = _build_chunks(dataset.documents, chunk_markdown_structured)
        self._bm25 = _BM25Index(chunks)
        elapsed = max(1e-6, time.perf_counter() - t0)
        return IngestStats(
            system_name=self.name,
            dataset_key=dataset.dataset_key,
            doc_count=len(dataset.documents),
            chunk_count=len(chunks),
            elapsed_seconds=round(elapsed, 4),
            docs_per_second=round(len(dataset.documents) / elapsed, 2),
            embedding_tokens=0,
            llm_tokens=0,
            peak_vram_gb=query_gpu_peak_vram_gb(),
        )

    async def query(self, question: EvalQuestion, *, top_k: int = 5) -> QueryMeasurement:
        assert self._bm25 is not None, "Call ingest() before query()"
        t0 = time.perf_counter()
        hits = self._bm25.search(question.question, limit=max(top_k * 4, 25))
        retrieval_ms = (time.perf_counter() - t0) * 1000.0
        ranked_docs = deduplicate_ranked_docs([ch.doc_id for ch, _ in hits])[: max(top_k, 10)]
        context_chunks = [ch for ch, _ in hits[:top_k]]
        return await _synthesize_rag_answer(
            self._generator,
            question,
            context_chunks,
            retrieval_ms=retrieval_ms,
            embedding_tokens=0,
            ranked_doc_ids=ranked_docs,
            system_name=self.name,
            max_tokens=self._max_answer_tokens,
        )

    async def close(self) -> None:
        self._bm25 = None


class DenseRAGSystem:
    """S1: Dense vector search via local Qdrant (or in-memory store) + shared LLM generator."""

    name = "S1_dense"

    def __init__(
        self,
        *,
        embedder: EmbedderClient,
        generator: GeneratorClient,
        vector_store: VectorStore | None = None,
        chunker: Callable[[CorpusDocument], list[Chunk]] = chunk_markdown_structured,
        max_answer_tokens: int = 512,
    ) -> None:
        self._embedder = embedder
        self._generator = generator
        self._store: VectorStore = vector_store or InMemoryVectorStore()
        self._chunker = chunker
        self._max_answer_tokens = max_answer_tokens
        self._collection = ""

    async def ingest(self, dataset: CleanDataset) -> IngestStats:
        t0 = time.perf_counter()
        chunks = _build_chunks(dataset.documents, self._chunker)
        emb = await self._embedder.embed_batch([c.text for c in chunks])
        dim = len(emb.vectors[0]) if emb.vectors else 1
        self._collection = f"benchv2_{self.name.lower()}_{dataset.dataset_key}"
        await self._store.reset_collection(self._collection, dim)
        if chunks:
            await self._store.upsert(self._collection, chunks, emb.vectors)
        elapsed = max(1e-6, time.perf_counter() - t0)
        return IngestStats(
            system_name=self.name,
            dataset_key=dataset.dataset_key,
            doc_count=len(dataset.documents),
            chunk_count=len(chunks),
            elapsed_seconds=round(elapsed, 4),
            docs_per_second=round(len(dataset.documents) / elapsed, 2),
            embedding_tokens=emb.tokens_used,
            llm_tokens=0,
            peak_vram_gb=query_gpu_peak_vram_gb(),
        )

    async def query(self, question: EvalQuestion, *, top_k: int = 5) -> QueryMeasurement:
        t0 = time.perf_counter()
        q_emb = await self._embedder.embed_batch([question.question])
        hits = await self._store.search(self._collection, q_emb.vectors[0], limit=max(top_k * 4, 25))
        retrieval_ms = (time.perf_counter() - t0) * 1000.0
        ranked_docs = deduplicate_ranked_docs([ch.doc_id for ch, _ in hits])[: max(top_k, 10)]
        context_chunks = [ch for ch, _ in hits[:top_k]]
        return await _synthesize_rag_answer(
            self._generator,
            question,
            context_chunks,
            retrieval_ms=retrieval_ms,
            embedding_tokens=q_emb.tokens_used,
            ranked_doc_ids=ranked_docs,
            system_name=self.name,
            max_tokens=self._max_answer_tokens,
        )

    async def close(self) -> None:
        pass


class VanillaRAGSystem(DenseRAGSystem):
    """S4: Naive fixed-size window chunking + Dense vector search + shared LLM generator."""

    name = "S4_vanilla_rag"

    def __init__(
        self,
        *,
        embedder: EmbedderClient,
        generator: GeneratorClient,
        vector_store: VectorStore | None = None,
        max_answer_tokens: int = 512,
    ) -> None:
        super().__init__(
            embedder=embedder,
            generator=generator,
            vector_store=vector_store,
            chunker=chunk_fixed_window,
            max_answer_tokens=max_answer_tokens,
        )


class HybridRRFRAGSystem:
    """S2: BM25 + Dense Reciprocal Rank Fusion (k=60) + shared LLM generator."""

    name = "S2_hybrid_rrf"

    def __init__(
        self,
        *,
        embedder: EmbedderClient,
        generator: GeneratorClient,
        vector_store: VectorStore | None = None,
        rrf_k: int = 60,
        candidate_pool: int = 25,
        max_answer_tokens: int = 512,
    ) -> None:
        self._embedder = embedder
        self._generator = generator
        self._store: VectorStore = vector_store or InMemoryVectorStore()
        self._rrf_k = rrf_k
        self._candidate_pool = candidate_pool
        self._max_answer_tokens = max_answer_tokens
        self._bm25: _BM25Index | None = None
        self._collection = ""

    async def ingest(self, dataset: CleanDataset) -> IngestStats:
        t0 = time.perf_counter()
        chunks = _build_chunks(dataset.documents, chunk_markdown_structured)
        self._bm25 = _BM25Index(chunks)
        emb = await self._embedder.embed_batch([c.text for c in chunks])
        dim = len(emb.vectors[0]) if emb.vectors else 1
        self._collection = f"benchv2_{self.name.lower()}_{dataset.dataset_key}"
        await self._store.reset_collection(self._collection, dim)
        if chunks:
            await self._store.upsert(self._collection, chunks, emb.vectors)
        elapsed = max(1e-6, time.perf_counter() - t0)
        return IngestStats(
            system_name=self.name,
            dataset_key=dataset.dataset_key,
            doc_count=len(dataset.documents),
            chunk_count=len(chunks),
            elapsed_seconds=round(elapsed, 4),
            docs_per_second=round(len(dataset.documents) / elapsed, 2),
            embedding_tokens=emb.tokens_used,
            llm_tokens=0,
            peak_vram_gb=query_gpu_peak_vram_gb(),
        )

    def _fuse_rrf(
        self,
        dense_hits: Sequence[tuple[Chunk, float]],
        sparse_hits: Sequence[tuple[Chunk, float]],
    ) -> list[tuple[Chunk, float]]:
        scores: dict[str, float] = {}
        chunk_by_id: dict[str, Chunk] = {}
        for rank, (ch, _) in enumerate(dense_hits, start=1):
            chunk_by_id[ch.chunk_id] = ch
            scores[ch.chunk_id] = scores.get(ch.chunk_id, 0.0) + 1.0 / (self._rrf_k + rank)
        for rank, (ch, _) in enumerate(sparse_hits, start=1):
            chunk_by_id[ch.chunk_id] = ch
            scores[ch.chunk_id] = scores.get(ch.chunk_id, 0.0) + 1.0 / (self._rrf_k + rank)
        ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
        return [(chunk_by_id[cid], sc) for cid, sc in ordered]

    async def _retrieve_candidates(self, query_text: str) -> tuple[list[tuple[Chunk, float]], int]:
        assert self._bm25 is not None, "Call ingest() before query()"
        q_emb = await self._embedder.embed_batch([query_text])
        dense_hits = await self._store.search(self._collection, q_emb.vectors[0], limit=self._candidate_pool)
        sparse_hits = self._bm25.search(query_text, limit=self._candidate_pool)
        fused = self._fuse_rrf(dense_hits, sparse_hits)
        return fused, q_emb.tokens_used

    async def query(self, question: EvalQuestion, *, top_k: int = 5) -> QueryMeasurement:
        t0 = time.perf_counter()
        fused, emb_tok = await self._retrieve_candidates(question.question)
        retrieval_ms = (time.perf_counter() - t0) * 1000.0
        ranked_docs = deduplicate_ranked_docs([ch.doc_id for ch, _ in fused])[: max(top_k, 10)]
        context_chunks = [ch for ch, _ in fused[:top_k]]
        return await _synthesize_rag_answer(
            self._generator,
            question,
            context_chunks,
            retrieval_ms=retrieval_ms,
            embedding_tokens=emb_tok,
            ranked_doc_ids=ranked_docs,
            system_name=self.name,
            max_tokens=self._max_answer_tokens,
        )

    async def close(self) -> None:
        self._bm25 = None


class HybridRerankRAGSystem(HybridRRFRAGSystem):
    """S3: Hybrid RRF top-20 -> Cross-Encoder Reranker -> top-K + shared LLM generator."""

    name = "S3_hybrid_rerank"

    def __init__(
        self,
        *,
        embedder: EmbedderClient,
        reranker: RerankerClient,
        generator: GeneratorClient,
        vector_store: VectorStore | None = None,
        rrf_k: int = 60,
        candidate_pool: int = 25,
        rerank_pool: int = 20,
        max_answer_tokens: int = 512,
    ) -> None:
        super().__init__(
            embedder=embedder,
            generator=generator,
            vector_store=vector_store,
            rrf_k=rrf_k,
            candidate_pool=candidate_pool,
            max_answer_tokens=max_answer_tokens,
        )
        self._reranker = reranker
        self._rerank_pool = rerank_pool

    async def query(self, question: EvalQuestion, *, top_k: int = 5) -> QueryMeasurement:
        t0 = time.perf_counter()
        fused, emb_tok = await self._retrieve_candidates(question.question)
        pool = [ch for ch, _ in fused[: self._rerank_pool]]
        if pool:
            reranked_pairs = await self._reranker.rerank(
                question.question,
                [ch.text for ch in pool],
                top_n=len(pool),
            )
            reranked_chunks = [pool[idx] for idx, _ in reranked_pairs if 0 <= idx < len(pool)]
        else:
            reranked_chunks = []
        retrieval_ms = (time.perf_counter() - t0) * 1000.0
        ranked_docs = deduplicate_ranked_docs([ch.doc_id for ch in reranked_chunks])[: max(top_k, 10)]
        context_chunks = reranked_chunks[:top_k]
        return await _synthesize_rag_answer(
            self._generator,
            question,
            context_chunks,
            retrieval_ms=retrieval_ms,
            embedding_tokens=emb_tok,
            ranked_doc_ids=ranked_docs,
            system_name=self.name,
            max_tokens=self._max_answer_tokens,
            extra_meta={"reranker_model": self._reranker.model, "rerank_pool": len(pool)},
        )
