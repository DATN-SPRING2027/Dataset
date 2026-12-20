"""Loopback GPU Embedding + Cross-Encoder Reranker HTTP Server for Modal Benchmark v2.

Serves both baselines (S1..S4) and SAG Engine over identical loopback endpoints:
- POST /v1/embeddings  (OpenAI-compatible, L2-normalized, exact token counts)
- POST /v1/rerank      (Jina/SiliconFlow-compatible Cross-Encoder reranking)
- POST /reset_peak_vram
- GET  /health
"""

from __future__ import annotations

import argparse
import os
import threading
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, Field


class EmbeddingRequest(BaseModel):
    model: str = ""
    input: str | list[str]
    dimensions: int | None = None


class RerankRequest(BaseModel):
    model: str = ""
    query: str
    documents: list[str]
    top_n: int | None = Field(default=None, ge=1)


def create_app(
    *,
    embedder: Any,
    reranker: Any,
    embed_model_name: str,
    rerank_model_name: str,
) -> FastAPI:
    app = FastAPI(title="Benchmark v2 Local GPU Embed + Rerank Server")
    gpu_lock = threading.Lock()

    @app.get("/health")
    def health() -> dict[str, Any]:
        peak_gb = None
        try:
            import torch  # type: ignore[import-not-found]

            if torch.cuda.is_available():
                peak_gb = round(torch.cuda.max_memory_allocated() / (1024**3), 3)
        except Exception:
            pass
        return {
            "status": "ok",
            "embed_model": embed_model_name,
            "rerank_model": rerank_model_name,
            "peak_vram_gb": peak_gb,
        }

    @app.post("/reset_peak_vram")
    def reset_peak_vram() -> dict[str, str]:
        try:
            import torch  # type: ignore[import-not-found]

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
                torch.cuda.reset_peak_memory_stats()
        except Exception:
            pass
        return {"status": "reset"}

    @app.post("/v1/embeddings")
    def embeddings(req: EmbeddingRequest) -> dict[str, Any]:
        texts = [req.input] if isinstance(req.input, str) else list(req.input)
        cleaned = [str(t) if str(t).strip() else " " for t in texts]
        with gpu_lock:
            vectors = embedder.encode(cleaned, dimensions=req.dimensions)
            tokens = embedder.count_tokens(cleaned)
        return {
            "object": "list",
            "model": req.model or embed_model_name,
            "data": [
                {"object": "embedding", "index": idx, "embedding": vec}
                for idx, vec in enumerate(vectors)
            ],
            "usage": {"prompt_tokens": tokens, "total_tokens": tokens},
        }

    @app.post("/v1/rerank")
    def rerank(req: RerankRequest) -> dict[str, Any]:
        if not req.documents:
            return {"model": req.model or rerank_model_name, "results": []}
        with gpu_lock:
            scores = reranker.score(req.query, req.documents)
        indexed = sorted(enumerate(scores), key=lambda pair: pair[1], reverse=True)
        if req.top_n is not None:
            indexed = indexed[: req.top_n]
        return {
            "model": req.model or rerank_model_name,
            "results": [
                {"index": idx, "relevance_score": float(score)}
                for idx, score in indexed
            ],
        }

    return app


class _GPUSentenceTransformerWrapper:
    def __init__(self, model_name: str, device: str = "cuda") -> None:
        import torch  # type: ignore[import-not-found]
        from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]

        self._torch = torch
        dtype = torch.float16 if device.startswith("cuda") else torch.float32
        self._model = SentenceTransformer(
            model_name,
            device=device,
            trust_remote_code=True,
            model_kwargs={"torch_dtype": dtype},
        )
        self._tokenizer = self._model.tokenizer

    def encode(self, texts: list[str], *, dimensions: int | None = None) -> list[list[float]]:
        import numpy as np  # type: ignore[import-not-found]

        with self._torch.inference_mode():
            arr = self._model.encode(
                texts,
                batch_size=32,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
        if dimensions is not None and dimensions < arr.shape[1]:
            arr = arr[:, :dimensions]
            norms = np.linalg.norm(arr, axis=1, keepdims=True)
            norms = np.where(norms > 1e-12, norms, 1.0)
            arr = arr / norms
        return arr.astype(float).tolist()

    def count_tokens(self, texts: list[str]) -> int:
        try:
            enc = self._tokenizer(texts, add_special_tokens=False, truncation=False)
            return sum(len(ids) for ids in enc["input_ids"])
        except Exception:
            return sum(max(1, len(t) // 4) for t in texts)


class _GPUCrossEncoderWrapper:
    def __init__(self, model_name: str, device: str = "cuda") -> None:
        import torch  # type: ignore[import-not-found]
        from sentence_transformers import CrossEncoder  # type: ignore[import-not-found]

        self._torch = torch
        dtype = torch.float16 if device.startswith("cuda") else torch.float32
        self._model = CrossEncoder(
            model_name,
            device=device,
            trust_remote_code=True,
            automodel_args={"torch_dtype": dtype},
        )

    def score(self, query: str, documents: list[str]) -> list[float]:
        pairs = [[query, doc] for doc in documents]
        with self._torch.inference_mode():
            raw = self._model.predict(pairs, batch_size=32, show_progress_bar=False)
        return [float(x) for x in raw]


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--embed-model", default=os.getenv("BENCH_EMBED_MODEL", "Qwen/Qwen3-Embedding-0.6B"))
    parser.add_argument("--rerank-model", default=os.getenv("BENCH_RERANK_MODEL", "BAAI/bge-reranker-v2-m3"))
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8002)
    args = parser.parse_args()

    print(f"[EmbedRerankServer] Loading embedder={args.embed_model} on {args.device}...", flush=True)
    embedder = _GPUSentenceTransformerWrapper(args.embed_model, device=args.device)
    print(f"[EmbedRerankServer] Loading reranker={args.rerank_model} on {args.device}...", flush=True)
    reranker = _GPUCrossEncoderWrapper(args.rerank_model, device=args.device)
    app = create_app(
        embedder=embedder,
        reranker=reranker,
        embed_model_name=args.embed_model,
        rerank_model_name=args.rerank_model,
    )
    print(f"[EmbedRerankServer] Ready on http://{args.host}:{args.port}", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
