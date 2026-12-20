"""All-on-Modal Single-Node Dedicated GPU App for Clean RAG & SAG Benchmark v2.

Everything runs inside ONE dedicated Modal GPU container over `127.0.0.1` loopback:
- PostgreSQL 14+ (`127.0.0.1:5432`)
- Qdrant v1.13.4 (`127.0.0.1:6333`)
- Embedder + Reranker GPU Server (`/opt/vllm-venv`, `127.0.0.1:8002`)
- vLLM Generator -> unloaded -> vLLM Cross-Family Judge (`/opt/vllm-venv`, `127.0.0.1:8001`)
- Benchmark v2 Systems + Real SAG API (`/opt/sag-venv`, isolated subprocess per system)

Usage (from Dataset repo or worktree root):
    modal run benchmark_v2/modal_runner/modal_app.py \\
        --dataset retrievalci_v0 \\
        --systems S0_bm25,S1_dense,S2_hybrid_rrf,S3_hybrid_rerank,S4_vanilla_rag,SAG_base,SAG_graph_tree,SAG_full \\
        --latency-repeats 2 \\
        --enable-judge
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import modal

APP_NAME = "sag-clean-benchmark-v2"
GPU_SPEC = os.getenv("BENCH_MODAL_GPU", "L40S")

# Resolve local Dataset & SAG API roots cleanly without hardcoded drive paths.
# Inside the remote Modal container, Modal executes this file at `/root/modal_app.py`,
# so local host path resolution & local-file image mounts MUST be guarded by `modal.is_local()`.
if modal.is_local():
    DATASET_LOCAL_ROOT = Path(__file__).resolve().parents[2]
else:
    DATASET_LOCAL_ROOT = Path("/workspace/dataset")


def resolve_sag_api_root() -> Path:
    if not modal.is_local():
        return Path("/opt/sag-api")
    env_val = os.getenv("SAG_API_ROOT")
    if env_val:
        p = Path(env_val).expanduser().resolve()
        if (p / "pyproject.toml").is_file():
            return p
    # Check both direct sibling (`D:/.../Dataset` -> `D:/.../sag-laya-integration`)
    # and worktree parent (`D:/.../.worktrees/clean-benchmark-v2` -> `D:/.../sag-laya-integration`).
    for candidate_base in (DATASET_LOCAL_ROOT.parent, DATASET_LOCAL_ROOT.parent.parent):
        cand = candidate_base / "sag-laya-integration" / "SAG" / "apps" / "api"
        if (cand / "pyproject.toml").is_file():
            return cand.resolve()
    raise FileNotFoundError(
        "Could not locate sag-laya-integration/SAG/apps/api. Set SAG_API_ROOT env var."
    )


def resolve_sag_src_root() -> Path:
    """Optional override (`BENCH_SAG_SRC_ROOT`) for mounting a separate SAG worktree without rebuilding base uv.lock layers."""
    if not modal.is_local():
        return Path("/opt/sag-api")
    env_val = os.getenv("BENCH_SAG_SRC_ROOT")
    if env_val:
        p = Path(env_val).expanduser().resolve()
        if (p / "sag_api").is_dir():
            return p
    return SAG_API_LOCAL_ROOT


SAG_API_LOCAL_ROOT = resolve_sag_api_root()
SAG_SRC_LOCAL_ROOT = resolve_sag_src_root()

# Reuse user's pre-existing HuggingFace & vLLM cache volumes + dedicated results volume.
hf_cache_vol = modal.Volume.from_name("huggingface-cache", create_if_missing=True)
vllm_cache_vol = modal.Volume.from_name("vllm-cache", create_if_missing=True)
results_vol = modal.Volume.from_name("sag-benchmark-v2-results", create_if_missing=True)

QDRANT_VERSION = "v1.13.4"
QDRANT_TARBALL_URL = (
    f"https://github.com/qdrant/qdrant/releases/download/{QDRANT_VERSION}/"
    "qdrant-x86_64-unknown-linux-gnu.tar.gz"
)

if modal.is_local():
    bench_image = (
        modal.Image.from_registry("nvidia/cuda:12.4.1-runtime-ubuntu22.04", add_python="3.12")
        .env({"DEBIAN_FRONTEND": "noninteractive", "TZ": "UTC"})
        .apt_install(
            "build-essential",
            "curl",
            "git",
            "postgresql",
            "postgresql-contrib",
            "ca-certificates",
        )
        .run_commands(
            # Install uv fast Python package manager
            "curl -LsSf https://astral.sh/uv/0.6.14/install.sh | sh",
            "ln -sf /root/.local/bin/uv /usr/local/bin/uv",
            # Download official standalone Qdrant binary (zero Docker-in-Docker needed)
            f"curl -fsSL {QDRANT_TARBALL_URL} -o /tmp/qdrant.tar.gz",
            "tar -xzf /tmp/qdrant.tar.gz -C /usr/local/bin qdrant",
            "chmod +x /usr/local/bin/qdrant && rm -f /tmp/qdrant.tar.gz",
            # Venv 1: Dedicated GPU inference stack (vLLM + SentenceTransformers + Embed/Rerank server)
            "uv venv /opt/vllm-venv --python 3.12",
            (
                "uv pip install --python /opt/vllm-venv/bin/python "
                "vllm==0.8.5.post1 sentence-transformers>=3.4.0 fastapi>=0.115 uvicorn>=0.30 "
                "accelerate>=1.2.0 einops>=0.8.0"
            ),
        )
        # Venv 2: Exact frozen SAG API environment (zero conflict with vLLM/torch)
        .add_local_file(SAG_API_LOCAL_ROOT / "pyproject.toml", "/opt/sag-api/pyproject.toml", copy=True)
        .add_local_file(SAG_API_LOCAL_ROOT / "uv.lock", "/opt/sag-api/uv.lock", copy=True)
        .run_commands(
            "cd /opt/sag-api && UV_PROJECT_ENVIRONMENT=/opt/sag-venv uv sync --frozen --no-dev --extra postgres --no-install-project",
        )
        # Replace glibc Qdrant binary with static musl build (compatible with Ubuntu 22.04 glibc 2.35)
        .run_commands(
            f"curl -fsSL https://github.com/qdrant/qdrant/releases/download/{QDRANT_VERSION}/qdrant-x86_64-unknown-linux-musl.tar.gz -o /tmp/qdrant-musl.tar.gz && "
            "tar -xzf /tmp/qdrant-musl.tar.gz -C /usr/local/bin qdrant && "
            "chmod +x /usr/local/bin/qdrant && rm -f /tmp/qdrant-musl.tar.gz && "
            "/usr/local/bin/qdrant --version",
        )
        # Pin transformers 4.51.x..4.57.x (<5.0) for vLLM 0.8.5.post1 + Qwen3-Embedding compatibility
        .run_commands(
            "uv pip install --python /opt/vllm-venv/bin/python 'transformers>=4.51.3,<5.0.0' 'tokenizers>=0.21.0,<0.23.0'",
        )
        # Mount live source code & datasets without invalidating heavy base image layers
        .add_local_dir(
            SAG_SRC_LOCAL_ROOT / "sag_api",
            "/opt/sag-api/sag_api",
            ignore=["__pycache__", "*.pyc", ".pytest_cache"],
        )
        .add_local_dir(
            SAG_SRC_LOCAL_ROOT / "sag_agent",
            "/opt/sag-api/sag_agent",
            ignore=["__pycache__", "*.pyc"],
        )
        .add_local_dir(
            DATASET_LOCAL_ROOT / "benchmark_v2",
            "/workspace/dataset/benchmark_v2",
            ignore=["__pycache__", "*.pyc", ".pytest_cache"],
        )
        .add_local_file(
            DATASET_LOCAL_ROOT / "benchmark_quality.py",
            "/workspace/dataset/benchmark_quality.py",
        )
        .add_local_dir(
            DATASET_LOCAL_ROOT / "RetrievalCI_Bench_v0_2026" / "examples",
            "/workspace/dataset/RetrievalCI_Bench_v0_2026/examples",
            ignore=["__pycache__", "*.pyc"],
        )
        .add_local_dir(
            DATASET_LOCAL_ROOT / "VN_MTEB_RAG_Bench_2026" / "corpus",
            "/workspace/dataset/VN_MTEB_RAG_Bench_2026/corpus",
        )
        .add_local_dir(
            DATASET_LOCAL_ROOT / "VN_MTEB_RAG_Bench_2026" / "data",
            "/workspace/dataset/VN_MTEB_RAG_Bench_2026/data",
        )
        .add_local_dir(
            DATASET_LOCAL_ROOT / "Project1",
            "/workspace/dataset/Project1",
            ignore=["tools", "__pycache__", "*.pyc"],
        )
        .add_local_dir(
            DATASET_LOCAL_ROOT / "Organization2-Nova-Solutions",
            "/workspace/dataset/Organization2-Nova-Solutions",
            ignore=["tools", "__pycache__", "*.pyc"],
        )
        .add_local_dir(
            DATASET_LOCAL_ROOT / "Organization3-CloudOps-Services",
            "/workspace/dataset/Organization3-CloudOps-Services",
            ignore=["tools", "__pycache__", "*.pyc"],
        )
        .add_local_dir(
            DATASET_LOCAL_ROOT / "Organization4-MediFlow",
            "/workspace/dataset/Organization4-MediFlow",
            ignore=["tools", "__pycache__", "*.pyc"],
        )
    )
else:
    bench_image = modal.Image.debian_slim()

app = modal.App(APP_NAME)


def _tail_log(log_path: str | None, max_chars: int = 3000) -> str:
    if not log_path:
        return ""
    p = Path(log_path)
    if not p.exists():
        return ""
    txt = p.read_text(encoding="utf-8", errors="replace")
    return txt[-max_chars:]


def _wait_http_ok(
    url: str,
    *,
    timeout_s: float = 420.0,
    proc: subprocess.Popen[Any] | None = None,
    log_path: str | None = None,
) -> None:
    deadline = time.monotonic() + timeout_s
    last_err = ""
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            tail = _tail_log(log_path)
            raise RuntimeError(
                f"Service process exited early with code {proc.returncode} while waiting for {url}\n"
                f"--- LOG TAIL ({log_path}) ---\n{tail}"
            )
        try:
            with urllib.request.urlopen(url, timeout=5) as resp:
                if 200 <= resp.status < 300:
                    return
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
        time.sleep(2.0)
    tail = _tail_log(log_path)
    raise TimeoutError(
        f"Timed out after {timeout_s}s waiting for {url} (last_err={last_err})\n"
        f"--- LOG TAIL ({log_path}) ---\n{tail}"
    )


def _stop_proc(proc: subprocess.Popen[Any] | None, label: str) -> None:
    if proc is None or proc.poll() is not None:
        return
    print(f"[ModalRunner] Stopping {label} (pid={proc.pid})...", flush=True)
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=10)


def _start_local_postgres() -> None:
    print("[ModalRunner] Starting local PostgreSQL (127.0.0.1:5432)...", flush=True)
    subprocess.run(["service", "postgresql", "start"], check=True)
    subprocess.run(
        [
            "su",
            "-",
            "postgres",
            "-c",
            "psql -tc \"SELECT 1 FROM pg_roles WHERE rolname='sag'\" | grep -q 1 || "
            "psql -c \"CREATE USER sag WITH SUPERUSER PASSWORD 'sag';\"",
        ],
        check=True,
    )
    subprocess.run(
        [
            "su",
            "-",
            "postgres",
            "-c",
            "psql -tc \"SELECT 1 FROM pg_database WHERE datname='sag'\" | grep -q 1 || "
            "psql -c \"CREATE DATABASE sag OWNER sag;\"",
        ],
        check=True,
    )


def _reset_local_postgres_db() -> None:
    """Drop and recreate the `sag` database between systems so no leftover rows/jobs leak across profiles."""
    subprocess.run(
        [
            "su",
            "-",
            "postgres",
            "-c",
            "psql -c \"DROP DATABASE IF EXISTS sag WITH (FORCE);\" && "
            "psql -c \"CREATE DATABASE sag OWNER sag;\"",
        ],
        check=True,
    )


def _clear_local_qdrant_collections() -> None:
    """Delete all collections in local Qdrant between systems for spotless vector isolation."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:6333/collections", timeout=10) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        collections = ((payload.get("result") or {}).get("collections") or [])
        for col in collections:
            name = col.get("name")
            if name:
                req = urllib.request.Request(
                    f"http://127.0.0.1:6333/collections/{name}",
                    method="DELETE",
                )
                urllib.request.urlopen(req, timeout=10).read()
    except Exception as exc:
        print(f"[ModalRunner] Warning: failed to clear Qdrant collections: {exc}", flush=True)


