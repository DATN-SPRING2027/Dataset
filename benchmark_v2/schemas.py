"""Typed data models for Clean RAG & SAG Benchmark Suite v2."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from typing import Any


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class CorpusDocument:
    """Single clean corpus document materialized strictly from source data (never eval files)."""

    doc_id: str
    title: str
    content: str
    source_path: str
    metadata: dict[str, Any] = field(default_factory=dict)
    sha256: str = ""

    def __post_init__(self) -> None:
        if not self.sha256:
            object.__setattr__(self, "sha256", sha256_text(self.content))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EvalQuestion:
    """Single evaluation query isolated from corpus construction."""

    question_id: str
    dataset_key: str
    question: str
    gold_doc_ids: tuple[str, ...]
    tier: str = "single_hop"
    subset: str = "default"
    split: str = "all"
    review_status: str = "unrecorded"
    ground_truth_answer: str = ""
    must_include_terms: tuple[str, ...] = ()
    must_not_cite: tuple[str, ...] = ()
    unanswerable: bool = False
    expected_abstain: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def should_abstain(self) -> bool:
        return bool(self.unanswerable or self.expected_abstain)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["gold_doc_ids"] = list(self.gold_doc_ids)
        d["must_include_terms"] = list(self.must_include_terms)
        d["must_not_cite"] = list(self.must_not_cite)
        return d


@dataclass
class CleanDataset:
    """Immutable clean corpus + isolated evaluation queries + provenance digests."""

    dataset_key: str
    name: str
    language: str
    split: str
    documents: list[CorpusDocument]
    questions: list[EvalQuestion]
    acl_deny_cases: list[dict[str, Any]] = field(default_factory=list)
    corpus_sha256: str = ""
    questions_sha256: str = ""
    provenance: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.corpus_sha256:
            h = hashlib.sha256()
            for doc in sorted(self.documents, key=lambda d: d.doc_id):
                h.update(doc.doc_id.encode("utf-8"))
                h.update(b"\0")
                h.update(doc.sha256.encode("utf-8"))
                h.update(b"\0")
            self.corpus_sha256 = h.hexdigest()
        if not self.questions_sha256:
            h = hashlib.sha256()
            for q in sorted(self.questions, key=lambda item: item.question_id):
                h.update(q.question_id.encode("utf-8"))
                h.update(b"\0")
                h.update(q.question.encode("utf-8"))
                h.update(b"\0")
                h.update(",".join(sorted(q.gold_doc_ids)).encode("utf-8"))
                h.update(b"\0")
            self.questions_sha256 = h.hexdigest()


@dataclass
class IngestStats:
    """Measured ingestion cost, throughput, and peak GPU memory for one system."""

    system_name: str
    dataset_key: str
    doc_count: int
    chunk_count: int
    elapsed_seconds: float
    docs_per_second: float
    embedding_tokens: int = 0
    llm_tokens: int = 0
    peak_vram_gb: float | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class QueryMeasurement:
    """Raw, unfiltered system output and timing telemetry for one query."""

    question_id: str
    system_name: str
    ranked_doc_ids: list[str]
    retrieved_chunks: list[dict[str, Any]]
    answer: str
    answer_citations: list[str]
    refused: bool
    refusal_reason: str | None = None
    retrieval_latency_ms: float = 0.0
    first_token_ms: float | None = None
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    embedding_tokens: int = 0
    total_tokens: int = 0
    error: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class HardwareSpec:
    """Pinned hardware & software provenance for reproducible single-node runs."""

    platform: str
    gpu_name: str | None
    gpu_vram_gb: float | None
    cpu_count: int
    ram_gb: float | None
    python_version: str
    cuda_version: str | None = None
    vllm_version: str | None = None
    qdrant_mode: str = "local_loopback"
    postgres_mode: str = "local_loopback"
    dataset_git_sha: str = ""
    sag_git_sha: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
