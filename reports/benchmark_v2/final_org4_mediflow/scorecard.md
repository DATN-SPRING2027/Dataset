# Clean RAG & SAG Benchmark v2 — Org 4: MediFlow HealthTech (Clean Zero-Leakage)

## 1. Provenance, Anti-Leakage Certificate & Pinned Hardware
- **Dataset Key**: `org4_mediflow` (`split=all`, `146` docs, `50` questions)
- **Corpus SHA-256**: `0fe2a489ea4aaa80...` | **Questions SHA-256**: `e9c7e06f9058eab0...`
- **Integrity Gates**: `anti_leakage_passed=True` | `flexible_k_used=False` | `post_hoc_harness_filtering=False` | `cache_replay_used=False`
- **Hardware (Shared Single-Node)**: GPU=`NVIDIA L40S` (44.99 GB VRAM) | CPU=`24` cores | RAM=`902.84` GB | Qdrant=`local_loopback_127.0.0.1:6333` | Postgres=`local_loopback_127.0.0.1:5432`
- **Shared Model Stack**: Embedder=`Qwen/Qwen3-Embedding-0.6B` | Reranker=`BAAI/bge-reranker-v2-m3` | Generator=`Qwen/Qwen2.5-7B-Instruct` (`temp=0.0`) | Judge=`disabled`
- **Protocol**: `top_k=5` | Warmup=`3` dummy queries | Latency Passes=`1`

## 2. Same-Hardware Controlled Retrieval Scorecard (Strict Fixed-K BEIR/MTEB)

| System | nDCG@5 (95% CI) | Recall@5 (95% CI) | MRR@5 | MAP@5 | P@5 (Fixed) | nDCG@10 | Recall@10 | Avg Ret. Docs |
| :--- | :--- | :--- | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | **58.07%** (`45.1–70.5%`) | **64.83%** (`51.3–77.3%`) | 58.07% | 54.52% | 15.60% | 61.48% | 74.83% | 10.00 |
| `S4_vanilla_rag` | **45.35%** (`33.4–57.4%`) | **54.83%** (`41.8–68.0%`) | 44.30% | 40.96% | 12.80% | 48.55% | 64.33% | 10.00 |
| `S2_hybrid_rrf` | **55.24%** (`43.3–67.0%`) | **62.33%** (`49.3–74.3%`) | 55.50% | 51.33% | 14.80% | 59.36% | 74.33% | 10.00 |
| `S3_hybrid_rerank` | **60.76%** (`49.0–72.1%`) | **70.33%** (`57.3–82.0%`) | 59.30% | 56.47% | 16.40% | 62.98% | 76.33% | 10.00 |
| `S5_graphrag` | **43.87%** (`32.6–54.9%`) | **57.33%** (`43.5–69.8%`) | 41.50% | 38.58% | 12.80% | 47.19% | 66.83% | 15.00 |
| `S6_hipporag_ppr` | **44.75%** (`32.8–56.3%`) | **53.83%** (`40.5–67.0%`) | 43.73% | 40.59% | 12.40% | 45.86% | 56.83% | 15.00 |
| `S7_raptor_tree` | **48.25%** (`36.2–59.7%`) | **56.83%** (`43.5–69.5%`) | 48.13% | 44.04% | 13.20% | 48.25% | 56.83% | 15.00 |
| `SAG_prod` | **62.53%** (`50.4–73.4%`) | **68.83%** (`57.0–80.0%`) | 62.57% | 58.94% | 16.40% | 62.53% | 68.83% | 4.90 |

## 3. End-to-End RAG Quality, Grounding & Independent Judge (Same Hardware)

| System | Cit. P | Cit. R | Cit. F1 | Mandatory Cov. (Ans-Only) | Abstention F1 | False Refusal | Must-Not-Cite Viol. | Faithfulness (1–5) | Relevance (1–5) | Correctness (1–5) |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 38.00% | 36.83% | 36.93% | 46.87% | — | 40.00% | 5 | — | — | — |
| `S4_vanilla_rag` | 33.00% | 31.17% | 31.67% | 39.80% | — | 56.00% | 3 | — | — | — |
| `S2_hybrid_rrf` | 34.00% | 29.67% | 31.00% | 45.20% | — | 46.00% | 3 | — | — | — |
| `S3_hybrid_rerank` | 41.33% | 41.17% | 40.14% | 48.27% | — | 36.00% | 6 | — | — | — |
| `S5_graphrag` | 32.50% | 31.17% | 31.50% | 44.23% | — | 44.00% | 3 | — | — | — |
| `S6_hipporag_ppr` | 29.67% | 29.83% | 29.50% | 39.20% | — | 54.00% | 4 | — | — | — |
| `S7_raptor_tree` | 38.73% | 39.17% | 38.39% | 46.27% | — | 40.00% | 4 | — | — | — |
| `SAG_prod` | 32.80% | 33.67% | 32.22% | 21.33% | — | 42.00% | 4 | — | — | — |

