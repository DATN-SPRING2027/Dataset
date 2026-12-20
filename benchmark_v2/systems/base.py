"""Shared protocols, chunkers, loopback OpenAI/Qdrant clients, and RAG answer prompt."""

from __future__ import annotations

import json
import math
import re
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from benchmark_v2.schemas import CleanDataset, CorpusDocument, EvalQuestion, IngestStats, QueryMeasurement

RAG_SYSTEM_PROMPT = (
    "You are a precise enterprise knowledge assistant. Answer the user's question using ONLY "
    "the retrieved context passages below. Cite every factual claim inline using exact [doc:<doc_id>] tags "
    "matching the context headers.\n"
    "If the retrieved context does NOT contain enough factual evidence to answer the question, respond with:\n"
    "REFUSE: <one concise sentence stating what information is missing>\n"
    "Never fabricate facts, never extrapolate beyond the context, and reply in the same language as the question."
)

RAG_USER_TEMPLATE = """Question: {question}

Retrieved Context:
{context}

Answer:"""

_REFUSAL_PREFIX_RE = re.compile(
    r"^\s*(?:REFUSE:|I cannot answer|I do not have enough information|The retrieved context does not|"
    r"Không đủ thông tin|Tài liệu được cung cấp không có thông tin)",
    re.IGNORECASE,
)


def detect_refusal(answer_text: str) -> tuple[bool, str | None]:
    text = (answer_text or "").strip()
    if not text:
        return True, "empty_answer"
    if _REFUSAL_PREFIX_RE.search(text):
        first_line = text.splitlines()[0].strip()
        return True, first_line[:160]
    return False, None


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    text: str
    index: int
    metadata: dict[str, Any] = field(default_factory=dict)


def chunk_markdown_structured(
    doc: CorpusDocument,
    *,
    max_chars: int = 1800,
    overlap_chars: int = 240,
) -> list[Chunk]:
    """Heading and paragraph-aware deterministic chunker shared by S0..S3 baselines."""
    text = (doc.content or "").strip()
    if not text:
        return []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[Chunk] = []
    buf: list[str] = []
    buf_len = 0
    idx = 0

    def _flush() -> None:
        nonlocal buf, buf_len, idx
        if not buf:
            return
        body = "\n\n".join(buf).strip()
        if body:
            chunks.append(
                Chunk(
                    chunk_id=f"{doc.doc_id}#chunk-{idx}",
                    doc_id=doc.doc_id,
                    text=body,
                    index=idx,
                    metadata=dict(doc.metadata),
                )
            )
            idx += 1
        # Keep trailing overlap
        if overlap_chars > 0 and body:
            tail = body[-overlap_chars:].strip()
            buf = [tail] if tail else []
            buf_len = len(tail)
        else:
            buf = []
            buf_len = 0

    for para in paragraphs:
        if len(para) > max_chars:
            if buf:
                _flush()
            start = 0
            step = max(200, max_chars - overlap_chars)
            while start < len(para):
                piece = para[start : start + max_chars].strip()
                if piece:
                    chunks.append(
                        Chunk(
                            chunk_id=f"{doc.doc_id}#chunk-{idx}",
                            doc_id=doc.doc_id,
                            text=piece,
                            index=idx,
                            metadata=dict(doc.metadata),
                        )
                    )
                    idx += 1
                start += step
            buf = []
            buf_len = 0
            continue

        if buf and (buf_len + len(para) + 2 > max_chars):
            _flush()
        buf.append(para)
        buf_len += len(para) + 2

    if buf:
        body = "\n\n".join(buf).strip()
        if body and (not chunks or body != chunks[-1].text[-len(body) :]):
            chunks.append(
                Chunk(
                    chunk_id=f"{doc.doc_id}#chunk-{idx}",
                    doc_id=doc.doc_id,
                    text=body,
                    index=idx,
                    metadata=dict(doc.metadata),
                )
            )
    return chunks


