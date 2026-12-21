# Clean RAG & SAG Benchmark v2 — Org 2: Nova Solutions (Clean Zero-Leakage)

## 1. Provenance, Anti-Leakage Certificate & Pinned Hardware
- **Dataset Key**: `org2_nova` (`split=all`, `148` docs, `50` questions)
- **Corpus SHA-256**: `23f1788d9a4f76ab...` | **Questions SHA-256**: `0ff79815030731d3...`
- **Integrity Gates**: `anti_leakage_passed=True` | `flexible_k_used=False` | `post_hoc_harness_filtering=False` | `cache_replay_used=False`
- **Hardware (Shared Single-Node)**: GPU=`NVIDIA L40S` (44.99 GB VRAM) | CPU=`24` cores | RAM=`902.91` GB | Qdrant=`local_loopback_127.0.0.1:6333` | Postgres=`local_loopback_127.0.0.1:5432`
- **Shared Model Stack**: Embedder=`Qwen/Qwen3-Embedding-0.6B` | Reranker=`BAAI/bge-reranker-v2-m3` | Generator=`Qwen/Qwen2.5-7B-Instruct` (`temp=0.0`) | Judge=`disabled`
- **Protocol**: `top_k=5` | Warmup=`3` dummy queries | Latency Passes=`1`

## 2. Same-Hardware Controlled Retrieval Scorecard (Strict Fixed-K BEIR/MTEB)

| System | nDCG@5 (95% CI) | Recall@5 (95% CI) | MRR@5 | MAP@5 | P@5 (Fixed) | nDCG@10 | Recall@10 | Avg Ret. Docs |
| :--- | :--- | :--- | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | **57.97%** (`45.5–69.1%`) | **67.67%** (`54.7–79.3%`) | 56.80% | 53.62% | 15.60% | 59.87% | 73.33% | 10.00 |
| `S4_vanilla_rag` | **49.23%** (`37.1–60.6%`) | **60.67%** (`47.7–73.0%`) | 47.23% | 44.36% | 13.60% | 50.52% | 64.67% | 10.00 |
| `S2_hybrid_rrf` | **53.44%** (`40.5–65.1%`) | **60.67%** (`47.7–72.7%`) | 53.47% | 49.70% | 14.00% | 57.37% | 72.67% | 10.00 |
| `S3_hybrid_rerank` | **66.74%** (`54.9–76.7%`) | **76.67%** (`64.7–87.0%`) | 65.20% | 62.43% | 17.60% | 67.62% | 79.33% | 10.00 |
| `S5_graphrag` | **48.44%** (`36.8–60.1%`) | **60.67%** (`47.7–73.3%`) | 46.10% | 43.42% | 13.60% | 50.67% | 67.67% | 15.00 |
| `S6_hipporag_ppr` | **41.65%** (`30.5–52.6%`) | **53.67%** (`41.0–66.3%`) | 38.90% | 36.73% | 12.00% | 44.15% | 60.33% | 15.00 |
| `S7_raptor_tree` | **45.90%** (`34.1–57.5%`) | **56.67%** (`43.7–69.0%`) | 43.73% | 41.47% | 12.80% | 46.61% | 58.67% | 15.00 |
| `SAG_prod` | **63.84%** (`52.4–74.1%`) | **72.67%** (`60.0–83.3%`) | 65.37% | 59.03% | 16.40% | 63.84% | 72.67% | 4.68 |

## 3. End-to-End RAG Quality, Grounding & Independent Judge (Same Hardware)

| System | Cit. P | Cit. R | Cit. F1 | Mandatory Cov. (Ans-Only) | Abstention F1 | False Refusal | Must-Not-Cite Viol. | Faithfulness (1–5) | Relevance (1–5) | Correctness (1–5) |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 37.00% | 41.00% | 37.60% | 51.00% | — | 40.00% | 3 | — | — | — |
| `S4_vanilla_rag` | 38.00% | 40.00% | 38.00% | 46.50% | — | 44.00% | 1 | — | — | — |
| `S2_hybrid_rrf` | 42.00% | 44.00% | 41.67% | 48.67% | — | 32.00% | 4 | — | — | — |
| `S3_hybrid_rerank` | 40.00% | 43.00% | 40.00% | 45.67% | — | 40.00% | 5 | — | — | — |
| `S5_graphrag` | 43.00% | 45.00% | 42.60% | 49.33% | — | 28.00% | 5 | — | — | — |
| `S6_hipporag_ppr` | 23.67% | 27.00% | 24.80% | 37.33% | — | 48.00% | 4 | — | — | — |
| `S7_raptor_tree` | 40.67% | 43.00% | 41.13% | 45.33% | — | 36.00% | 4 | — | — | — |
| `SAG_prod` | 39.00% | 42.00% | 39.60% | 16.17% | — | 46.00% | 3 | — | — | — |