## 4. Hardware Performance & Efficiency (Single-Node Loopback)

| System | Ingest (s) | Ingest docs/s | Ingest LLM Tok | Retrieval p50 / p95 (ms) | TTFT p50 / p95 (ms) | E2E p50 / p95 (ms) | Avg Tokens/Q | Peak VRAM (GB) | Errors |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 0.01 | 23251.08 | 0 | 0.5 / 0.6 | 180.3 / 212.0 | 1287.1 / 4103.2 | 2292.7 | 28.02 | 0 |
| `S4_vanilla_rag` | 1.67 | 87.46 | 0 | 21.5 / 22.4 | 141.9 / 171.9 | 1154.9 / 3487.0 | 1760.4 | 28.94 | 0 |
| `S2_hybrid_rrf` | 1.25 | 116.57 | 0 | 21.8 / 22.7 | 161.3 / 225.0 | 1300.5 / 4135.6 | 2258.2 | 29.32 | 0 |
| `S3_hybrid_rerank` | 1.30 | 112.45 | 0 | 106.0 / 110.5 | 247.4 / 321.5 | 1403.5 / 3629.6 | 2456.2 | 29.32 | 0 |
| `S5_graphrag` | 111.43 | 1.31 | 135,312 | 31.4 / 33.0 | 238.5 / 285.1 | 1420.2 / 3448.4 | 2620.6 | 29.32 | 0 |
| `S6_hipporag_ppr` | 65.27 | 2.24 | 90,266 | 610.1 / 1112.7 | 766.8 / 1286.4 | 1842.4 / 3725.2 | 2180.4 | 29.33 | 0 |
| `S7_raptor_tree` | 17.23 | 8.47 | 36,566 | 21.4 / 22.2 | 219.7 / 273.4 | 1384.4 / 4000.8 | 2603.1 | 29.33 | 0 |
| `SAG_prod` | 144.90 | 1.01 | 0 | 350.5 / 694.3 | 1957.8 / 3013.9 | 1870.4 / 3014.9 | 3064.6 | 28.26 | 0 |

## 5. Per-Tier Breakdown (nDCG@5 / Recall@5)

| System | contradiction (nDCG@5 / R@5) | multi_hop (nDCG@5 / R@5) | single_hop (nDCG@5 / R@5) |
| :--- | --: | --: | --: |
| `S0_bm25` | 32.97% / 50.00% | 75.15% / 72.92% | 59.46% / 65.85% |
| `S4_vanilla_rag` | 45.10% / 60.00% | 39.67% / 35.42% | 45.94% / 56.10% |
| `S2_hybrid_rrf` | 45.64% / 60.00% | 55.40% / 54.17% | 56.40% / 63.41% |
| `S3_hybrid_rerank` | 32.97% / 50.00% | 69.13% / 66.67% | 63.33% / 73.17% |
| `S5_graphrag` | 40.76% / 70.00% | 33.77% / 29.17% | 45.23% / 58.54% |
| `S6_hipporag_ppr` | 38.75% / 50.00% | 38.39% / 35.42% | 46.10% / 56.10% |
| `S7_raptor_tree` | 45.10% / 60.00% | 43.27% / 35.42% | 49.12% / 58.54% |
| `SAG_prod` | 50.16% / 60.00% | 58.69% / 60.42% | 64.42% / 70.73% |

## 6. Paired Bootstrap Statistical Significance (95% CI, Two-Sided p-value)

