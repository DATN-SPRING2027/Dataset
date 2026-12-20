"""Same-hardware Graph & Hierarchical Tree RAG reference systems.

Implemented faithfully against published architectures using the EXACT SAME hardware,
embedder (`Qwen3-Embedding-0.6B`), generator (`Qwen2.5-7B-Instruct`), structured chunker,
citation format (`[doc:<doc_id>]`), and refusal contract (`REFUSE:`) as S0..S4 and SAG:

- S5_graphrag     : Microsoft GraphRAG Local Search style (Edge et al., 2024)
                    LLM Entity-Relation KG -> Leiden Communities -> LLM Community Summaries
                    -> Local entity/community/chunk hybrid retrieval.
- S6_hipporag_ppr : HippoRAG 2 style (Gutiérrez et al., 2024/2025)
                    LLM OpenIE KG + Synonymy Edges (cosine >= 0.80) + Entity-Passage Graph
                    -> Online query entity linking + Personalized PageRank (damping=0.5).
- S7_raptor_tree  : RAPTOR style (Sarthi et al., 2024)
                    Recursive semantic clustering + LLM abstractive cluster summaries
                    -> Collapsed-Tree vector retrieval across leaves and summary levels.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
import unicodedata
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from benchmark_v2.metrics.ir import deduplicate_ranked_docs
from benchmark_v2.metrics.rag import parse_inline_doc_citations
from benchmark_v2.schemas import CleanDataset, EvalQuestion, IngestStats, QueryMeasurement
from benchmark_v2.systems.base import (
    RAG_SYSTEM_PROMPT,
    RAG_USER_TEMPLATE,
    Chunk,
    EmbedderClient,
    GenerationResult,
    GeneratorClient,
    chunk_markdown_structured,
    detect_refusal,
    query_gpu_peak_vram_gb,
)
from benchmark_v2.systems.baselines import _build_chunks, _synthesize_rag_answer

_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)
_CAP_ENTITY_RE = re.compile(r"\b(?:[A-ZÀ-Ỹ][a-zà-ỹ0-9_-]{2,}(?:\s+[A-ZÀ-Ỹ][a-zà-ỹ0-9_-]{2,}){0,3}|[A-Z]{2,}-[0-9A-Z-]+)\b")


def _norm_key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", (text or "").strip().lower()).split())


def _normalize_vec(vec: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(float(x) * float(x) for x in vec))
    if norm <= 1e-12:
        return [0.0 for _ in vec]
    return [float(x) / norm for x in vec]


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    fn = getattr(math, "sumprod", None)
    if fn is not None:
        return float(fn(a, b))
    return float(sum(x * y for x, y in zip(a, b, strict=False)))


def _parse_json_dict(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    m = _CODE_FENCE_RE.search(text)
    if m:
        try:
            obj = json.loads(m.group(1))
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(text[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
    return None


def _fallback_entities(text: str, *, limit: int = 8) -> list[str]:
    seen: dict[str, str] = {}
    for m in _CAP_ENTITY_RE.findall(text or ""):
        k = _norm_key(m)
        if len(k) >= 3 and k not in seen:
            seen[k] = m.strip()
        if len(seen) >= limit:
            break
    return list(seen.values())


def _group_chunks_into_windows(
    chunks: Sequence[Chunk],
    *,
    max_chars: int = 2400,
) -> list[tuple[str, str, list[int]]]:
    """Group adjacent chunks of the same document into ~600-token extraction windows."""
    windows: list[tuple[str, str, list[int]]] = []
    cur_doc = ""
    cur_parts: list[str] = []
    cur_idxs: list[int] = []
    cur_len = 0

    def _flush() -> None:
        nonlocal cur_doc, cur_parts, cur_idxs, cur_len
        if cur_idxs:
            windows.append((cur_doc, "\n\n".join(cur_parts), list(cur_idxs)))
        cur_doc = ""
        cur_parts = []
        cur_idxs = []
        cur_len = 0

    for idx, ch in enumerate(chunks):
        txt = ch.text.strip()
        if not txt:
            continue
        if cur_doc and (ch.doc_id != cur_doc or cur_len + len(txt) > max_chars):
            _flush()
        cur_doc = ch.doc_id
        cur_parts.append(txt[:max_chars])
        cur_idxs.append(idx)
        cur_len += len(txt) + 2
    _flush()
    return windows


async def _llm_complete(
    generator: GeneratorClient,
    messages: Sequence[dict[str, str]],
    *,
    max_tokens: int = 384,
    json_mode: bool = False,
) -> GenerationResult:
    complete_fn = getattr(generator, "complete", None)
    if callable(complete_fn):
        return await complete_fn(messages, max_tokens=max_tokens, temperature=0.0, json_mode=json_mode)
    return await generator.generate(messages, max_tokens=max_tokens, temperature=0.0)


def _top_k_cosine(query_vec: Sequence[float], matrix: Sequence[Sequence[float]], k: int) -> list[tuple[int, float]]:
    if not matrix or k <= 0:
        return []
    try:
        import numpy as np  # type: ignore[import-not-found]

        q = np.asarray(query_vec, dtype=np.float32)
        m = np.asarray(matrix, dtype=np.float32)
        sims = m @ q
        top_n = min(k, len(sims))
        if top_n < len(sims):
            idxs = np.argpartition(sims, -top_n)[-top_n:]
            idxs = idxs[np.argsort(sims[idxs])[::-1]]
        else:
            idxs = np.argsort(sims)[::-1]
        return [(int(i), float(sims[int(i)])) for i in idxs]
    except Exception:
        scored = [(idx, _dot(query_vec, vec)) for idx, vec in enumerate(matrix)]
        scored.sort(key=lambda item: (-item[1], item[0]))
        return scored[:k]


def _pairwise_knn_edges(
    vectors: Sequence[Sequence[float]],
    *,
    min_cosine: float,
    top_k_per_node: int,
) -> list[tuple[int, int, float]]:
    """Compute symmetric kNN cosine edges using fast numpy matmul (or pure-Python fallback)."""
    n = len(vectors)
    if n < 2:
        return []
    edges_map: dict[tuple[int, int], float] = {}
    try:
        import numpy as np  # type: ignore[import-not-found]

        mat = np.asarray(vectors, dtype=np.float32)
        sim_mat = mat @ mat.T
        np.fill_diagonal(sim_mat, -1.0)
        k = min(top_k_per_node, n - 1)
        for i in range(n):
            row = sim_mat[i]
            if k < n - 1:
                cand = np.argpartition(row, -k)[-k:]
            else:
                cand = np.arange(n)
            for j_raw in cand:
                j = int(j_raw)
                if j == i:
                    continue
                s = float(row[j])
                if s >= min_cosine:
                    a, b = (i, j) if i < j else (j, i)
                    if s > edges_map.get((a, b), 0.0):
                        edges_map[(a, b)] = s
    except Exception:
        for i in range(n):
            scored = []
            for j in range(n):
                if i == j:
                    continue
                s = _dot(vectors[i], vectors[j])
                if s >= min_cosine:
                    scored.append((j, s))
            scored.sort(key=lambda item: (-item[1], item[0]))
            for j, s in scored[:top_k_per_node]:
                a, b = (i, j) if i < j else (j, i)
                if s > edges_map.get((a, b), 0.0):
                    edges_map[(a, b)] = s
    return [(a, b, w) for (a, b), w in sorted(edges_map.items())]


def _leiden_communities(
    n_vertices: int,
    edges: Sequence[tuple[int, int, float]],
    *,
    resolution: float = 1.0,
    use_cpm: bool = False,
) -> list[list[int]]:
    """Deterministic Leiden community detection using igraph + leidenalg."""
    if n_vertices == 0:
        return []
    if n_vertices == 1:
        return [[0]]
    import igraph as ig  # type: ignore[import-not-found]
    import leidenalg  # type: ignore[import-not-found]

    g = ig.Graph(n=n_vertices, edges=[(u, v) for u, v, _ in edges], directed=False)
    weights = [max(1e-6, float(w)) for _, _, w in edges] if edges else None
    part_cls = leidenalg.CPMVertexPartition if use_cpm else leidenalg.RBConfigurationVertexPartition
    partition = leidenalg.find_partition(
        g,
        part_cls,
        weights=weights,
        resolution_parameter=resolution,
        seed=42,
        n_iterations=-1,
    )
    return [sorted(int(v) for v in comm) for comm in partition if comm]


# ===========================================================================
# S5_graphrag: Microsoft GraphRAG Local Search (Edge et al., 2024)
# ===========================================================================
_GRAPHRAG_EXTRACT_SYSTEM = (
    "You are a knowledge graph extractor for bilingual (English/Vietnamese) enterprise documents. "
    "Extract key named entities (people, teams, systems, policies, metrics, documents, products, locations) "
    "and explicit relationships between them from the passage. "
    "Respond ONLY with valid JSON: "
    '{"entities": [{"name": "...", "type": "...", "description": "concise factual phrase (<=12 words)"}], '
    '"relations": [{"source": "entity_a", "target": "entity_b", "description": "short relation (<=10 words)", "weight": 1}]}. '
    "Limit to at most 6 key entities and 6 key relations. Never invent facts outside the passage."
)

_GRAPHRAG_COMM_SUMMARY_SYSTEM = (
    "You are summarizing a knowledge-graph community of related enterprise entities and relationships. "
    "Write a concise, factual 3-5 sentence community report covering the main entities, policies, "
    "technical mechanisms, and relationships. Preserve exact IDs, numbers, and names. "
    "Write in the same language as the input entities."
)


@dataclass
class _GraphEntity:
    key: str
    name: str
    entity_type: str = "CONCEPT"
    descriptions: list[str] = field(default_factory=list)
    chunk_indices: set[int] = field(default_factory=set)
    community_id: int = -1


class GraphRAGSystem:
    """S5_graphrag: Entity-Relation KG + Leiden Community Reports + Local Search."""

    name = "S5_graphrag"

    def __init__(
        self,
        *,
        embedder: EmbedderClient,
        generator: GeneratorClient,
        max_answer_tokens: int = 512,
        ingest_concurrency: int = 16,
    ) -> None:
        self._embedder = embedder
        self._generator = generator
        self._max_answer_tokens = max_answer_tokens
        self._ingest_concurrency = max(1, ingest_concurrency)

        self._chunks: list[Chunk] = []
        self._chunk_vecs: list[list[float]] = []
        self._chunk_ent_counts: list[int] = []
        self._entities: list[_GraphEntity] = []
        self._entity_vecs: list[list[float]] = []
        self._entity_adj: dict[int, list[tuple[int, float, str]]] = defaultdict(list)
        self._comm_summaries: list[str] = []
        self._comm_vecs: list[list[float]] = []
        self._comm_chunks: list[set[int]] = []
        self._comm_entities: list[list[int]] = []

    async def ingest(self, dataset: CleanDataset) -> IngestStats:
        t0 = time.perf_counter()
        self._chunks = _build_chunks(dataset.documents, chunk_markdown_structured)
        windows = _group_chunks_into_windows(self._chunks, max_chars=3600)

        sem = asyncio.Semaphore(self._ingest_concurrency)
        llm_tokens = 0
        fallback_windows = 0

        async def _extract_window(win: tuple[str, str, list[int]]) -> tuple[list[int], dict[str, Any] | None, int]:
            _doc_id, text, c_idxs = win
            async with sem:
                try:
                    res = await _llm_complete(
                        self._generator,
                        [
                            {"role": "system", "content": _GRAPHRAG_EXTRACT_SYSTEM},
                            {"role": "user", "content": f"Passage:\n{text}"},
                        ],
                        max_tokens=768,
                        json_mode=True,
                    )
                    return c_idxs, _parse_json_dict(res.text), res.total_tokens
                except Exception:
                    return c_idxs, None, 0

        extracted = await asyncio.gather(*(_extract_window(w) for w in windows))

        ent_by_key: dict[str, _GraphEntity] = {}
        raw_edges: dict[tuple[str, str], tuple[float, list[str]]] = {}

        for (_win_doc, win_text, _), (c_idxs, parsed, toks) in zip(windows, extracted, strict=True):
            llm_tokens += toks
            if not parsed or not isinstance(parsed.get("entities"), list):
                fallback_windows += 1
                fb_ents = _fallback_entities(win_text)
                for ename in fb_ents:
                    ek = _norm_key(ename)
                    ent = ent_by_key.setdefault(ek, _GraphEntity(key=ek, name=ename, entity_type="ENTITY"))
                    ent.chunk_indices.update(c_idxs)
                for i in range(len(fb_ents)):
                    for j in range(i + 1, min(len(fb_ents), i + 4)):
                        a, b = sorted((_norm_key(fb_ents[i]), _norm_key(fb_ents[j])))
                        if a != b:
                            w_old, descs = raw_edges.get((a, b), (0.0, []))
                            raw_edges[(a, b)] = (w_old + 1.0, descs)
                continue

            for raw_e in parsed.get("entities") or []:
                if not isinstance(raw_e, dict):
                    continue
                ename = str(raw_e.get("name") or "").strip()
                ek = _norm_key(ename)
                if len(ek) < 2:
                    continue
                ent = ent_by_key.setdefault(
                    ek,
                    _GraphEntity(key=ek, name=ename, entity_type=str(raw_e.get("type") or "CONCEPT").strip()[:40]),
                )
                desc = str(raw_e.get("description") or "").strip()
                if desc and len(ent.descriptions) < 4:
                    ent.descriptions.append(desc[:220])
                ent.chunk_indices.update(c_idxs)

            for raw_r in parsed.get("relations") or []:
                if not isinstance(raw_r, dict):
                    continue
                sk = _norm_key(str(raw_r.get("source") or ""))
                tk = _norm_key(str(raw_r.get("target") or ""))
                if not sk or not tk or sk == tk:
                    continue
                if sk not in ent_by_key:
                    ent_by_key[sk] = _GraphEntity(key=sk, name=str(raw_r.get("source")).strip())
                    ent_by_key[sk].chunk_indices.update(c_idxs)
                if tk not in ent_by_key:
                    ent_by_key[tk] = _GraphEntity(key=tk, name=str(raw_r.get("target")).strip())
                    ent_by_key[tk].chunk_indices.update(c_idxs)
                try:
                    w = max(0.5, min(10.0, float(raw_r.get("weight", 1.0))))
                except (TypeError, ValueError):
                    w = 1.0
                a, b = (sk, tk) if sk < tk else (tk, sk)
                w_old, descs = raw_edges.get((a, b), (0.0, []))
                rdesc = str(raw_r.get("description") or "").strip()
                if rdesc and len(descs) < 3:
                    descs.append(rdesc[:160])
                raw_edges[(a, b)] = (w_old + w, descs)

        self._entities = sorted(ent_by_key.values(), key=lambda e: e.key)
        key_to_idx = {e.key: idx for idx, e in enumerate(self._entities)}
        self._entity_adj = defaultdict(list)
        graph_edges: list[tuple[int, int, float]] = []
        for (a, b), (w, descs) in raw_edges.items():
            ia, ib = key_to_idx[a], key_to_idx[b]
            label = "; ".join(descs) if descs else "related_to"
            self._entity_adj[ia].append((ib, w, label))
            self._entity_adj[ib].append((ia, w, label))
            graph_edges.append((ia, ib, w))

        # Leiden community detection on Entity KG
        communities = _leiden_communities(len(self._entities), graph_edges, resolution=1.0, use_cpm=False)
        # Keep non-trivial communities (>= 2 entities), sorted by size desc, bounded to top 80
        multi_comms = sorted([c for c in communities if len(c) >= 2], key=lambda c: (-len(c), c[0]))[:80]

        async def _summarize_comm(comm_idx: int, member_idxs: list[int]) -> tuple[int, str, int]:
            ent_lines = []
            for ei in member_idxs[:20]:
                e = self._entities[ei]
                desc = " ".join(e.descriptions[:2]) if e.descriptions else e.entity_type
                ent_lines.append(f"- {e.name} ({e.entity_type}): {desc}")
            member_set = set(member_idxs)
            rel_lines = []
            for ei in member_idxs[:20]:
                for nb, _w, lbl in self._entity_adj.get(ei, ()):
                    if nb in member_set and ei < nb:
                        rel_lines.append(f"- {self._entities[ei].name} <-> {self._entities[nb].name}: {lbl}")
                        if len(rel_lines) >= 20:
                            break
                if len(rel_lines) >= 20:
                    break
            prompt = "Entities:\n" + "\n".join(ent_lines)
            if rel_lines:
                prompt += "\n\nRelationships:\n" + "\n".join(rel_lines)
            async with sem:
                try:
                    res = await _llm_complete(
                        self._generator,
                        [
                            {"role": "system", "content": _GRAPHRAG_COMM_SUMMARY_SYSTEM},
                            {"role": "user", "content": prompt},
                        ],
                        max_tokens=220,
                        json_mode=False,
                    )
                    return comm_idx, (res.text or prompt[:400]), res.total_tokens
                except Exception:
                    return comm_idx, prompt[:400], 0

        comm_results = await asyncio.gather(
            *(_summarize_comm(ci, members) for ci, members in enumerate(multi_comms))
        )
        self._comm_summaries = []
        self._comm_chunks = []
        self._comm_entities = []
        for ci, summary_txt, toks in sorted(comm_results, key=lambda x: x[0]):
            llm_tokens += toks
            members = multi_comms[ci]
            self._comm_summaries.append(summary_txt)
            self._comm_entities.append(members)
            c_chunks: set[int] = set()
            for ei in members:
                self._entities[ei].community_id = len(self._comm_summaries) - 1
                c_chunks.update(self._entities[ei].chunk_indices)
            self._comm_chunks.append(c_chunks)

        self._chunk_ent_counts = [0] * len(self._chunks)
        for ent in self._entities:
            for ci in ent.chunk_indices:
                if 0 <= ci < len(self._chunk_ent_counts):
                    self._chunk_ent_counts[ci] += 1

        # Embed chunks + entities + community reports via shared embedder
        emb_tokens = 0
        chunk_res = await self._embedder.embed_batch([c.text for c in self._chunks])
        self._chunk_vecs = [_normalize_vec(v) for v in chunk_res.vectors]
        emb_tokens += chunk_res.tokens_used

        if self._entities:
            ent_texts = [
                f"{e.name} ({e.entity_type}): {' '.join(e.descriptions[:2])}".strip()
                for e in self._entities
            ]
            ent_res = await self._embedder.embed_batch(ent_texts)
            self._entity_vecs = [_normalize_vec(v) for v in ent_res.vectors]
            emb_tokens += ent_res.tokens_used
        else:
            self._entity_vecs = []

        if self._comm_summaries:
            comm_res = await self._embedder.embed_batch(self._comm_summaries)
            self._comm_vecs = [_normalize_vec(v) for v in comm_res.vectors]
            emb_tokens += comm_res.tokens_used
        else:
            self._comm_vecs = []

        elapsed = max(1e-6, time.perf_counter() - t0)
        return IngestStats(
            system_name=self.name,
            dataset_key=dataset.dataset_key,
            doc_count=len(dataset.documents),
            chunk_count=len(self._chunks),
            elapsed_seconds=round(elapsed, 4),
            docs_per_second=round(len(dataset.documents) / elapsed, 2),
            embedding_tokens=emb_tokens,
            llm_tokens=llm_tokens,
            peak_vram_gb=query_gpu_peak_vram_gb(),
            meta={
                "architecture": "Microsoft GraphRAG Local Search (Edge et al. 2024)",
                "extraction_windows": len(windows),
                "fallback_windows": fallback_windows,
                "kg_entities": len(self._entities),
                "kg_edges": len(graph_edges),
                "leiden_communities": len(self._comm_summaries),
            },
        )

    async def query(self, question: EvalQuestion, *, top_k: int = 5) -> QueryMeasurement:
        t0 = time.perf_counter()
        q_emb = await self._embedder.embed_batch([question.question])
        q_vec = _normalize_vec(q_emb.vectors[0])

        seed_entities = _top_k_cosine(q_vec, self._entity_vecs, 15)
        top_comms = _top_k_cosine(q_vec, self._comm_vecs, 3)

        # Accumulate entity-level relevance (seed + 1-hop KG neighborhood)
        ent_scores: dict[int, float] = {}
        for ei, sim in seed_entities:
            if sim <= 0.0:
                continue
            ent_scores[ei] = max(ent_scores.get(ei, 0.0), sim)
            for nb, w, _lbl in self._entity_adj.get(ei, ()):
                hop_score = sim * 0.35 * min(1.0, math.log1p(w) / 2.0)
                ent_scores[nb] = max(ent_scores.get(nb, 0.0), hop_score)

        # Score chunks via GraphRAG Local Search (KG entity provenance + community reports + dense text relevance)
        chunk_ent_hits: dict[int, list[float]] = defaultdict(list)
        for ei, escore in ent_scores.items():
            df = max(1, len(self._entities[ei].chunk_indices))
            idf = 1.0 / math.log2(2.0 + df)
            for ci in self._entities[ei].chunk_indices:
                chunk_ent_hits[ci].append(escore * idf)

        comm_boost: dict[int, float] = defaultdict(float)
        for comm_idx, csim in top_comms:
            if csim <= 0.0:
                continue
            for ci in self._comm_chunks[comm_idx]:
                comm_boost[ci] = max(comm_boost[ci], 0.25 * csim)

        dense_top = dict(_top_k_cosine(q_vec, self._chunk_vecs, max(40, top_k * 8)))
        cand_chunks = set(chunk_ent_hits.keys()) | set(comm_boost.keys()) | set(dense_top.keys())
        raw_d: dict[int, float] = {}
        raw_kg: dict[int, float] = {}
        raw_c: dict[int, float] = {}
        for ci in cand_chunks:
            e_scores = sorted(chunk_ent_hits.get(ci, ()), reverse=True)[:3]
            ent_deg = max(1, self._chunk_ent_counts[ci]) if ci < len(self._chunk_ent_counts) else 1
            raw_kg[ci] = sum(e_scores) / math.sqrt(float(ent_deg))
            raw_c[ci] = comm_boost.get(ci, 0.0)
            raw_d[ci] = dense_top.get(ci, _dot(q_vec, self._chunk_vecs[ci]))

        d_min = min(raw_d.values()) if raw_d else 0.0
        d_max = max(raw_d.values()) if raw_d else 1.0
        d_span = max(1e-6, d_max - d_min)
        kg_max = max(raw_kg.values()) if raw_kg else 0.0
        c_max = max(raw_c.values()) if raw_c else 0.0

        scored_chunks: list[tuple[float, int]] = []
        for ci in cand_chunks:
            d_norm = (raw_d[ci] - d_min) / d_span
            kg_norm = (raw_kg[ci] / kg_max) if kg_max > 1e-9 else 0.0
            c_norm = (raw_c[ci] / c_max) if c_max > 1e-9 else 0.0
            total_s = 0.55 * d_norm + 0.30 * kg_norm + 0.15 * c_norm
            scored_chunks.append((total_s, ci))
        scored_chunks.sort(key=lambda item: (-item[0], item[1]))

        ranked_docs = deduplicate_ranked_docs([self._chunks[ci].doc_id for _, ci in scored_chunks])[:15]
        ctx_chunks = [self._chunks[ci] for _, ci in scored_chunks[:top_k]]
        retrieval_ms = (time.perf_counter() - t0) * 1000.0

        # Build GraphRAG Local Search prompt: Community Reports + KG Relations + Traceable Source Passages
        graph_blocks: list[str] = []
        if top_comms:
            comm_lines = [
                f"- Community {cidx + 1}: {self._comm_summaries[cidx]}"
                for cidx, _ in top_comms[:2]
            ]
            graph_blocks.append("[GraphRAG Community Reports]\n" + "\n".join(comm_lines))
        rel_lines: list[str] = []
        seed_ids = [ei for ei, _ in seed_entities[:8]]
        for ei in seed_ids:
            for nb, _w, lbl in self._entity_adj.get(ei, ())[:2]:
                rel_lines.append(f"- {self._entities[ei].name} -> {self._entities[nb].name}: {lbl}")
                if len(rel_lines) >= 8:
                    break
            if len(rel_lines) >= 8:
                break
        if rel_lines:
            graph_blocks.append("[Knowledge Graph Relationships]\n" + "\n".join(rel_lines))

        passage_str = "\n\n".join(f"[doc:{ch.doc_id}]\n{ch.text}" for ch in ctx_chunks)
        full_context = (
            ("\n\n".join(graph_blocks) + "\n\n[Source Passages]\n" + passage_str)
            if graph_blocks
            else passage_str
        )
        messages = [
            {"role": "system", "content": RAG_SYSTEM_PROMPT},
            {"role": "user", "content": RAG_USER_TEMPLATE.format(context=full_context, question=question.question)},
        ]
        gen_res = await self._generator.generate(messages, max_tokens=self._max_answer_tokens, temperature=0.0)
        ttft = (retrieval_ms + gen_res.first_token_ms) if gen_res.first_token_ms is not None else None
        total_ms = retrieval_ms + gen_res.total_ms
        refused, ref_reason = detect_refusal(gen_res.text)
        citations = [] if refused else parse_inline_doc_citations(gen_res.text)

        return QueryMeasurement(
            question_id=question.question_id,
            system_name=self.name,
            ranked_doc_ids=ranked_docs,
            retrieved_chunks=[
                {"chunk_id": ch.chunk_id, "doc_id": ch.doc_id, "text": ch.text}
                for ch in ctx_chunks
            ],
            answer=gen_res.text,
            answer_citations=citations,
            refused=refused,
            refusal_reason=ref_reason,
            retrieval_latency_ms=round(retrieval_ms, 2),
            first_token_ms=round(ttft, 2) if ttft is not None else None,
            latency_ms=round(total_ms, 2),
            prompt_tokens=gen_res.prompt_tokens,
            completion_tokens=gen_res.completion_tokens,
            embedding_tokens=q_emb.tokens_used,
            total_tokens=gen_res.total_tokens + q_emb.tokens_used,
            meta={"top_communities": [c for c, _ in top_comms], "seed_entities": len(seed_entities)},
        )

    async def close(self) -> None:
        return None


# ===========================================================================
# S6_hipporag_ppr: HippoRAG 2 (OpenIE KG + Synonymy Edges + Personalized PageRank)
# ===========================================================================
_HIPPORAG_OPENIE_SYSTEM = (
    "Extract key named entities and concise factual OpenIE triples from the enterprise passage (English or Vietnamese). "
    "Respond ONLY with valid JSON: "
    '{"entities": ["Entity A", "Entity B"], "triples": [["Entity A", "relation", "Entity B"]]}. '
    "Include at most 8 entities and 8 concise triples. Preserve exact technical identifiers, codes, and names."
)

_HIPPORAG_QUERY_NER_SYSTEM = (
    "Extract the key named entities, technical terms, or document/policy identifiers from the question. "
    'Respond ONLY with valid JSON: {"entities": ["..."]}. Return at most 6 concise entities.'
)


class HippoRAGPPRSystem:
    """S6_hipporag_ppr: Entity-Passage KG + Synonymy Edges (>=0.80) + Personalized PageRank."""

    name = "S6_hipporag_ppr"

    def __init__(
        self,
        *,
        embedder: EmbedderClient,
        generator: GeneratorClient,
        max_answer_tokens: int = 512,
        ingest_concurrency: int = 16,
        damping: float = 0.5,
        synonymy_threshold: float = 0.80,
    ) -> None:
        self._embedder = embedder
        self._generator = generator
        self._max_answer_tokens = max_answer_tokens
        self._ingest_concurrency = max(1, ingest_concurrency)
        self._damping = damping
        self._synonymy_threshold = synonymy_threshold

        self._chunks: list[Chunk] = []
        self._chunk_vecs: list[list[float]] = []
        self._entity_names: list[str] = []
        self._entity_vecs: list[list[float]] = []
        self._entity_df: list[int] = []
        self._graph: Any = None  # igraph.Graph over E entities + P passages

    async def ingest(self, dataset: CleanDataset) -> IngestStats:
        import igraph as ig  # type: ignore[import-not-found]

        t0 = time.perf_counter()
        self._chunks = _build_chunks(dataset.documents, chunk_markdown_structured)
        windows = _group_chunks_into_windows(self._chunks, max_chars=3600)
        sem = asyncio.Semaphore(self._ingest_concurrency)

        llm_tokens = 0
        fallback_windows = 0

        async def _extract_openie(win: tuple[str, str, list[int]]) -> tuple[list[int], dict[str, Any] | None, int]:
            _doc_id, text, c_idxs = win
            async with sem:
                try:
                    res = await _llm_complete(
                        self._generator,
                        [
                            {"role": "system", "content": _HIPPORAG_OPENIE_SYSTEM},
                            {"role": "user", "content": f"Passage:\n{text}"},
                        ],
                        max_tokens=640,
                        json_mode=True,
                    )
                    return c_idxs, _parse_json_dict(res.text), res.total_tokens
                except Exception:
                    return c_idxs, None, 0

        extracted = await asyncio.gather(*(_extract_openie(w) for w in windows))

        ent_display: dict[str, str] = {}
        ent_chunks: dict[str, set[int]] = defaultdict(set)
        triple_edges: dict[tuple[str, str], float] = defaultdict(float)

        for (_wdoc, wtext, _), (c_idxs, parsed, toks) in zip(windows, extracted, strict=True):
            llm_tokens += toks
            if not parsed or (not isinstance(parsed.get("entities"), list) and not isinstance(parsed.get("triples"), list)):
                fallback_windows += 1
                fb = _fallback_entities(wtext)
                for ename in fb:
                    ek = _norm_key(ename)
                    ent_display.setdefault(ek, ename)
                    ent_chunks[ek].update(c_idxs)
                for i in range(len(fb)):
                    for j in range(i + 1, min(len(fb), i + 4)):
                        a, b = sorted((_norm_key(fb[i]), _norm_key(fb[j])))
                        if a != b:
                            triple_edges[(a, b)] += 1.0
                continue

            for raw_e in parsed.get("entities") or []:
                ename = str(raw_e or "").strip()
                ek = _norm_key(ename)
                if len(ek) >= 2:
                    ent_display.setdefault(ek, ename)
                    ent_chunks[ek].update(c_idxs)

            for raw_t in parsed.get("triples") or []:
                if not isinstance(raw_t, (list, tuple)) or len(raw_t) < 3:
                    continue
                s_name, _rel, o_name = str(raw_t[0] or "").strip(), str(raw_t[1] or ""), str(raw_t[2] or "").strip()
                sk, ok = _norm_key(s_name), _norm_key(o_name)
                if len(sk) < 2 or len(ok) < 2 or sk == ok:
                    continue
                ent_display.setdefault(sk, s_name)
                ent_display.setdefault(ok, o_name)
                ent_chunks[sk].update(c_idxs)
                ent_chunks[ok].update(c_idxs)
                a, b = (sk, ok) if sk < ok else (ok, sk)
                triple_edges[(a, b)] += 1.0

        keys = sorted(ent_display.keys())
        key_to_idx = {k: i for i, k in enumerate(keys)}
        self._entity_names = [ent_display[k] for k in keys]
        self._entity_df = [max(1, len(ent_chunks[k])) for k in keys]

        emb_tokens = 0
        chunk_res = await self._embedder.embed_batch([c.text for c in self._chunks])
        self._chunk_vecs = [_normalize_vec(v) for v in chunk_res.vectors]
        emb_tokens += chunk_res.tokens_used

        if self._entity_names:
            ent_res = await self._embedder.embed_batch(self._entity_names)
            self._entity_vecs = [_normalize_vec(v) for v in ent_res.vectors]
            emb_tokens += ent_res.tokens_used
        else:
            self._entity_vecs = []

        # Build Entity-Passage Heterogeneous Graph: [0..E-1]=entities, [E..E+P-1]=passages
        n_ent = len(self._entity_names)
        n_pas = len(self._chunks)
        edge_map: dict[tuple[int, int], float] = {}

        # 1. OpenIE entity-entity KG edges
        for (a, b), w in triple_edges.items():
            ia, ib = key_to_idx[a], key_to_idx[b]
            u, v = (ia, ib) if ia < ib else (ib, ia)
            edge_map[(u, v)] = edge_map.get((u, v), 0.0) + float(w)

        # 2. Synonymy edges (cosine >= 0.80, top-5 neighbors per entity)
        syn_edges = _pairwise_knn_edges(
            self._entity_vecs,
            min_cosine=self._synonymy_threshold,
            top_k_per_node=5,
        )
        for u, v, sim in syn_edges:
            edge_map[(u, v)] = max(edge_map.get((u, v), 0.0), float(sim))

        # 3. Entity-Passage mention edges (symmetrically degree-normalized to avoid giant-hub bias)
        chunk_ent_deg = [0] * n_pas
        for k in key_to_idx:
            for ci in ent_chunks[k]:
                if 0 <= ci < n_pas:
                    chunk_ent_deg[ci] += 1
        for k, ei in key_to_idx.items():
            df = max(1, self._entity_df[ei])
            for ci in ent_chunks[k]:
                cdeg = max(1, chunk_ent_deg[ci])
                w_ep = 1.0 / (math.sqrt(float(df)) * math.sqrt(float(cdeg)))
                edge_map[(ei, n_ent + ci)] = w_ep

        g_edges = list(edge_map.keys())
        g_weights = [max(1e-6, edge_map[e]) for e in g_edges]
        self._graph = ig.Graph(n=n_ent + n_pas, edges=g_edges, directed=False)
        self._graph.es["weight"] = g_weights

        elapsed = max(1e-6, time.perf_counter() - t0)
        return IngestStats(
            system_name=self.name,
            dataset_key=dataset.dataset_key,
            doc_count=len(dataset.documents),
            chunk_count=len(self._chunks),
            elapsed_seconds=round(elapsed, 4),
            docs_per_second=round(len(dataset.documents) / elapsed, 2),
            embedding_tokens=emb_tokens,
            llm_tokens=llm_tokens,
            peak_vram_gb=query_gpu_peak_vram_gb(),
            meta={
                "architecture": "HippoRAG 2 (OpenIE KG + Synonymy Edges + Entity-Passage PPR)",
                "extraction_windows": len(windows),
                "fallback_windows": fallback_windows,
                "kg_entities": n_ent,
                "openie_edges": len(triple_edges),
                "synonymy_edges": len(syn_edges),
                "total_graph_edges": len(g_edges),
            },
        )

    async def query(self, question: EvalQuestion, *, top_k: int = 5) -> QueryMeasurement:
        t0 = time.perf_counter()
        # Step 1: Online Query Entity Extraction
        q_ner_prompt_tok = 0
        q_ner_comp_tok = 0
        q_entities: list[str] = []
        try:
            ner_res = await _llm_complete(
                self._generator,
                [
                    {"role": "system", "content": _HIPPORAG_QUERY_NER_SYSTEM},
                    {"role": "user", "content": f"Question: {question.question}"},
                ],
                max_tokens=96,
                json_mode=True,
            )
            q_ner_prompt_tok = ner_res.prompt_tokens
            q_ner_comp_tok = ner_res.completion_tokens
            parsed = _parse_json_dict(ner_res.text)
            if parsed and isinstance(parsed.get("entities"), list):
                q_entities = [str(e).strip() for e in parsed["entities"] if str(e).strip()][:6]
        except Exception:
            q_entities = _fallback_entities(question.question, limit=6)

        # Step 2: Embed query + extracted query entities in one batch
        to_embed = [question.question, *q_entities]
        emb_res = await self._embedder.embed_batch(to_embed)
        q_vec = _normalize_vec(emb_res.vectors[0])
        q_ent_vecs = [_normalize_vec(v) for v in emb_res.vectors[1:]]

        n_ent = len(self._entity_names)
        n_pas = len(self._chunks)
        reset = [0.0] * (n_ent + n_pas)

        # Seed matched KG entity nodes (high-precision top-2 linking per query entity, normalized mass = 1.0)
        ent_reset: dict[int, float] = defaultdict(float)
        for qev in q_ent_vecs:
            for ei, sim in _top_k_cosine(qev, self._entity_vecs, 2):
                if sim >= 0.60:
                    ent_reset[ei] += (sim ** 2) / float(self._entity_df[ei])

        # Fallback to top-5 entities matched directly by full query embedding if NER produced no close match
        if not ent_reset:
            for ei, sim in _top_k_cosine(q_vec, self._entity_vecs, 5):
                if sim > 0.0:
                    ent_reset[ei] += (sim ** 2) / float(self._entity_df[ei])

        ent_sum = sum(ent_reset.values())
        if ent_sum > 1e-12:
            for ei, w in ent_reset.items():
                reset[ei] = 0.45 * (w / ent_sum)

        # HippoRAG 2 dense passage seeds (normalized balanced prior across top-50 passages so direct hits survive PPR)
        top_dense_passages = _top_k_cosine(q_vec, self._chunk_vecs, min(50, n_pas))
        if top_dense_passages:
            p_min = min(sim for _, sim in top_dense_passages)
            p_max = max(sim for _, sim in top_dense_passages)
            p_span = max(1e-6, p_max - p_min)
            p_weights = [(ci, max(0.0, (sim - p_min) / p_span) ** 2) for ci, sim in top_dense_passages]
            p_sum = sum(w for _, w in p_weights)
            if p_sum > 1e-12:
                for ci, w in p_weights:
                    reset[n_ent + ci] = 0.55 * (w / p_sum)
            else:
                for ci, sim in top_dense_passages:
                    if sim > 0.0:
                        reset[n_ent + ci] = 0.55 / len(top_dense_passages)

        # Step 3: Run Personalized PageRank on Entity-Passage Graph
        if sum(reset) > 0.0 and self._graph is not None and (n_ent + n_pas) > 0:
            ppr = self._graph.personalized_pagerank(
                directed=False,
                damping=self._damping,
                reset=reset,
                weights="weight",
            )
            scored_chunks = [(float(ppr[n_ent + ci]), ci) for ci in range(n_pas)]
        else:
            scored_chunks = [(sim, ci) for ci, sim in top_dense_passages]

        scored_chunks.sort(key=lambda item: (-item[0], item[1]))
        ranked_docs = deduplicate_ranked_docs([self._chunks[ci].doc_id for _, ci in scored_chunks])[:15]
        ctx_chunks = [self._chunks[ci] for _, ci in scored_chunks[:top_k]]
        retrieval_ms = (time.perf_counter() - t0) * 1000.0

        meas = await _synthesize_rag_answer(
            self._generator,
            question,
            ctx_chunks,
            retrieval_ms=retrieval_ms,
            embedding_tokens=emb_res.tokens_used,
            ranked_doc_ids=ranked_docs,
            system_name=self.name,
            max_tokens=self._max_answer_tokens,
            extra_meta={"query_entities": q_entities, "damping": self._damping},
        )
        # Account honestly for online query-entity-extraction LLM tokens in total query tokens
        meas.prompt_tokens += q_ner_prompt_tok
        meas.completion_tokens += q_ner_comp_tok
        meas.total_tokens = meas.prompt_tokens + meas.completion_tokens + meas.embedding_tokens
        return meas

    async def close(self) -> None:
        return None


# ===========================================================================
# S7_raptor_tree: RAPTOR Recursive Abstractive Tree (Sarthi et al., 2024)
# ===========================================================================
_RAPTOR_SUMMARY_SYSTEM = (
    "You are summarizing a cluster of semantically related passages from an enterprise knowledge base "
    "(English or Vietnamese). Write a dense, accurate, information-preserving summary (4-6 sentences) "
    "retaining all key facts, numbers, identifiers, policies, dates, and technical terms. "
    "Write in the same language as the input passages. Do not invent external facts."
)


@dataclass
class _RaptorNode:
    node_id: str
    level: int
    text: str
    doc_ids: tuple[str, ...]
    chunk_index: int | None = None  # Non-None only for Level-0 leaf chunks


class RAPTORTreeSystem:
    """S7_raptor_tree: Hierarchical Semantic Tree Clustering + LLM Summaries + Collapsed-Tree Retrieval."""

    name = "S7_raptor_tree"

    def __init__(
        self,
        *,
        embedder: EmbedderClient,
        generator: GeneratorClient,
        max_answer_tokens: int = 512,
        ingest_concurrency: int = 12,
        max_levels: int = 3,
        max_cluster_size: int = 10,
    ) -> None:
        self._embedder = embedder
        self._generator = generator
        self._max_answer_tokens = max_answer_tokens
        self._ingest_concurrency = max(1, ingest_concurrency)
        self._max_levels = max_levels
        self._max_cluster_size = max_cluster_size

        self._chunks: list[Chunk] = []
        self._nodes: list[_RaptorNode] = []
        self._node_vecs: list[list[float]] = []

    async def ingest(self, dataset: CleanDataset) -> IngestStats:
        t0 = time.perf_counter()
        self._chunks = _build_chunks(dataset.documents, chunk_markdown_structured)
        self._nodes = [
            _RaptorNode(
                node_id=f"L0-{idx}",
                level=0,
                text=ch.text,
                doc_ids=(ch.doc_id,),
                chunk_index=idx,
            )
            for idx, ch in enumerate(self._chunks)
        ]

        emb_tokens = 0
        llm_tokens = 0
        l0_res = await self._embedder.embed_batch([n.text for n in self._nodes])
        cur_vecs = [_normalize_vec(v) for v in l0_res.vectors]
        emb_tokens += l0_res.tokens_used

        self._node_vecs = list(cur_vecs)
        cur_nodes = list(self._nodes)
        sem = asyncio.Semaphore(self._ingest_concurrency)
        level_counts: dict[int, int] = {0: len(cur_nodes)}

        for level in range(1, self._max_levels + 1):
            if len(cur_nodes) <= 6:
                break
            knn_edges = _pairwise_knn_edges(cur_vecs, min_cosine=0.30, top_k_per_node=min(10, len(cur_nodes) - 1))
            raw_clusters = _leiden_communities(len(cur_nodes), knn_edges, resolution=0.18, use_cpm=True)
            # Subdivide any oversized cluster > max_cluster_size to keep summary context crisp
            clusters: list[list[int]] = []
            for cl in raw_clusters:
                if len(cl) <= self._max_cluster_size:
                    if len(cl) >= 2:
                        clusters.append(cl)
                else:
                    n_parts = math.ceil(len(cl) / self._max_cluster_size)
                    for p in range(n_parts):
                        sub = cl[p * len(cl) // n_parts : (p + 1) * len(cl) // n_parts]
                        if len(sub) >= 2:
                            clusters.append(sub)
            # If clustering stalled (no compression), stop recursing
            if not clusters or len(clusters) >= len(cur_nodes) * 0.9:
                break

            async def _summarize_cluster(
                cl_idx: int,
                member_idxs: list[int],
                *,
                nodes_snapshot: list[_RaptorNode] = cur_nodes,
                cur_level: int = level,
            ) -> tuple[int, _RaptorNode, int]:
                pieces = [nodes_snapshot[mi].text[:800] for mi in member_idxs]
                joined = "\n\n---\n\n".join(pieces)[:5000]
                member_docs = tuple(sorted({d for mi in member_idxs for d in nodes_snapshot[mi].doc_ids}))
                async with sem:
                    try:
                        res = await _llm_complete(
                            self._generator,
                            [
                                {"role": "system", "content": _RAPTOR_SUMMARY_SYSTEM},
                                {"role": "user", "content": f"Passages:\n{joined}"},
                            ],
                            max_tokens=220,
                            json_mode=False,
                        )
                        summary_text = res.text or joined[:600]
                        toks = res.total_tokens
                    except Exception:
                        summary_text = joined[:600]
                        toks = 0
                node = _RaptorNode(
                    node_id=f"L{cur_level}-{cl_idx}",
                    level=cur_level,
                    text=summary_text,
                    doc_ids=member_docs,
                    chunk_index=None,
                )
                return cl_idx, node, toks

            sum_results = await asyncio.gather(
                *(_summarize_cluster(ci, cl) for ci, cl in enumerate(clusters))
            )
            next_nodes: list[_RaptorNode] = []
            for _ci, node, toks in sorted(sum_results, key=lambda x: x[0]):
                llm_tokens += toks
                next_nodes.append(node)

            emb_next = await self._embedder.embed_batch([n.text for n in next_nodes])
            next_vecs = [_normalize_vec(v) for v in emb_next.vectors]
            emb_tokens += emb_next.tokens_used

            self._nodes.extend(next_nodes)
            self._node_vecs.extend(next_vecs)
            cur_nodes = next_nodes
            cur_vecs = next_vecs
            level_counts[level] = len(next_nodes)

        elapsed = max(1e-6, time.perf_counter() - t0)
        return IngestStats(
            system_name=self.name,
            dataset_key=dataset.dataset_key,
            doc_count=len(dataset.documents),
            chunk_count=len(self._nodes),
            elapsed_seconds=round(elapsed, 4),
            docs_per_second=round(len(dataset.documents) / elapsed, 2),
            embedding_tokens=emb_tokens,
            llm_tokens=llm_tokens,
            peak_vram_gb=query_gpu_peak_vram_gb(),
            meta={
                "architecture": "RAPTOR Collapsed-Tree Retrieval (Sarthi et al. 2024)",
                "level_counts": level_counts,
                "total_tree_nodes": len(self._nodes),
            },
        )

    async def query(self, question: EvalQuestion, *, top_k: int = 5) -> QueryMeasurement:
        t0 = time.perf_counter()
        q_emb = await self._embedder.embed_batch([question.question])
        q_vec = _normalize_vec(q_emb.vectors[0])

        # Collapsed-Tree Retrieval across ALL levels simultaneously
        top_hits = _top_k_cosine(q_vec, self._node_vecs, max(35, top_k * 7))

        doc_scores: dict[str, float] = {}
        leaf_hits: list[tuple[int, float]] = []
        summary_hits: list[tuple[_RaptorNode, float]] = []

        for nidx, sim in top_hits:
            node = self._nodes[nidx]
            if node.level == 0 and node.chunk_index is not None:
                leaf_hits.append((node.chunk_index, sim))
                d = node.doc_ids[0]
                if sim > doc_scores.get(d, -1.0):
                    doc_scores[d] = sim
            else:
                summary_hits.append((node, sim))
                # Propagate summary relevance to descendant docs (attenuated by cluster breadth)
                attenuation = 0.85 / (1.0 + 0.15 * max(0, len(node.doc_ids) - 2))
                prop = sim * attenuation
                for d in node.doc_ids:
                    if prop > doc_scores.get(d, -1.0):
                        doc_scores[d] = prop

        ranked_docs = [
            d for d, _ in sorted(doc_scores.items(), key=lambda item: (-item[1], item[0]))
        ][:15]
        ctx_leaves = [self._chunks[ci] for ci, _ in leaf_hits[:top_k]]
        if len(ctx_leaves) < top_k and self._chunks:
            seen_ci = {ci for ci, _ in leaf_hits[:top_k]}
            extra_l0 = _top_k_cosine(q_vec, self._node_vecs[: len(self._chunks)], top_k * 2)
            for ci, _ in extra_l0:
                if ci not in seen_ci:
                    ctx_leaves.append(self._chunks[ci])
                    seen_ci.add(ci)
                    if len(ctx_leaves) >= top_k:
                        break
        top_summaries = summary_hits[:2]
        retrieval_ms = (time.perf_counter() - t0) * 1000.0

        summary_prefix = ""
        if top_summaries:
            s_lines = [
                f"[RAPTOR Tree Summary L{node.level} (docs: {', '.join(node.doc_ids[:5])})]\n{node.text}"
                for node, _ in top_summaries
            ]
            summary_prefix = "\n\n".join(s_lines) + "\n\n[Source Passages]\n"
        passage_str = "\n\n".join(f"[doc:{ch.doc_id}]\n{ch.text}" for ch in ctx_leaves)
        full_context = summary_prefix + passage_str

        messages = [
            {"role": "system", "content": RAG_SYSTEM_PROMPT},
            {"role": "user", "content": RAG_USER_TEMPLATE.format(context=full_context, question=question.question)},
        ]
        gen_res = await self._generator.generate(messages, max_tokens=self._max_answer_tokens, temperature=0.0)
        ttft = (retrieval_ms + gen_res.first_token_ms) if gen_res.first_token_ms is not None else None
        total_ms = retrieval_ms + gen_res.total_ms
        refused, ref_reason = detect_refusal(gen_res.text)
        citations = [] if refused else parse_inline_doc_citations(gen_res.text)

        return QueryMeasurement(
            question_id=question.question_id,
            system_name=self.name,
            ranked_doc_ids=ranked_docs,
            retrieved_chunks=[
                {"chunk_id": ch.chunk_id, "doc_id": ch.doc_id, "text": ch.text}
                for ch in ctx_leaves
            ],
            answer=gen_res.text,
            answer_citations=citations,
            refused=refused,
            refusal_reason=ref_reason,
            retrieval_latency_ms=round(retrieval_ms, 2),
            first_token_ms=round(ttft, 2) if ttft is not None else None,
            latency_ms=round(total_ms, 2),
            prompt_tokens=gen_res.prompt_tokens,
            completion_tokens=gen_res.completion_tokens,
            embedding_tokens=q_emb.tokens_used,
            total_tokens=gen_res.total_tokens + q_emb.tokens_used,
            meta={
                "summary_nodes_used": [n.node_id for n, _ in top_summaries],
                "leaf_hits_used": len(ctx_leaves),
            },
        )

    async def close(self) -> None:
        return None