def chunk_fixed_window(
    doc: CorpusDocument,
    *,
    window_chars: int = 1200,
    overlap_chars: int = 150,
) -> list[Chunk]:
    """Naive fixed-size character window chunker used by S4_vanilla_rag."""
    text = (doc.content or "").strip()
    if not text:
        return []
    step = max(200, window_chars - overlap_chars)
    chunks: list[Chunk] = []
    for idx, start in enumerate(range(0, len(text), step)):
        piece = text[start : start + window_chars].strip()
        if piece:
            chunks.append(
                Chunk(
                    chunk_id=f"{doc.doc_id}#win-{idx}",
                    doc_id=doc.doc_id,
                    text=piece,
                    index=idx,
                    metadata=dict(doc.metadata),
                )
            )
    return chunks


# ---------------------------------------------------------------------------
# Shared Model & Vector Store Protocols
# ---------------------------------------------------------------------------
@dataclass
class EmbedResult:
    vectors: list[list[float]]
    tokens_used: int = 0


@dataclass
class GenerationResult:
    text: str
    first_token_ms: float | None
    total_ms: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class EmbedderClient(Protocol):
    model: str

    async def embed_batch(self, texts: Sequence[str]) -> EmbedResult: ...


class RerankerClient(Protocol):
    model: str

    async def rerank(self, query: str, documents: Sequence[str], *, top_n: int | None = None) -> list[tuple[int, float]]: ...


class GeneratorClient(Protocol):
    model: str

    async def generate(
        self,
        messages: Sequence[dict[str, str]],
        *,
        max_tokens: int = 512,
        temperature: float = 0.0,
    ) -> GenerationResult: ...


class VectorStore(Protocol):
    async def reset_collection(self, collection_name: str, vector_size: int) -> None: ...
    async def upsert(self, collection_name: str, chunks: Sequence[Chunk], vectors: Sequence[list[float]]) -> None: ...
    async def search(self, collection_name: str, query_vector: Sequence[float], limit: int) -> list[tuple[Chunk, float]]: ...
    async def close(self) -> None: ...


class BenchmarkSystem(Protocol):
    name: str

    async def ingest(self, dataset: CleanDataset) -> IngestStats: ...
    async def query(self, question: EvalQuestion, *, top_k: int = 5) -> QueryMeasurement: ...
    async def close(self) -> None: ...


# ---------------------------------------------------------------------------
# Concrete Loopback HTTP Clients (Modal GPU / Local Server)
# ---------------------------------------------------------------------------
class OpenAIEmbedderClient:
    """Batch OpenAI-compatible /v1/embeddings client (connects to local Modal embed server)."""

    def __init__(
        self,
        *,
        model: str,
        base_url: str = "http://127.0.0.1:8002/v1",
        api_key: str = "EMPTY",
        batch_size: int = 32,
        timeout_seconds: float = 120.0,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.batch_size = batch_size
        self._client = httpx.AsyncClient(timeout=timeout_seconds, trust_env=False)

    async def embed_batch(self, texts: Sequence[str]) -> EmbedResult:
        if not texts:
            return EmbedResult(vectors=[], tokens_used=0)
        all_vecs: list[list[float]] = []
        total_tokens = 0
        for start in range(0, len(texts), self.batch_size):
            batch = [str(t or " ") for t in texts[start : start + self.batch_size]]
            resp = await self._client.post(
                f"{self.base_url}/embeddings",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "input": batch},
            )
            resp.raise_for_status()
            payload = resp.json()
            data = sorted(payload["data"], key=lambda row: int(row["index"]))
            for row in data:
                all_vecs.append([float(x) for x in row["embedding"]])
            usage = payload.get("usage") or {}
            total_tokens += int(usage.get("total_tokens") or usage.get("prompt_tokens") or 0)
        return EmbedResult(vectors=all_vecs, tokens_used=total_tokens)

    async def close(self) -> None:
        await self._client.aclose()