def _start_local_qdrant() -> subprocess.Popen[Any]:
    qdrant_dir = Path("/tmp/bench_qdrant_data")
    snaps_dir = Path("/tmp/bench_qdrant_snaps")
    for d in (qdrant_dir, snaps_dir):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)
    cfg_path = Path("/tmp/qdrant_config.yaml")
    cfg_path.write_text(
        "log_level: INFO\n"
        "storage:\n"
        f"  storage_path: {qdrant_dir}\n"
        f"  snapshots_path: {snaps_dir}\n"
        "  on_disk_payload: false\n"
        "service:\n"
        "  host: 127.0.0.1\n"
        "  http_port: 6333\n"
        "  grpc_port: 6334\n"
        "  enable_cors: true\n"
        "telemetry_disabled: true\n",
        encoding="utf-8",
    )
    log_path = "/tmp/qdrant.log"
    print("[ModalRunner] Starting local Qdrant (127.0.0.1:6333)...", flush=True)
    proc = subprocess.Popen(
        ["/usr/local/bin/qdrant", "--config-path", str(cfg_path)],
        cwd="/tmp",
        env=dict(os.environ),
        stdout=open(log_path, "w", encoding="utf-8"),
        stderr=subprocess.STDOUT,
    )
    _wait_http_ok("http://127.0.0.1:6333/readyz", timeout_s=60.0, proc=proc, log_path=log_path)
    return proc


