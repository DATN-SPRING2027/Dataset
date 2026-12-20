"""Controlled RAG baseline systems and real SAG ablation adapters."""

from __future__ import annotations

from benchmark_v2.systems.base import (
    BenchmarkSystem,
    Chunk,
    EmbedderClient,
    GeneratorClient,
    HTTPRerankerClient,
    InMemoryVectorStore,
    OpenAIEmbedderClient,
    OpenAIGeneratorClient,
    QdrantVectorStore,
    RerankerClient,
    VectorStore,
)
from benchmark_v2.systems.baselines import (
    BM25RAGSystem,
    DenseRAGSystem,
    HybridRerankRAGSystem,
    HybridRRFRAGSystem,
    VanillaRAGSystem,
)
from benchmark_v2.systems.sag_adapter import SAGBenchmarkSystem, SAGProfile

__all__ = [
    "BM25RAGSystem",
    "BenchmarkSystem",
    "Chunk",
    "DenseRAGSystem",
    "EmbedderClient",
    "GeneratorClient",
    "HTTPRerankerClient",
    "HybridRRFRAGSystem",
    "HybridRerankRAGSystem",
    "InMemoryVectorStore",
    "OpenAIEmbedderClient",
    "OpenAIGeneratorClient",
    "QdrantVectorStore",
    "RerankerClient",
    "SAGBenchmarkSystem",
    "SAGProfile",
    "VanillaRAGSystem",
    "VectorStore",
]