class HTTPRerankerClient:
    """OpenAI/Jina/SiliconFlow-compatible /v1/rerank client (connects to local Modal rerank server)."""

    def __init__(
        self,
        *,
        model: str,
        base_url: str = "http://127.0.0.1:8002/v1",
        api_key: str = "EMPTY",
        timeout_seconds: float = 60.0,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._client = httpx.AsyncClient(timeout=timeout_seconds, trust_env=False)

    async def rerank(
        self,
        query: str,
        documents: Sequence[str],
        *,
        top_n: int | None = None,
    ) -> list[tuple[int, float]]:
        if not documents:
            return []
        body: dict[str, Any] = {
            "model": self.model,
            "query": query,
            "documents": list(documents),
        }
        if top_n is not None:
            body["top_n"] = top_n
        resp = await self._client.post(
            f"{self.base_url}/rerank",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json=body,
        )
        resp.raise_for_status()
        payload = resp.json()
        results = payload.get("results") or []
        ranked = [
            (int(r["index"]), float(r.get("relevance_score", r.get("score", 0.0))))
            for r in results
        ]
        ranked.sort(key=lambda item: item[1], reverse=True)
        return ranked

    async def close(self) -> None:
        await self._client.aclose()


class OpenAIGeneratorClient:
    """Streaming OpenAI-compatible /v1/chat/completions client measuring exact TTFT and usage."""

    def __init__(
        self,
        *,
        model: str,
        base_url: str = "http://127.0.0.1:8001/v1",
        api_key: str = "EMPTY",
        timeout_seconds: float = 120.0,
        seed: int = 42,
    ) -> None:
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.seed = seed
        self._client = httpx.AsyncClient(timeout=timeout_seconds, trust_env=False)

    async def generate(
        self,
        messages: Sequence[dict[str, str]],
        *,
        max_tokens: int = 512,
        temperature: float = 0.0,
    ) -> GenerationResult:
        t0 = time.perf_counter()
        first_token_ms: float | None = None
        pieces: list[str] = []
        prompt_tokens = 0
        completion_tokens = 0
        total_tokens = 0

        req_body: dict[str, Any] = {
            "model": self.model,
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "seed": self.seed,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        async with self._client.stream(
            "POST",
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json=req_body,
        ) as resp:
            resp.raise_for_status()
            async for raw_line in resp.aiter_lines():
                line = raw_line.strip()
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    event = json.loads(data_str)
                except json.JSONDecodeError:
                    continue
                usage = event.get("usage")
                if isinstance(usage, dict):
                    prompt_tokens = int(usage.get("prompt_tokens") or prompt_tokens)
                    completion_tokens = int(usage.get("completion_tokens") or completion_tokens)
                    total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
                choices = event.get("choices") or []
                if choices:
                    delta = choices[0].get("delta") or {}
                    token_text = delta.get("content")
                    if token_text:
                        if first_token_ms is None:
                            first_token_ms = (time.perf_counter() - t0) * 1000.0
                        pieces.append(str(token_text))

        total_ms = (time.perf_counter() - t0) * 1000.0
        if total_tokens == 0:
            total_tokens = prompt_tokens + completion_tokens
        return GenerationResult(
            text="".join(pieces).strip(),
            first_token_ms=round(first_token_ms, 2) if first_token_ms is not None else round(total_ms, 2),
            total_ms=round(total_ms, 2),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        )

    async def complete(
        self,
        messages: Sequence[dict[str, str]],
        *,
        max_tokens: int = 512,
        temperature: float = 0.0,
        json_mode: bool = False,
    ) -> GenerationResult:
        """Non-streaming completion for high-throughput concurrent KG/summary ingestion."""
        t0 = time.perf_counter()
        req_body: dict[str, Any] = {
            "model": self.model,
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "seed": self.seed,
            "stream": False,
        }
        if json_mode:
            req_body["response_format"] = {"type": "json_object"}
        resp = await self._client.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json=req_body,
        )
        if json_mode and resp.status_code == 400:
            req_body.pop("response_format", None)
            resp = await self._client.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=req_body,
            )
        resp.raise_for_status()
        payload = resp.json()
        total_ms = (time.perf_counter() - t0) * 1000.0
        choices = payload.get("choices") or []
        text = ""
        if choices:
            msg = choices[0].get("message") or {}
            text = str(msg.get("content") or "").strip()
        usage = payload.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
        return GenerationResult(
            text=text,
            first_token_ms=round(total_ms, 2),
            total_ms=round(total_ms, 2),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        )

    async def close(self) -> None:
        await self._client.aclose()


# ---------------------------------------------------------------------------
# Vector Store Implementations (Local Qdrant REST + In-Memory Cosine)
# ---------------------------------------------------------------------------
def _l2_normalize(vec: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec))
    if norm <= 1e-12:
        return [0.0 for _ in vec]
    return [x / norm for x in vec]