def _start_vllm(model_name: str, *, gpu_util: float, max_model_len: int, log_path: str) -> subprocess.Popen[Any]:
    print(f"[ModalRunner] Starting vLLM ({model_name}, gpu_util={gpu_util}, max_len={max_model_len})...", flush=True)
    cmd = [
        "/opt/vllm-venv/bin/python",
        "-m",
        "vllm.entrypoints.openai.api_server",
        "--model",
        model_name,
        "--host",
        "127.0.0.1",
        "--port",
        "8001",
        "--dtype",
        "bfloat16",
        "--gpu-memory-utilization",
        str(gpu_util),
        "--max-model-len",
        str(max_model_len),
        "--trust-remote-code",
        "--disable-log-requests",
    ]
    proc = subprocess.Popen(
        cmd,
        env={
            **os.environ,
            "HF_HOME": "/root/.cache/huggingface",
            "VLLM_CACHE_ROOT": "/root/.cache/vllm",
        },
        stdout=open(log_path, "w", encoding="utf-8"),
        stderr=subprocess.STDOUT,
    )
    _wait_http_ok("http://127.0.0.1:8001/health", timeout_s=600.0, proc=proc, log_path=log_path)
    return proc


def _start_embed_rerank(embed_model: str, rerank_model: str) -> subprocess.Popen[Any]:
    log_path = "/tmp/embed_rerank.log"
    print(f"[ModalRunner] Starting Embed/Rerank server ({embed_model} + {rerank_model})...", flush=True)
    cmd = [
        "/opt/vllm-venv/bin/python",
        "/workspace/dataset/benchmark_v2/modal_runner/local_embed_rerank_server.py",
        "--embed-model",
        embed_model,
        "--rerank-model",
        rerank_model,
        "--device",
        "cuda",
        "--host",
        "127.0.0.1",
        "--port",
        "8002",
    ]
    proc = subprocess.Popen(
        cmd,
        env={**os.environ, "HF_HOME": "/root/.cache/huggingface"},
        stdout=open(log_path, "w", encoding="utf-8"),
        stderr=subprocess.STDOUT,
    )
    _wait_http_ok("http://127.0.0.1:8002/health", timeout_s=420.0, proc=proc, log_path=log_path)
    return proc