## 4. Hardware Performance & Efficiency (Single-Node Loopback)

| System | Ingest (s) | Ingest docs/s | Ingest LLM Tok | Retrieval p50 / p95 (ms) | TTFT p50 / p95 (ms) | E2E p50 / p95 (ms) | Avg Tokens/Q | Peak VRAM (GB) | Errors |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 0.01 | 19449.60 | 0 | 0.5 / 0.7 | 191.3 / 234.5 | 1533.6 / 3745.6 | 2404.3 | 28.02 | 0 |
| `S4_vanilla_rag` | 1.90 | 77.99 | 0 | 24.0 / 26.9 | 146.8 / 183.6 | 1294.9 / 2857.8 | 1824.0 | 28.79 | 0 |
| `S2_hybrid_rrf` | 1.37 | 107.78 | 0 | 24.2 / 27.4 | 171.7 / 240.1 | 1562.5 / 3155.8 | 2307.6 | 29.32 | 0 |
| `S3_hybrid_rerank` | 1.38 | 107.58 | 0 | 104.7 / 117.8 | 270.6 / 353.7 | 1601.7 / 3852.0 | 2584.6 | 29.32 | 0 |
| `S5_graphrag` | 106.66 | 1.39 | 138,964 | 36.6 / 37.9 | 241.2 / 302.7 | 1659.2 / 6006.7 | 2620.9 | 29.32 | 0 |
| `S6_hipporag_ppr` | 66.71 | 2.22 | 91,531 | 621.8 / 980.5 | 802.3 / 1119.8 | 1917.4 / 3816.8 | 2164.0 | 29.32 | 0 |
| `S7_raptor_tree` | 17.51 | 8.45 | 38,180 | 25.1 / 27.6 | 228.1 / 293.4 | 1583.2 / 4270.4 | 2642.6 | 29.32 | 0 |
| `SAG_prod` | 168.00 | 0.88 | 0 | 416.3 / 677.0 | 1952.4 / 2621.1 | 1951.3 / 2533.2 | 3042.0 | 28.27 | 0 |

## 5. Per-Tier Breakdown (nDCG@5 / Recall@5)

| System | contradiction (nDCG@5 / R@5) | multi_hop (nDCG@5 / R@5) | single_hop (nDCG@5 / R@5) |
| :--- | --: | --: | --: |
| `S0_bm25` | 27.62% / 33.33% | 65.70% / 76.67% | 61.64% / 71.79% |
| `S4_vanilla_rag` | 21.78% / 33.33% | 39.24% / 46.67% | 54.74% / 66.67% |
| `S2_hybrid_rrf` | 33.33% / 33.33% | 58.81% / 66.67% | 55.85% / 64.10% |
| `S3_hybrid_rerank` | 51.34% / 75.00% | 72.68% / 76.67% | 68.35% / 76.92% |
| `S5_graphrag` | 28.95% / 50.00% | 35.04% / 46.67% | 53.15% / 64.10% |
| `S6_hipporag_ppr` | 21.23% / 33.33% | 27.72% / 36.67% | 46.58% / 58.97% |
| `S7_raptor_tree` | 25.00% / 33.33% | 34.92% / 46.67% | 50.52% / 61.54% |
| `SAG_prod` | 37.10% / 33.33% | 69.00% / 66.67% | 67.30% / 79.49% |

## 6. Paired Bootstrap Statistical Significance (95% CI, Two-Sided p-value)