class InMemoryVectorStore:
    """Pure in-memory normalized cosine vector store for fast local unit tests."""

    def __init__(self) -> None:
        self._collections: dict[str, list[tuple[Chunk, list[float]]]] = {}

    async def reset_collection(self, collection_name: str, vector_size: int) -> None:
        del vector_size
        self._collections[collection_name] = []

    async def upsert(self, collection_name: str, chunks: Sequence[Chunk], vectors: Sequence[list[float]]) -> None:
        bucket = self._collections.setdefault(collection_name, [])
        for ch, vec in zip(chunks, vectors, strict=True):
            bucket.append((ch, _l2_normalize(vec)))

    async def search(self, collection_name: str, query_vector: Sequence[float], limit: int) -> list[tuple[Chunk, float]]:
        q = _l2_normalize(query_vector)
        scored = [
            (ch, sum(a * b for a, b in zip(q, vec, strict=True)))
            for ch, vec in self._collections.get(collection_name, [])
        ]
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:limit]

    async def close(self) -> None:
        self._collections.clear()


class QdrantVectorStore:
    """Local Qdrant HTTP REST vector store (loopback 127.0.0.1:6333 on Modal)."""

    def __init__(self, *, url: str = "http://127.0.0.1:6333", timeout_seconds: float = 60.0) -> None:
        self.url = url.rstrip("/")
        self._client = httpx.AsyncClient(timeout=timeout_seconds, trust_env=False)
        self._chunk_lookup: dict[str, dict[str, Chunk]] = {}

    async def reset_collection(self, collection_name: str, vector_size: int) -> None:
        await self._client.delete(f"{self.url}/collections/{collection_name}")
        resp = await self._client.put(
            f"{self.url}/collections/{collection_name}",
            json={"vectors": {"size": vector_size, "distance": "Cosine"}},
        )
        resp.raise_for_status()
        self._chunk_lookup[collection_name] = {}

    async def upsert(self, collection_name: str, chunks: Sequence[Chunk], vectors: Sequence[list[float]]) -> None:
        lookup = self._chunk_lookup.setdefault(collection_name, {})
        batch_size = 128
        for start in range(0, len(chunks), batch_size):
            points = []
            for ch, vec in zip(
                chunks[start : start + batch_size],
                vectors[start : start + batch_size],
                strict=True,
            ):
                pid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{collection_name}:{ch.chunk_id}"))
                lookup[pid] = ch
                points.append(
                    {
                        "id": pid,
                        "vector": vec,
                        "payload": {"chunk_id": ch.chunk_id, "doc_id": ch.doc_id, "text": ch.text},
                    }
                )
            resp = await self._client.put(
                f"{self.url}/collections/{collection_name}/points?wait=true",
                json={"points": points},
            )
            resp.raise_for_status()

    async def search(self, collection_name: str, query_vector: Sequence[float], limit: int) -> list[tuple[Chunk, float]]:
        resp = await self._client.post(
            f"{self.url}/collections/{collection_name}/points/search",
            json={"vector": list(query_vector), "limit": limit, "with_payload": True},
        )
        resp.raise_for_status()
        hits = resp.json().get("result") or []
        lookup = self._chunk_lookup.get(collection_name, {})
        out: list[tuple[Chunk, float]] = []
        for h in hits:
            pid = str(h["id"])
            score = float(h.get("score", 0.0))
            if pid in lookup:
                out.append((lookup[pid], score))
            else:
                pl = h.get("payload") or {}
                out.append(
                    (
                        Chunk(
                            chunk_id=str(pl.get("chunk_id") or pid),
                            doc_id=str(pl.get("doc_id") or ""),
                            text=str(pl.get("text") or ""),
                            index=0,
                        ),
                        score,
                    )
                )
        return out

    async def close(self) -> None:
        await self._client.aclose()


def query_gpu_peak_vram_gb() -> float | None:
    """Read current CUDA peak memory allocation in GB if PyTorch CUDA is available."""
    try:
        import torch  # type: ignore[import-not-found]

        if torch.cuda.is_available():
            return round(torch.cuda.max_memory_allocated() / (1024**3), 3)
    except Exception:
        pass
    try:
        import subprocess

        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            mib = max(float(line.strip()) for line in proc.stdout.splitlines() if line.strip())
            return round(mib / 1024.0, 3)
    except Exception:
        pass
    return None