| Metric | System A vs System B | n | Mean A | Mean B | Delta (A - B) | 95% CI | p-value | Significant? |
| :--- | :--- | --: | --: | --: | --: | :--- | --: | :-: |
| `ndcg@5` | `S0_bm25` vs `S4_vanilla_rag` | 50 | 58.07% | 45.35% | +12.72% | `[+2.17%, +22.47%]` | 0.0235 | **YES** |
| `recall@5` | `S0_bm25` vs `S4_vanilla_rag` | 50 | 64.83% | 54.83% | +10.00% | `[-2.00%, +22.00%]` | 0.1484 | **no** |
| `ndcg@5` | `S0_bm25` vs `S2_hybrid_rrf` | 50 | 58.07% | 55.24% | +2.83% | `[-4.84%, +10.90%]` | 0.5102 | **no** |
| `recall@5` | `S0_bm25` vs `S2_hybrid_rrf` | 50 | 64.83% | 62.33% | +2.50% | `[-8.00%, +13.50%]` | 0.7296 | **no** |
| `ndcg@5` | `S0_bm25` vs `S3_hybrid_rerank` | 50 | 58.07% | 60.76% | -2.69% | `[-10.44%, +4.30%]` | 0.5017 | **no** |
| `recall@5` | `S0_bm25` vs `S3_hybrid_rerank` | 50 | 64.83% | 70.33% | -5.50% | `[-12.00%, +0.50%]` | 0.2494 | **no** |
| `ndcg@5` | `S0_bm25` vs `S5_graphrag` | 50 | 58.07% | 43.87% | +14.20% | `[+1.99%, +26.12%]` | 0.0285 | **YES** |
| `recall@5` | `S0_bm25` vs `S5_graphrag` | 50 | 64.83% | 57.33% | +7.50% | `[-8.00%, +22.50%]` | 0.3903 | **no** |
| `ndcg@5` | `S0_bm25` vs `S6_hipporag_ppr` | 50 | 58.07% | 44.75% | +13.32% | `[+1.62%, +24.55%]` | 0.0300 | **YES** |
| `recall@5` | `S0_bm25` vs `S6_hipporag_ppr` | 50 | 64.83% | 53.83% | +11.00% | `[-2.00%, +24.00%]` | 0.1489 | **no** |
| `ndcg@5` | `S0_bm25` vs `S7_raptor_tree` | 50 | 58.07% | 48.25% | +9.81% | `[-1.31%, +20.47%]` | 0.1019 | **no** |
| `recall@5` | `S0_bm25` vs `S7_raptor_tree` | 50 | 64.83% | 56.83% | +8.00% | `[-5.00%, +20.00%]` | 0.2829 | **no** |
| `ndcg@5` | `S0_bm25` vs `SAG_prod` | 50 | 58.07% | 62.53% | -4.46% | `[-14.09%, +4.83%]` | 0.3723 | **no** |
| `recall@5` | `S0_bm25` vs `SAG_prod` | 50 | 64.83% | 68.83% | -4.00% | `[-15.00%, +7.00%]` | 0.6097 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S2_hybrid_rrf` | 50 | 45.35% | 55.24% | -9.89% | `[-16.93%, -3.28%]` | 0.0090 | **YES** |
| `recall@5` | `S4_vanilla_rag` vs `S2_hybrid_rrf` | 50 | 54.83% | 62.33% | -7.50% | `[-14.50%, -1.50%]` | 0.0660 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S3_hybrid_rerank` | 50 | 45.35% | 60.76% | -15.41% | `[-25.99%, -5.28%]` | 0.0060 | **YES** |
| `recall@5` | `S4_vanilla_rag` vs `S3_hybrid_rerank` | 50 | 54.83% | 70.33% | -15.50% | `[-26.50%, -5.50%]` | 0.0065 | **YES** |
| `ndcg@5` | `S4_vanilla_rag` vs `S5_graphrag` | 50 | 45.35% | 43.87% | +1.48% | `[-7.56%, +10.67%]` | 0.7466 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S5_graphrag` | 50 | 54.83% | 57.33% | -2.50% | `[-14.00%, +8.50%]` | 0.7356 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S6_hipporag_ppr` | 50 | 45.35% | 44.75% | +0.60% | `[-4.08%, +5.35%]` | 0.8151 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S6_hipporag_ppr` | 50 | 54.83% | 53.83% | +1.00% | `[-5.00%, +7.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S7_raptor_tree` | 50 | 45.35% | 48.25% | -2.90% | `[-7.06%, +0.94%]` | 0.1899 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S7_raptor_tree` | 50 | 54.83% | 56.83% | -2.00% | `[-6.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `SAG_prod` | 50 | 45.35% | 62.53% | -17.18% | `[-27.02%, -6.99%]` | 0.0010 | **YES** |
| `recall@5` | `S4_vanilla_rag` vs `SAG_prod` | 50 | 54.83% | 68.83% | -14.00% | `[-25.00%, -3.00%]` | 0.0255 | **YES** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 50 | 55.24% | 60.76% | -5.52% | `[-13.70%, +2.48%]` | 0.1949 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 50 | 62.33% | 70.33% | -8.00% | `[-16.00%, -1.00%]` | 0.0905 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S5_graphrag` | 50 | 55.24% | 43.87% | +11.37% | `[+1.65%, +21.51%]` | 0.0250 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `S5_graphrag` | 50 | 62.33% | 57.33% | +5.00% | `[-7.50%, +16.50%]` | 0.4838 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S6_hipporag_ppr` | 50 | 55.24% | 44.75% | +10.49% | `[+3.59%, +17.63%]` | 0.0055 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `S6_hipporag_ppr` | 50 | 62.33% | 53.83% | +8.50% | `[+0.00%, +17.50%]` | 0.0925 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S7_raptor_tree` | 50 | 55.24% | 48.25% | +6.99% | `[+0.83%, +13.77%]` | 0.0400 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `S7_raptor_tree` | 50 | 62.33% | 56.83% | +5.50% | `[-1.50%, +14.00%]` | 0.2489 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `SAG_prod` | 50 | 55.24% | 62.53% | -7.29% | `[-15.21%, -0.19%]` | 0.0595 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `SAG_prod` | 50 | 62.33% | 68.83% | -6.50% | `[-16.00%, +2.00%]` | 0.2224 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S5_graphrag` | 50 | 60.76% | 43.87% | +16.89% | `[+5.89%, +28.36%]` | 0.0055 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S5_graphrag` | 50 | 70.33% | 57.33% | +13.00% | `[-1.00%, +27.50%]` | 0.0965 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S6_hipporag_ppr` | 50 | 60.76% | 44.75% | +16.01% | `[+5.78%, +26.92%]` | 0.0025 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S6_hipporag_ppr` | 50 | 70.33% | 53.83% | +16.50% | `[+6.00%, +28.50%]` | 0.0130 | **YES** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S7_raptor_tree` | 50 | 60.76% | 48.25% | +12.51% | `[+2.53%, +23.32%]` | 0.0230 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S7_raptor_tree` | 50 | 70.33% | 56.83% | +13.50% | `[+3.00%, +25.00%]` | 0.0345 | **YES** |
| `ndcg@5` | `S3_hybrid_rerank` vs `SAG_prod` | 50 | 60.76% | 62.53% | -1.77% | `[-9.63%, +6.46%]` | 0.6932 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `SAG_prod` | 50 | 70.33% | 68.83% | +1.50% | `[-9.00%, +12.00%]` | 0.8606 | **no** |
| `ndcg@5` | `S5_graphrag` vs `S6_hipporag_ppr` | 50 | 43.87% | 44.75% | -0.88% | `[-10.13%, +8.50%]` | 0.8511 | **no** |
| `recall@5` | `S5_graphrag` vs `S6_hipporag_ppr` | 50 | 57.33% | 53.83% | +3.50% | `[-7.00%, +14.00%]` | 0.7391 | **no** |
| `ndcg@5` | `S5_graphrag` vs `S7_raptor_tree` | 50 | 43.87% | 48.25% | -4.39% | `[-13.29%, +4.34%]` | 0.3293 | **no** |
| `recall@5` | `S5_graphrag` vs `S7_raptor_tree` | 50 | 57.33% | 56.83% | +0.50% | `[-10.00%, +11.50%]` | 1.0000 | **no** |
| `ndcg@5` | `S5_graphrag` vs `SAG_prod` | 50 | 43.87% | 62.53% | -18.66% | `[-28.31%, -9.08%]` | 0.0005 | **YES** |
| `recall@5` | `S5_graphrag` vs `SAG_prod` | 50 | 57.33% | 68.83% | -11.50% | `[-23.50%, +1.00%]` | 0.1084 | **no** |
| `ndcg@5` | `S6_hipporag_ppr` vs `S7_raptor_tree` | 50 | 44.75% | 48.25% | -3.50% | `[-7.03%, -0.14%]` | 0.0495 | **YES** |
| `recall@5` | `S6_hipporag_ppr` vs `S7_raptor_tree` | 50 | 53.83% | 56.83% | -3.00% | `[-8.00%, +0.00%]` | 0.5072 | **no** |
| `ndcg@5` | `S6_hipporag_ppr` vs `SAG_prod` | 50 | 44.75% | 62.53% | -17.78% | `[-27.77%, -7.20%]` | 0.0010 | **YES** |
| `recall@5` | `S6_hipporag_ppr` vs `SAG_prod` | 50 | 53.83% | 68.83% | -15.00% | `[-27.00%, -3.00%]` | 0.0300 | **YES** |
| `ndcg@5` | `S7_raptor_tree` vs `SAG_prod` | 50 | 48.25% | 62.53% | -14.28% | `[-23.93%, -4.43%]` | 0.0075 | **YES** |
| `recall@5` | `S7_raptor_tree` vs `SAG_prod` | 50 | 56.83% | 68.83% | -12.00% | `[-24.00%, -1.00%]` | 0.0730 | **no** |