| Metric | System A vs System B | n | Mean A | Mean B | Delta (A - B) | 95% CI | p-value | Significant? |
| :--- | :--- | --: | --: | --: | --: | :--- | --: | :-: |
| `ndcg@5` | `S0_bm25` vs `S4_vanilla_rag` | 50 | 57.97% | 49.23% | +8.74% | `[+0.24%, +17.89%]` | 0.0425 | **YES** |
| `recall@5` | `S0_bm25` vs `S4_vanilla_rag` | 50 | 67.67% | 60.67% | +7.00% | `[-4.00%, +19.00%]` | 0.3413 | **no** |
| `ndcg@5` | `S0_bm25` vs `S2_hybrid_rrf` | 50 | 57.97% | 53.44% | +4.53% | `[-2.29%, +12.50%]` | 0.2439 | **no** |
| `recall@5` | `S0_bm25` vs `S2_hybrid_rrf` | 50 | 67.67% | 60.67% | +7.00% | `[-1.00%, +16.00%]` | 0.2229 | **no** |
| `ndcg@5` | `S0_bm25` vs `S3_hybrid_rerank` | 50 | 57.97% | 66.74% | -8.77% | `[-14.99%, -3.39%]` | 0.0020 | **YES** |
| `recall@5` | `S0_bm25` vs `S3_hybrid_rerank` | 50 | 67.67% | 76.67% | -9.00% | `[-18.00%, -2.00%]` | 0.0565 | **no** |
| `ndcg@5` | `S0_bm25` vs `S5_graphrag` | 50 | 57.97% | 48.44% | +9.53% | `[-0.63%, +19.84%]` | 0.0595 | **no** |
| `recall@5` | `S0_bm25` vs `S5_graphrag` | 50 | 67.67% | 60.67% | +7.00% | `[-6.00%, +21.00%]` | 0.3918 | **no** |
| `ndcg@5` | `S0_bm25` vs `S6_hipporag_ppr` | 50 | 57.97% | 41.65% | +16.32% | `[+7.19%, +26.16%]` | 0.0005 | **YES** |
| `recall@5` | `S0_bm25` vs `S6_hipporag_ppr` | 50 | 67.67% | 53.67% | +14.00% | `[+2.00%, +26.00%]` | 0.0425 | **YES** |
| `ndcg@5` | `S0_bm25` vs `S7_raptor_tree` | 50 | 57.97% | 45.90% | +12.07% | `[+2.90%, +22.07%]` | 0.0125 | **YES** |
| `recall@5` | `S0_bm25` vs `S7_raptor_tree` | 50 | 67.67% | 56.67% | +11.00% | `[-1.00%, +24.00%]` | 0.1484 | **no** |
| `ndcg@5` | `S0_bm25` vs `SAG_prod` | 50 | 57.97% | 63.84% | -5.88% | `[-13.18%, +1.34%]` | 0.1254 | **no** |
| `recall@5` | `S0_bm25` vs `SAG_prod` | 50 | 67.67% | 72.67% | -5.00% | `[-16.00%, +5.00%]` | 0.4463 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S2_hybrid_rrf` | 50 | 49.23% | 53.44% | -4.21% | `[-10.55%, +2.33%]` | 0.2084 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S2_hybrid_rrf` | 50 | 60.67% | 60.67% | +0.00% | `[-9.00%, +10.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S3_hybrid_rerank` | 50 | 49.23% | 66.74% | -17.51% | `[-25.91%, -9.34%]` | 0.0010 | **YES** |
| `recall@5` | `S4_vanilla_rag` vs `S3_hybrid_rerank` | 50 | 60.67% | 76.67% | -16.00% | `[-28.00%, -4.00%]` | 0.0135 | **YES** |
| `ndcg@5` | `S4_vanilla_rag` vs `S5_graphrag` | 50 | 49.23% | 48.44% | +0.80% | `[-6.06%, +7.64%]` | 0.8151 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S5_graphrag` | 50 | 60.67% | 60.67% | +0.00% | `[-9.00%, +8.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S6_hipporag_ppr` | 50 | 49.23% | 41.65% | +7.58% | `[+2.95%, +12.72%]` | 0.0020 | **YES** |
| `recall@5` | `S4_vanilla_rag` vs `S6_hipporag_ppr` | 50 | 60.67% | 53.67% | +7.00% | `[+1.00%, +15.00%]` | 0.1204 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S7_raptor_tree` | 50 | 49.23% | 45.90% | +3.33% | `[+0.25%, +7.45%]` | 0.0560 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S7_raptor_tree` | 50 | 60.67% | 56.67% | +4.00% | `[+0.00%, +10.00%]` | 0.4793 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `SAG_prod` | 50 | 49.23% | 63.84% | -14.61% | `[-22.82%, -6.35%]` | 0.0015 | **YES** |
| `recall@5` | `S4_vanilla_rag` vs `SAG_prod` | 50 | 60.67% | 72.67% | -12.00% | `[-23.00%, -1.00%]` | 0.0840 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 50 | 53.44% | 66.74% | -13.30% | `[-20.68%, -6.82%]` | 0.0005 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 50 | 60.67% | 76.67% | -16.00% | `[-27.00%, -7.00%]` | 0.0050 | **YES** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S5_graphrag` | 50 | 53.44% | 48.44% | +5.01% | `[-2.80%, +12.42%]` | 0.1819 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S5_graphrag` | 50 | 60.67% | 60.67% | +0.00% | `[-12.00%, +11.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S6_hipporag_ppr` | 50 | 53.44% | 41.65% | +11.79% | `[+5.92%, +17.77%]` | 0.0005 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `S6_hipporag_ppr` | 50 | 60.67% | 53.67% | +7.00% | `[-1.00%, +15.00%]` | 0.1604 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S7_raptor_tree` | 50 | 53.44% | 45.90% | +7.54% | `[+2.12%, +13.21%]` | 0.0105 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `S7_raptor_tree` | 50 | 60.67% | 56.67% | +4.00% | `[-5.00%, +13.00%]` | 0.5387 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `SAG_prod` | 50 | 53.44% | 63.84% | -10.40% | `[-17.79%, -3.82%]` | 0.0030 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `SAG_prod` | 50 | 60.67% | 72.67% | -12.00% | `[-24.00%, +0.00%]` | 0.1124 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S5_graphrag` | 50 | 66.74% | 48.44% | +18.30% | `[+8.95%, +28.05%]` | 0.0005 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S5_graphrag` | 50 | 76.67% | 60.67% | +16.00% | `[+5.00%, +28.00%]` | 0.0125 | **YES** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S6_hipporag_ppr` | 50 | 66.74% | 41.65% | +25.09% | `[+16.49%, +34.36%]` | 0.0005 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S6_hipporag_ppr` | 50 | 76.67% | 53.67% | +23.00% | `[+11.00%, +36.00%]` | 0.0015 | **YES** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S7_raptor_tree` | 50 | 66.74% | 45.90% | +20.84% | `[+12.00%, +30.04%]` | 0.0010 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S7_raptor_tree` | 50 | 76.67% | 56.67% | +20.00% | `[+8.00%, +32.00%]` | 0.0030 | **YES** |
| `ndcg@5` | `S3_hybrid_rerank` vs `SAG_prod` | 50 | 66.74% | 63.84% | +2.89% | `[-3.24%, +10.31%]` | 0.4153 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `SAG_prod` | 50 | 76.67% | 72.67% | +4.00% | `[-7.00%, +14.00%]` | 0.5927 | **no** |
| `ndcg@5` | `S5_graphrag` vs `S6_hipporag_ppr` | 50 | 48.44% | 41.65% | +6.79% | `[-0.22%, +13.80%]` | 0.0480 | **no** |
| `recall@5` | `S5_graphrag` vs `S6_hipporag_ppr` | 50 | 60.67% | 53.67% | +7.00% | `[-2.00%, +17.00%]` | 0.2179 | **no** |
| `ndcg@5` | `S5_graphrag` vs `S7_raptor_tree` | 50 | 48.44% | 45.90% | +2.54% | `[-4.01%, +9.63%]` | 0.4683 | **no** |
| `recall@5` | `S5_graphrag` vs `S7_raptor_tree` | 50 | 60.67% | 56.67% | +4.00% | `[-4.00%, +13.00%]` | 0.4803 | **no** |
| `ndcg@5` | `S5_graphrag` vs `SAG_prod` | 50 | 48.44% | 63.84% | -15.41% | `[-23.22%, -7.49%]` | 0.0005 | **YES** |
| `recall@5` | `S5_graphrag` vs `SAG_prod` | 50 | 60.67% | 72.67% | -12.00% | `[-24.00%, +0.00%]` | 0.0815 | **no** |
| `ndcg@5` | `S6_hipporag_ppr` vs `S7_raptor_tree` | 50 | 41.65% | 45.90% | -4.25% | `[-7.63%, -1.23%]` | 0.0100 | **YES** |
| `recall@5` | `S6_hipporag_ppr` vs `S7_raptor_tree` | 50 | 53.67% | 56.67% | -3.00% | `[-8.00%, +0.00%]` | 0.4968 | **no** |
| `ndcg@5` | `S6_hipporag_ppr` vs `SAG_prod` | 50 | 41.65% | 63.84% | -22.20% | `[-30.58%, -13.88%]` | 0.0005 | **YES** |
| `recall@5` | `S6_hipporag_ppr` vs `SAG_prod` | 50 | 53.67% | 72.67% | -19.00% | `[-32.00%, -7.00%]` | 0.0110 | **YES** |
| `ndcg@5` | `S7_raptor_tree` vs `SAG_prod` | 50 | 45.90% | 63.84% | -17.95% | `[-26.71%, -9.33%]` | 0.0005 | **YES** |
| `recall@5` | `S7_raptor_tree` vs `SAG_prod` | 50 | 56.67% | 72.67% | -16.00% | `[-28.00%, -4.00%]` | 0.0280 | **YES** |
