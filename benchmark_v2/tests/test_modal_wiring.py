"""Unit & wiring tests for the Modal Embed/Rerank FastAPI server and Modal app path resolution."""

from __future__ import annotations

import asyncio

import httpx

from benchmark_v2.modal_runner.local_embed_rerank_server import create_app


class _FakeEmbedder:
    def encode(self, texts: list[str], *, dimensions: int | None = None) -> list[list[float]]:
        dim = dimensions or 4
        return [[1.0 / dim] * dim for _ in texts]

    def count_tokens(self, texts: list[str]) -> int:
        return sum(len(t.split()) for t in texts)


class _FakeReranker:
    def score(self, query: str, documents: list[str]) -> list[float]:
        q = query.lower()
        return [1.0 if q in d.lower() else 0.1 for d in documents]


def test_local_embed_rerank_server_endpoints() -> None:
    app = create_app(
        embedder=_FakeEmbedder(),
        reranker=_FakeReranker(),
        embed_model_name="Qwen/Qwen3-Embedding-0.6B",
        rerank_model_name="BAAI/bge-reranker-v2-m3",
    )

    async def _run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            h = await client.get("/health")
            assert h.status_code == 200
            assert h.json()["status"] == "ok"

            emb = await client.post(
                "/v1/embeddings",
                json={"model": "Qwen/Qwen3-Embedding-0.6B", "input": ["hello world", "second doc"], "dimensions": 3},
            )
            assert emb.status_code == 200
            edata = emb.json()
            assert len(edata["data"]) == 2
            assert len(edata["data"][0]["embedding"]) == 3
            assert edata["usage"]["total_tokens"] == 4

            rr = await client.post(
                "/v1/rerank",
                json={"query": "alpha", "documents": ["unrelated text", "contains alpha keyword"], "top_n": 2},
            )
            assert rr.status_code == 200
            rdata = rr.json()["results"]
            assert rdata[0]["index"] == 1
            assert rdata[0]["relevance_score"] > rdata[1]["relevance_score"]

            rst = await client.post("/reset_peak_vram")
            assert rst.status_code == 200

    asyncio.run(_run())


def test_modal_app_resolves_sag_api_root_cleanly() -> None:
    import pytest

    pytest.importorskip("modal")
    from benchmark_v2.modal_runner.modal_app import DATASET_LOCAL_ROOT, resolve_sag_api_root

    sag_root = resolve_sag_api_root()
    assert (sag_root / "pyproject.toml").is_file()
    assert (sag_root / "sag_api" / "main.py").is_file()
    assert (DATASET_LOCAL_ROOT / "benchmark_v2" / "runner.py").is_file()