@app.function(
    image=bench_image,
    gpu=GPU_SPEC,
    cpu=8.0,
    memory=32768,
    timeout=7200,
    volumes={
        "/root/.cache/huggingface": hf_cache_vol,
        "/root/.cache/vllm": vllm_cache_vol,
        "/results": results_vol,
    },
    env={
        "HF_HOME": "/root/.cache/huggingface",
        "VLLM_CACHE_ROOT": "/root/.cache/vllm",
        "PYTHONUTF8": "1",
    },
)
def run_modal_benchmark(
    *,
    run_id: str,
    dataset: str = "retrievalci_v0",
    split: str = "all",
    systems: str = "S0_bm25,S4_vanilla_rag,S2_hybrid_rrf,S3_hybrid_rerank,S5_graphrag,S6_hipporag_ppr,S7_raptor_tree,SAG_prod",
    top_k: int = 5,
    warmup_queries: int = 3,
    latency_repeats: int = 2,
    max_questions: int = 0,
    max_answer_tokens: int = 512,
    embed_model: str = "Qwen/Qwen3-Embedding-0.6B",
    rerank_model: str = "BAAI/bge-reranker-v2-m3",
    generator_model: str = "Qwen/Qwen2.5-7B-Instruct",
    judge_model: str = "NousResearch/Hermes-3-Llama-3.1-8B",
    enable_judge: bool = True,
) -> dict[str, Any]:
    out_dir = Path("/results") / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    sys_list = [s.strip() for s in systems.split(",") if s.strip()]

    t_cold_start = time.perf_counter()
    _start_local_postgres()
    qdrant_proc = _start_local_qdrant()
    embed_proc: subprocess.Popen[Any] | None = None
    vllm_gen_proc: subprocess.Popen[Any] | None = None
    vllm_judge_proc: subprocess.Popen[Any] | None = None

    child_env = {
        **os.environ,
        "PYTHONPATH": "/workspace/dataset:/opt/sag-api",
        "SAG_API_ROOT": "/opt/sag-api",
        "PYTHONUTF8": "1",
    }

    try:
        # ---- PHASE A: Controlled Same-Hardware Systems Benchmark ----
        embed_proc = _start_embed_rerank(embed_model, rerank_model)
        vllm_gen_proc = _start_vllm(
            generator_model,
            gpu_util=0.62,
            max_model_len=16384,
            log_path="/tmp/vllm_generator.log",
        )
        cold_start_s = round(time.perf_counter() - t_cold_start, 2)
        hf_cache_vol.commit()
        vllm_cache_vol.commit()
        print(f"[ModalRunner] Phase A stack ready (cold_start={cold_start_s}s).", flush=True)

        for sys_name in sys_list:
            # Strict per-system storage & GPU isolation: clean Postgres DB, Qdrant collections, and VRAM peak
            if sys_name.startswith("SAG_"):
                _reset_local_postgres_db()
            _clear_local_qdrant_collections()
            try:
                req = urllib.request.Request("http://127.0.0.1:8002/reset_peak_vram", method="POST")
                urllib.request.urlopen(req, timeout=10).read()
            except Exception:
                pass

            cmd = [
                "/opt/sag-venv/bin/python",
                "-u",
                "/workspace/dataset/benchmark_v2/modal_runner/in_container_entrypoint.py",
                "--mode", "run-system",
                "--dataset", dataset,
                "--dataset-root", "/workspace/dataset",
                "--split", split,
                "--max-questions", str(max_questions),
                "--system", sys_name,
                "--output-dir", str(out_dir),
                "--top-k", str(top_k),
                "--warmup-queries", str(warmup_queries),
                "--latency-repeats", str(latency_repeats),
                "--max-answer-tokens", str(max_answer_tokens),
                "--generator-model", generator_model,
                "--embed-model", embed_model,
                "--rerank-model", rerank_model,
            ]
            subprocess.run(cmd, env=child_env, check=True)
            results_vol.commit()

        # Reclaim 100% GPU VRAM before Phase B Independent Judge
        _stop_proc(vllm_gen_proc, "vLLM Generator")
        vllm_gen_proc = None
        _stop_proc(embed_proc, "Embed/Rerank Server")
        embed_proc = None
        time.sleep(3.0)

        # ---- PHASE B: Independent Cross-Family LLM Judge & Final Report ----
        if enable_judge:
            vllm_judge_proc = _start_vllm(
                judge_model,
                gpu_util=0.82,
                max_model_len=16384,
                log_path="/tmp/vllm_judge.log",
            )

        fin_cmd = [
            "/opt/sag-venv/bin/python",
            "-u",
            "/workspace/dataset/benchmark_v2/modal_runner/in_container_entrypoint.py",
            "--mode", "finalize-and-judge",
            "--dataset", dataset,
            "--dataset-root", "/workspace/dataset",
            "--split", split,
            "--max-questions", str(max_questions),
            "--systems", ",".join(sys_list),
            "--output-dir", str(out_dir),
            "--top-k", str(top_k),
            "--warmup-queries", str(warmup_queries),
            "--latency-repeats", str(latency_repeats),
            "--generator-model", generator_model,
            "--embed-model", embed_model,
            "--rerank-model", rerank_model,
            "--judge-model", judge_model,
        ]
        if enable_judge:
            fin_cmd.append("--enable-judge")
        subprocess.run(fin_cmd, env=child_env, check=True)

        # Record cold-start separately in manifest
        manifest_path = out_dir / "run_manifest.json"
        if manifest_path.exists():
            mdata = json.loads(manifest_path.read_text(encoding="utf-8"))
            mdata["container_cold_start_seconds"] = cold_start_s
            mdata["modal_gpu_requested"] = GPU_SPEC
            manifest_path.write_text(json.dumps(mdata, ensure_ascii=False, indent=2), encoding="utf-8")

        results_vol.commit()
        hf_cache_vol.commit()
        vllm_cache_vol.commit()

        return {
            "run_id": run_id,
            "cold_start_seconds": cold_start_s,
            "scorecard_md": (out_dir / "scorecard.md").read_text(encoding="utf-8"),
            "run_manifest": json.loads((out_dir / "run_manifest.json").read_text(encoding="utf-8")),
            "benchmark_report": json.loads((out_dir / "benchmark_report.json").read_text(encoding="utf-8")),
            "pareto_csv": (out_dir / "pareto.csv").read_text(encoding="utf-8"),
            "anti_leakage": json.loads((out_dir / "anti_leakage_certificate.json").read_text(encoding="utf-8")),
        }
    finally:
        _stop_proc(vllm_judge_proc, "vLLM Judge")
        _stop_proc(vllm_gen_proc, "vLLM Generator")
        _stop_proc(embed_proc, "Embed/Rerank Server")
        _stop_proc(qdrant_proc, "Local Qdrant")


