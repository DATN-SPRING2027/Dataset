"""Real SAG Engine adapter supporting clean ablation profiles on local loopback infrastructure.

Profiles (configured strictly via genuine SAG settings — ZERO monkeypatching):
- SAG_base       : SearchUnit hybrid (Qdrant + BM25), KnowledgeWorker/Graph/Tree OFF, Decision Router OFF, fixed top_k
- SAG_graph_tree : Full Phase 5A FOUNDATION (E0/E1 + DenseGraph + Leiden Tree), Decision Router OFF, fixed top_k
- SAG_full       : Full Phase 5A FOUNDATION + Live Local LLM Unified Decision Router (loopback vLLM), adaptive top_k

Strict anti-gaming invariants:
- ZERO post-hoc oracle filtering (`ineligible_lids` never applied).
- ZERO score-gap trimming (`s0 - 0.08` never applied).
- ZERO citation backfill (`retrieved[0]` never copied when LLM emitted no citation).
- ZERO cache replay across configurations.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import socket
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx

from benchmark_v2.metrics.ir import deduplicate_ranked_docs
from benchmark_v2.schemas import CleanDataset, EvalQuestion, IngestStats, QueryMeasurement
from benchmark_v2.systems.base import query_gpu_peak_vram_gb

SAGProfileName = Literal["SAG_base", "SAG_graph_tree", "SAG_prod", "SAG_full"]


@dataclass(frozen=True)
class SAGProfile:
    name: SAGProfileName
    knowledge_worker_enabled: bool
    search_tree_route_min_docs: int
    decision_provider: Literal["disabled", "llm"]
    use_adaptive_top_k: bool
    conflict_resolution_job_enabled: bool
    description: str


SAG_PROFILES: dict[SAGProfileName, SAGProfile] = {
    "SAG_base": SAGProfile(
        name="SAG_base",
        knowledge_worker_enabled=False,
        search_tree_route_min_docs=999_999,
        decision_provider="disabled",
        use_adaptive_top_k=False,
        conflict_resolution_job_enabled=False,
        description="SAG SearchUnit hybrid only (no DenseGraph/Leiden Tree, no Pre-Retrieve router, fixed Top-K)",
    ),
    "SAG_graph_tree": SAGProfile(
        name="SAG_graph_tree",
        knowledge_worker_enabled=True,
        search_tree_route_min_docs=0,
        decision_provider="disabled",
        use_adaptive_top_k=False,
        conflict_resolution_job_enabled=False,
        description="SAG + Phase 5A FOUNDATION (E0/E1 + DenseGraph + Leiden Tree), fixed Top-K, no Pre-Retrieve router",
    ),
    "SAG_prod": SAGProfile(
        name="SAG_prod",
        knowledge_worker_enabled=True,
        search_tree_route_min_docs=0,
        decision_provider="disabled",
        use_adaptive_top_k=False,
        conflict_resolution_job_enabled=False,
        description="Production SAG (config.py default: Phase 5A E0/E1 + DenseGraph + Leiden Tree + Propagation v2, router disabled)",
    ),
    "SAG_full": SAGProfile(
        name="SAG_full",
        knowledge_worker_enabled=True,
        search_tree_route_min_docs=0,
        decision_provider="llm",
        use_adaptive_top_k=True,
        conflict_resolution_job_enabled=False,
        description="Full SAG (Phase 5A DenseGraph + Leiden Tree + Live Local LLM Pre-Retrieve Router & qsp-v2)",
    ),
}


def _parse_sse_frame(raw_frame: str) -> tuple[str | None, Any]:
    event_name: str | None = None
    data_lines: list[str] = []
    for line in raw_frame.splitlines():
        if line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].strip())
    if not data_lines:
        return event_name, None
    raw_data = "\n".join(data_lines)
    try:
        return event_name, json.loads(raw_data)
    except json.JSONDecodeError:
        return event_name, raw_data


class SAGBenchmarkSystem:
    """Runs the real `sag_api.main:app` FastAPI server in-process on a loopback TCP socket."""

    def __init__(
        self,
        *,
        profile_name: SAGProfileName,
        database_url: str,
        qdrant_url: str,
        llm_base_url: str,
        llm_model: str,
        embedding_base_url: str,
        embedding_model: str,
        embedding_dimensions: int = 1024,
        llm_api_key: str = "EMPTY",
        embedding_api_key: str = "EMPTY",
        bff_service_token: str = "bench-v2-local-bff-service-token-0123456789abcdef",
        organization_id: str = "BENCH-V2-ORG",
        user_id: str = "be0c40020000000000000001",
        max_answer_tokens: int = 512,
        query_timeout_seconds: float = 120.0,
    ) -> None:
        self.profile = SAG_PROFILES[profile_name]
        self.name = profile_name
        self._database_url = database_url
        self._qdrant_url = qdrant_url
        self._llm_base_url = llm_base_url
        self._llm_model = llm_model
        self._embedding_base_url = embedding_base_url
        self._embedding_model = embedding_model
        self._embedding_dimensions = embedding_dimensions
        self._llm_api_key = llm_api_key
        self._embedding_api_key = embedding_api_key
        self._bff_service_token = bff_service_token
        self._organization_id = organization_id
        self._user_id = user_id
        self._max_answer_tokens = max_answer_tokens
        self._query_timeout_seconds = query_timeout_seconds

        self._project_id = ""
        self._source_id = ""
        self._documents: dict[str, str] = {}  # sag_document_id -> logical doc_id
        self._base_url = ""
        self._auth_header = ""
        self._server: Any = None
        self._server_task: asyncio.Task[Any] | None = None
        self._lifespan_cm: Any = None
        self._socket: socket.socket | None = None
        self._http: httpx.AsyncClient | None = None
        self._tmpdir: tempfile.TemporaryDirectory[str] | None = None

    def _apply_settings(self, upload_dir: Path) -> None:
        from sag_api.core.config import settings

        settings.debug = False
        settings.database_url = self._database_url
        settings.sag_vector_provider = "qdrant"
        settings.sag_qdrant_url = self._qdrant_url
        settings.sag_qdrant_api_key = None
        settings.llm_provider = "openai"
        settings.llm_base_url = self._llm_base_url
        settings.llm_api_key = self._llm_api_key or "sk-benchv2-local"
        settings.llm_model = self._llm_model
        settings.llm_temperature = 0.0
        # Never clamp global llm_max_tokens to 512: SAG uses structured JSON for
        # search synthesis and decision routing which truncates under 512 tokens.
        settings.llm_max_tokens = max(2048, self._max_answer_tokens)
        settings.llm_context_window = 16384
        settings.llm_max_retries = 1
        settings.llm_structured_output_mode = "auto"
        settings.embedding_base_url = self._embedding_base_url
        settings.embedding_api_key = self._embedding_api_key or "sk-benchv2-local"
        settings.embedding_model = self._embedding_model
        settings.embedding_dimensions = self._embedding_dimensions
        settings.embedding_concurrency = 6
        settings.auth_mode = "continuum"
        settings.bff_service_token = self._bff_service_token
        settings.knowledge_worker_enabled = self.profile.knowledge_worker_enabled
        settings.knowledge_concurrency = 8
        settings.knowledge_queue_capacity = 512
        settings.conflict_resolution_job_enabled = self.profile.conflict_resolution_job_enabled
        settings.search_tree_route_min_docs = self.profile.search_tree_route_min_docs
        settings.decision_provider = self.profile.decision_provider
        if self.profile.decision_provider == "llm":
            settings.decision_model = self._llm_model
        settings.search_route_decision_cache_enabled = False  # Never reuse route cache across runs
        settings.document_event_extraction_enabled = False
        settings.upload_dir = str(upload_dir)
        settings.data_dir = str(upload_dir.parent / "data")

    async def _start_server(self) -> None:
        import uvicorn

        self._tmpdir = tempfile.TemporaryDirectory(prefix=f"sag_bench_{self.name}_")
        upload_dir = Path(self._tmpdir.name) / "uploads"
        upload_dir.mkdir(parents=True, exist_ok=True)
        os.environ["SAG_DATA_DIR"] = str(Path(self._tmpdir.name) / "data")

        self._apply_settings(upload_dir)

        from sag_api.main import app

        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.bind(("127.0.0.1", 0))
        port = self._socket.getsockname()[1]
        self._base_url = f"http://127.0.0.1:{port}"

        self._lifespan_cm = app.router.lifespan_context(app)
        await self._lifespan_cm.__aenter__()
        # Re-apply benchmark settings after lifespan startup in case .env defaults re-hydrated.
        self._apply_settings(upload_dir)

        config = uvicorn.Config(
            app,
            log_level="warning",
            access_log=False,
            lifespan="off",
            timeout_graceful_shutdown=5,
        )
        self._server = uvicorn.Server(config)
        self._server_task = asyncio.create_task(self._server.serve(sockets=[self._socket]))
        while not self._server.started:
            if self._server_task.done():
                await self._server_task
                raise RuntimeError(f"SAG server failed to start for {self.name}")
            await asyncio.sleep(0.05)

        self._http = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=self._query_timeout_seconds,
            trust_env=False,
        )
        await self._login()

    async def _login(self) -> None:
        assert self._http is not None
        resp = await self._http.post(
            "/api/v1/auth/continuum-login",
            headers={
                "X-SAG-BFF-Service-Token": self._bff_service_token,
                "X-Continuum-User-Id": self._user_id,
                "X-Continuum-Name": "Benchmark V2 Runner",
                "X-Continuum-Organization-Id": self._organization_id,
                "X-Continuum-Project-Id": self._project_id,
            },
            json={"displayName": "Benchmark V2 Runner"},
        )
        if not resp.is_success:
            raise RuntimeError(f"[{self.name}] continuum-login failed ({resp.status_code}): {resp.text}")
        self._auth_header = f"Bearer {resp.json()['access_token']}"

    async def _wait_for_ready(self, expected_docs: int) -> dict[str, Any]:
        from datetime import UTC, datetime

        from sag_api.core.db import SessionLocal
        from sag_api.db.models import Job
        from sag_api.enums import JobType
        from sqlalchemy import select, text

        t_wait = time.perf_counter()
        last_log = t_wait
        tree_idle_since: float | None = None
        deadline = t_wait + 1800.0
        while time.perf_counter() < deadline:
            async with SessionLocal() as session:
                params = {
                    "project": self._project_id,
                    "tenant": self._organization_id,
                    "now": datetime.now(UTC),
                }
                versions = (
                    await session.execute(
                        text(
                            "SELECT d.status, v.search_status, v.knowledge_status "
                            "FROM documents d JOIN document_versions v ON v.document_id = d.id "
                            "WHERE d.project_id = :project AND d.tenant_id = :tenant"
                        ),
                        params,
                    )
                ).mappings().all()

                if any(v["status"] == "FAILED" for v in versions):
                    raise RuntimeError(f"[{self.name}] SAG document ingestion FAILED")

                n_sr = sum(1 for v in versions if v["search_status"] in ("READY", "SEARCH_READY"))
                search_ready = len(versions) == expected_docs and n_sr == expected_docs

                if not self.profile.knowledge_worker_enabled:
                    if search_ready:
                        return {
                            "documents": len(versions),
                            "mode": "search_only",
                            "conflict_resolution_job_enabled": self.profile.conflict_resolution_job_enabled,
                        }
                    if time.perf_counter() - last_log >= 10.0:
                        last_log = time.perf_counter()
                        print(
                            f"  [{self.name}] Ingest progress ({last_log - t_wait:.0f}s): "
                            f"search_ready={n_sr}/{expected_docs}",
                            flush=True,
                        )
                else:
                    n_dr = sum(1 for v in versions if v["knowledge_status"] == "DATA_READY")
                    all_data_ready = search_ready and n_dr == expected_docs
                    k_jobs = (
                        await session.execute(
                            text(
                                "SELECT j.kind, j.status FROM knowledge_jobs j "
                                "JOIN document_versions v ON v.id = j.document_version_id "
                                "JOIN documents d ON d.id = v.document_id "
                                "WHERE d.project_id = :project AND d.tenant_id = :tenant"
                            ),
                            params,
                        )
                    ).mappings().all()
                    active_k_count = sum(1 for j in k_jobs if j["status"] in ("QUEUED", "RUNNING", "RETRY"))
                    active_k = active_k_count > 0
                    if any(j["kind"] == "FOUNDATION" and j["status"] in ("FAILED", "EXPIRED") for j in k_jobs):
                        raise RuntimeError(f"[{self.name}] SAG FOUNDATION knowledge job failed")

                    trees = (
                        await session.execute(
                            text("SELECT status, manifest_json FROM tree_manifests WHERE project_id = :project"),
                            {"project": self._project_id},
                        )
                    ).mappings().all()
                    current_units = (
                        await session.execute(
                            text(
                                "SELECT u.id, u.checksum FROM knowledge_units u "
                                "JOIN document_versions v ON v.id = u.document_version_id "
                                "JOIN documents d ON d.id = v.document_id "
                                "WHERE u.project_id = :project AND u.tenant_id = :tenant AND u.is_current = true "
                                "AND d.is_active = true AND v.search_status IN ('READY','SEARCH_READY') "
                                "AND v.knowledge_status = 'DATA_READY' ORDER BY u.id"
                            ),
                            params,
                        )
                    ).all()
                    inputs = [[row.id, row.checksum] for row in current_units]
                    tree_ok = bool(inputs) and any(
                        t["status"] == "ACTIVE" and (t["manifest_json"] or {}).get("knowledge_inputs") == inputs
                        for t in trees
                    )
                    proj_jobs = (
                        await session.execute(
                            select(Job.status, Job.payload).where(
                                Job.type == JobType.REBUILD_UNIVERSE_TREE,
                                Job.payload["tenant_id"].as_string() == self._organization_id,
                            )
                        )
                    ).mappings().all()
                    proj_tree_jobs = [
                        r
                        for r in proj_jobs
                        if self._project_id in ((r["payload"] or {}).get("project_ids") or [])
                    ]
                    tree_active = any(
                        getattr(r["status"], "value", r["status"]) in ("queued", "running")
                        for r in proj_tree_jobs
                    )
                    tree_terminal = [
                        getattr(r["status"], "value", r["status"])
                        for r in proj_tree_jobs
                        if getattr(r["status"], "value", r["status"]) in ("succeeded", "failed", "canceled")
                    ]
                    if all_data_ready and not active_k and not tree_active and tree_ok:
                        return {
                            "documents": len(versions),
                            "knowledge_units": len(inputs),
                            "mode": "foundation_graph_tree",
                            "tree_published": True,
                            "tree_status": "active",
                            "conflict_resolution_job_enabled": self.profile.conflict_resolution_job_enabled,
                        }
                    if all_data_ready and not active_k and not tree_active and not tree_ok:
                        if tree_idle_since is None:
                            tree_idle_since = time.perf_counter()
                        grace_s = 3.0 if tree_terminal else 15.0
                        if time.perf_counter() - tree_idle_since >= grace_s:
                            status_label = (
                                f"rejected_or_empty_after_job({','.join(tree_terminal)})"
                                if tree_terminal
                                else "not_enqueued"
                            )
                            print(
                                f"  [{self.name}] WARNING: REBUILD_UNIVERSE_TREE finished without ACTIVE tree "
                                f"({status_label}); continuing with actual SAG runtime state.",
                                flush=True,
                            )
                            return {
                                "documents": len(versions),
                                "knowledge_units": len(inputs),
                                "mode": "foundation_graph_tree",
                                "tree_published": False,
                                "tree_status": status_label,
                                "conflict_resolution_job_enabled": self.profile.conflict_resolution_job_enabled,
                            }
                    else:
                        tree_idle_since = None
                    if time.perf_counter() - last_log >= 10.0:
                        last_log = time.perf_counter()
                        print(
                            f"  [{self.name}] Ingest progress ({last_log - t_wait:.0f}s): "
                            f"search_ready={n_sr}/{expected_docs} data_ready={n_dr}/{expected_docs} "
                            f"k_active={active_k_count} tree_active={tree_active} tree_ok={tree_ok}",
                            flush=True,
                        )
            await asyncio.sleep(0.5)
        raise TimeoutError(f"[{self.name}] Timed out waiting for SAG readiness")

    async def ingest(self, dataset: CleanDataset) -> IngestStats:
        t0 = time.perf_counter()
        self._project_id = hashlib.sha256(
            f"{self.name}:{dataset.dataset_key}:{uuid.uuid4().hex}".encode()
        ).hexdigest()[:24]
        self._documents = {}

        await self._start_server()
        assert self._http is not None

        from sag_api.core.db import SessionLocal
        from sqlalchemy import text

        for idx, doc in enumerate(dataset.documents, start=1):
            fname = f"{idx:04d}_{Path(doc.doc_id).name}"
            if not fname.endswith(".md"):
                fname += ".md"
            resp = await self._http.post(
                f"/api/v1/projects/{self._project_id}/documents/upload",
                headers={
                    "X-SAG-BFF-Service-Token": self._bff_service_token,
                    "X-Continuum-User-Id": self._user_id,
                    "X-Continuum-Organization-Id": self._organization_id,
                    "X-Continuum-Project-Id": self._project_id,
                    "X-Continuum-Security-Partition": self._project_id,
                    "Idempotency-Key": f"{self._project_id}-{idx}",
                },
                data={"logical_source_id": doc.doc_id},
                files={"file": (fname, doc.content.encode("utf-8"), "text/markdown")},
            )
            resp.raise_for_status()
            uploaded = resp.json()
            sag_doc_id = str(uploaded["document_id"])
            self._documents[sag_doc_id] = doc.doc_id
            if idx == 1:
                async with SessionLocal() as session:
                    src = (
                        await session.execute(
                            text("SELECT s.id FROM sources s JOIN documents d ON d.source_id = s.id WHERE d.id = :id"),
                            {"id": sag_doc_id},
                        )
                    ).one()
                    self._source_id = str(src.id)

        ready_meta = await self._wait_for_ready(len(dataset.documents))
        elapsed = max(1e-6, time.perf_counter() - t0)

        # Read SAG token ledger for ingestion
        emb_tok = 0
        llm_tok = 0
        try:
            await self._login()
            tok_resp = await self._http.get(
                f"/api/v1/projects/{self._project_id}/documents/token-usage",
                headers={"Authorization": self._auth_header},
            )
            if tok_resp.is_success:
                ing = (tok_resp.json().get("ingestion_and_knowledge") or {}).get("totals") or {}
                emb_tok = int(ing.get("embedding_input_tokens") or 0)
                llm_tok = int(ing.get("llm_input_tokens") or 0) + int(ing.get("llm_output_tokens") or 0)
        except Exception:
            pass

        return IngestStats(
            system_name=self.name,
            dataset_key=dataset.dataset_key,
            doc_count=len(dataset.documents),
            chunk_count=int(ready_meta.get("knowledge_units") or len(dataset.documents)),
            elapsed_seconds=round(elapsed, 4),
            docs_per_second=round(len(dataset.documents) / elapsed, 2),
            embedding_tokens=emb_tok,
            llm_tokens=llm_tok,
            peak_vram_gb=query_gpu_peak_vram_gb(),
            meta={"project_id": self._project_id, "profile": self.profile.description, **ready_meta},
        )

    async def query(self, question: EvalQuestion, *, top_k: int = 5) -> QueryMeasurement:
        assert self._http is not None
        await self._login()
        req_body: dict[str, Any] = {
            "query": question.question,
            "source_ids": [self._source_id],
        }
        if not self.profile.use_adaptive_top_k:
            req_body["top_k"] = top_k

        t0 = time.perf_counter()
        retrieval_ms: float | None = None
        first_token_ms: float | None = None
        final_payload: dict[str, Any] = {}
        error_msg: str | None = None

        try:
            async with self._http.stream(
                "POST",
                "/api/v1/search/stream",
                headers={"Authorization": self._auth_header, "Accept": "text/event-stream"},
                json=req_body,
            ) as resp:
                resp.raise_for_status()
                buf = ""
                async for chunk in resp.aiter_text():
                    buf = (buf + chunk).replace("\r\n", "\n")
                    while "\n\n" in buf:
                        frame, buf = buf.split("\n\n", 1)
                        ev_name, ev_data = _parse_sse_frame(frame)
                        if not ev_name or ev_data is None:
                            continue
                        now_ms = (time.perf_counter() - t0) * 1000.0
                        if ev_name == "result" and retrieval_ms is None:
                            retrieval_ms = now_ms
                            if isinstance(ev_data, dict):
                                final_payload.update(ev_data)
                        elif ev_name == "summary.delta" and first_token_ms is None:
                            first_token_ms = now_ms
                        elif ev_name == "completed" and isinstance(ev_data, dict):
                            final_payload.update(ev_data)
                        elif ev_name == "error":
                            error_msg = str(ev_data)
                if buf.strip():
                    ev_name, ev_data = _parse_sse_frame(buf)
                    if ev_name and ev_data is not None:
                        now_ms = (time.perf_counter() - t0) * 1000.0
                        if ev_name == "result" and retrieval_ms is None:
                            retrieval_ms = now_ms
                            if isinstance(ev_data, dict):
                                final_payload.update(ev_data)
                        elif ev_name == "summary.delta" and first_token_ms is None:
                            first_token_ms = now_ms
                        elif ev_name == "completed" and isinstance(ev_data, dict):
                            final_payload.update(ev_data)
                        elif ev_name == "error":
                            error_msg = str(ev_data)
                if not final_payload and error_msg is None:
                    error_msg = "Empty SSE payload received from /api/v1/search/stream"
        except Exception as exc:  # noqa: BLE001
            error_msg = f"{type(exc).__name__}: {exc}"

        total_ms = (time.perf_counter() - t0) * 1000.0
        if retrieval_ms is None:
            retrieval_ms = total_ms
        if first_token_ms is not None and first_token_ms < retrieval_ms:
            first_token_ms = retrieval_ms
        if first_token_ms is not None and first_token_ms > total_ms:
            first_token_ms = total_ms

        # RAW, UNFILTERED sections & citations directly from SAG response
        raw_sections = final_payload.get("sections") or []
        raw_citations = final_payload.get("citations") or []

        ranked_docs = deduplicate_ranked_docs(
            [self._documents.get(str(s.get("document_id") or ""), str(s.get("document_id") or "")) for s in raw_sections]
        )
        answer_citations = deduplicate_ranked_docs(
            [self._documents.get(str(c.get("document_id") or ""), str(c.get("document_id") or "")) for c in raw_citations]
        )
        retrieved_chunks = [
            {
                "chunk_id": str(s.get("id") or s.get("unit_id") or idx),
                "doc_id": self._documents.get(str(s.get("document_id") or ""), str(s.get("document_id") or "")),
                "text": str(s.get("content") or ""),
                "score": s.get("score"),
            }
            for idx, s in enumerate(raw_sections)
        ]

        q_tu = ((final_payload.get("stats") or {}).get("token_usage") or {}) if isinstance(final_payload, dict) else {}
        totals = (q_tu.get("totals") or {}) if isinstance(q_tu, dict) else {}
        prompt_tok = int(totals.get("llm_input_tokens") or 0)
        comp_tok = int(totals.get("llm_output_tokens") or 0)
        emb_tok = int(totals.get("embedding_input_tokens") or 0)
        tot_tok = int(totals.get("total_tokens") or (prompt_tok + comp_tok + emb_tok))

        refused = final_payload.get("answer_status") == "no_answer"
        return QueryMeasurement(
            question_id=question.question_id,
            system_name=self.name,
            ranked_doc_ids=ranked_docs,
            retrieved_chunks=retrieved_chunks,
            answer=str(final_payload.get("summary") or ""),
            answer_citations=answer_citations,
            refused=refused,
            refusal_reason=final_payload.get("no_answer_reason"),
            retrieval_latency_ms=round(retrieval_ms, 2),
            first_token_ms=round(first_token_ms, 2) if first_token_ms is not None else None,
            latency_ms=round(total_ms, 2),
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            embedding_tokens=emb_tok,
            total_tokens=tot_tok,
            error=error_msg,
            meta={
                "answer_status": final_payload.get("answer_status"),
                "degraded": (final_payload.get("stats") or {}).get("degraded"),
                "degraded_reason": (final_payload.get("stats") or {}).get("degraded_reason"),
                "raw_sections_count": len(raw_sections),
                "raw_citations_count": len(raw_citations),
                "query_route": (final_payload.get("stats") or {}).get("query_route"),
            },
        )

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None
        if self._server is not None:
            self._server.should_exit = True
        if self._server_task is not None:
            try:
                await self._server_task
            except Exception:
                pass
            self._server_task = None
        if self._lifespan_cm is not None:
            try:
                await self._lifespan_cm.__aexit__(None, None, None)
            except Exception:
                pass
            self._lifespan_cm = None
        if self._socket is not None:
            try:
                self._socket.close()
            except Exception:
                pass
            self._socket = None
        if self._tmpdir is not None:
            self._tmpdir.cleanup()
            self._tmpdir = None