@app.local_entrypoint()
def main(
    dataset: str = "retrievalci_v0",
    split: str = "all",
    systems: str = "S0_bm25,S4_vanilla_rag,S2_hybrid_rrf,S3_hybrid_rerank,S5_graphrag,S6_hipporag_ppr,S7_raptor_tree,SAG_prod",
    top_k: int = 5,
    warmup_queries: int = 3,
    latency_repeats: int = 2,
    max_questions: int = 0,
    max_answer_tokens: int = 512,
    embed_model: str = "Qwen/Qwen3-Embedding-0.6B",
    rerank_model: str = "BAAI/bge-reranker-v2-m3",
    generator_model: str = "Qwen/Qwen2.5-7B-Instruct",
    judge_model: str = "NousResearch/Hermes-3-Llama-3.1-8B",
    enable_judge: bool = True,
    run_id: str = "",
) -> None:
    resolved_run_id = run_id or f"{dataset}_{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}"
    print(f"[LocalCLI] Launching Modal Benchmark v2 run_id={resolved_run_id} on GPU={GPU_SPEC}...", flush=True)
    payload = run_modal_benchmark.remote(
        run_id=resolved_run_id,
        dataset=dataset,
        split=split,
        systems=systems,
        top_k=top_k,
        warmup_queries=warmup_queries,
        latency_repeats=latency_repeats,
        max_questions=max_questions,
        max_answer_tokens=max_answer_tokens,
        embed_model=embed_model,
        rerank_model=rerank_model,
        generator_model=generator_model,
        judge_model=judge_model,
        enable_judge=enable_judge,
    )

    local_out = DATASET_LOCAL_ROOT / "reports" / "benchmark_v2" / resolved_run_id
    local_out.mkdir(parents=True, exist_ok=True)
    (local_out / "scorecard.md").write_text(payload["scorecard_md"], encoding="utf-8")
    (local_out / "run_manifest.json").write_text(
        json.dumps(payload["run_manifest"], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (local_out / "benchmark_report.json").write_text(
        json.dumps(payload["benchmark_report"], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (local_out / "pareto.csv").write_text(payload["pareto_csv"], encoding="utf-8")
    (local_out / "anti_leakage_certificate.json").write_text(
        json.dumps(payload["anti_leakage"], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\n[LocalCLI] Saved verified Modal benchmark artifacts to: {local_out}", flush=True)
    print("\n" + payload["scorecard_md"], flush=True)
