# Clean RAG & SAG Benchmark v2 — Org 3: CloudOps Services (Clean Zero-Leakage)

## 1. Provenance, Anti-Leakage Certificate & Pinned Hardware
- **Dataset Key**: `org3_cloudops` (`split=all`, `145` docs, `50` questions)
- **Corpus SHA-256**: `8c5cad33d587a3fe...` | **Questions SHA-256**: `0e1f9305d157ca49...`
- **Integrity Gates**: `anti_leakage_passed=True` | `flexible_k_used=False` | `post_hoc_harness_filtering=False` | `cache_replay_used=False`
- **Hardware (Shared Single-Node)**: GPU=`NVIDIA L40S` (44.99 GB VRAM) | CPU=`24` cores | RAM=`902.91` GB | Qdrant=`local_loopback_127.0.0.1:6333` | Postgres=`local_loopback_127.0.0.1:5432`
- **Shared Model Stack**: Embedder=`Qwen/Qwen3-Embedding-0.6B` | Reranker=`BAAI/bge-reranker-v2-m3` | Generator=`Qwen/Qwen2.5-7B-Instruct` (`temp=0.0`) | Judge=`disabled`
- **Protocol**: `top_k=5` | Warmup=`3` dummy queries | Latency Passes=`1`

## 2. Same-Hardware Controlled Retrieval Scorecard (Strict Fixed-K BEIR/MTEB)

| System | nDCG@5 (95% CI) | Recall@5 (95% CI) | MRR@5 | MAP@5 | P@5 (Fixed) | nDCG@10 | Recall@10 | Avg Ret. Docs |
| :--- | :--- | :--- | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | **63.63%** (`51.6–74.7%`) | **71.00%** (`58.0–83.0%`) | 63.50% | 60.00% | 16.00% | 66.34% | 80.00% | 10.00 |
| `S4_vanilla_rag` | **55.45%** (`44.5–66.2%`) | **69.00%** (`57.0–81.0%`) | 51.80% | 50.10% | 15.60% | 56.12% | 71.00% | 10.00 |
| `S2_hybrid_rrf` | **60.99%** (`49.3–72.2%`) | **70.50%** (`58.0–82.0%`) | 60.20% | 56.87% | 15.60% | 63.50% | 78.50% | 10.00 |
| `S3_hybrid_rerank` | **71.25%** (`59.8–80.9%`) | **79.00%** (`67.0–89.0%`) | 70.50% | 67.50% | 17.60% | 71.96% | 81.00% | 10.00 |
| `S5_graphrag` | **47.39%** (`36.3–58.4%`) | **61.00%** (`48.0–74.0%`) | 44.33% | 41.77% | 14.00% | 49.30% | 67.00% | 15.00 |
| `S6_hipporag_ppr` | **54.08%** (`43.2–64.6%`) | **68.50%** (`56.0–80.0%`) | 50.47% | 48.47% | 15.20% | 54.74% | 70.50% | 15.00 |
| `S7_raptor_tree` | **53.72%** (`42.6–64.3%`) | **66.50%** (`53.5–78.0%`) | 50.73% | 48.57% | 14.80% | 55.06% | 70.50% | 15.00 |
| `SAG_prod` | **72.87%** (`62.6–82.5%`) | **84.00%** (`74.0–93.0%`) | 71.63% | 68.05% | 18.80% | 72.87% | 84.00% | 4.76 |

## 3. End-to-End RAG Quality, Grounding & Independent Judge (Same Hardware)

| System | Cit. P | Cit. R | Cit. F1 | Mandatory Cov. (Ans-Only) | Abstention F1 | False Refusal | Must-Not-Cite Viol. | Faithfulness (1–5) | Relevance (1–5) | Correctness (1–5) |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 38.00% | 38.00% | 37.33% | 46.93% | — | 52.00% | 2 | — | — | — |
| `S4_vanilla_rag` | 51.33% | 51.00% | 50.48% | 53.77% | — | 40.00% | 3 | — | — | — |
| `S2_hybrid_rrf` | 46.00% | 47.50% | 45.93% | 48.63% | — | 46.00% | 2 | — | — | — |
| `S3_hybrid_rerank` | 43.00% | 43.00% | 42.33% | 47.57% | — | 46.00% | 5 | — | — | — |
| `S5_graphrag` | 50.00% | 48.50% | 48.13% | 54.70% | — | 36.00% | 5 | — | — | — |
| `S6_hipporag_ppr` | 36.67% | 37.50% | 36.57% | 47.83% | — | 52.00% | 3 | — | — | — |
| `S7_raptor_tree` | 43.33% | 46.50% | 44.37% | 48.43% | — | 38.00% | 3 | — | — | — |
| `SAG_prod` | 38.30% | 41.00% | 39.22% | 17.30% | — | 40.00% | 6 | — | — | — |

## 4. Hardware Performance & Efficiency (Single-Node Loopback)

| System | Ingest (s) | Ingest docs/s | Ingest LLM Tok | Retrieval p50 / p95 (ms) | TTFT p50 / p95 (ms) | E2E p50 / p95 (ms) | Avg Tokens/Q | Peak VRAM (GB) | Errors |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 0.01 | 19270.10 | 0 | 0.5 / 0.8 | 188.7 / 217.6 | 1289.5 / 3313.4 | 2426.9 | 28.02 | 0 |
| `S4_vanilla_rag` | 1.97 | 73.57 | 0 | 24.1 / 31.6 | 148.3 / 178.3 | 1435.1 / 3401.3 | 1874.9 | 28.96 | 0 |
| `S2_hybrid_rrf` | 1.37 | 105.92 | 0 | 24.9 / 27.7 | 182.8 / 240.0 | 1418.5 / 3131.3 | 2412.2 | 29.47 | 0 |
| `S3_hybrid_rerank` | 1.31 | 111.06 | 0 | 111.5 / 119.2 | 289.0 / 355.4 | 1549.7 / 3693.2 | 2637.8 | 29.47 | 0 |
| `S5_graphrag` | 109.77 | 1.32 | 138,027 | 36.2 / 37.2 | 249.2 / 292.5 | 1456.0 / 3180.0 | 2697.3 | 29.47 | 0 |
| `S6_hipporag_ppr` | 65.81 | 2.20 | 90,628 | 689.9 / 1079.4 | 851.9 / 1273.2 | 2058.0 / 3500.3 | 2427.2 | 29.48 | 0 |
| `S7_raptor_tree` | 16.28 | 8.90 | 35,128 | 25.2 / 26.1 | 244.9 / 289.8 | 1518.0 / 5080.4 | 2892.7 | 29.48 | 0 |
| `SAG_prod` | 162.08 | 0.89 | 0 | 406.9 / 537.2 | 2071.1 / 3605.6 | 2049.6 / 3427.5 | 3089.5 | 28.27 | 0 |

## 5. Per-Tier Breakdown (nDCG@5 / Recall@5)

| System | contradiction (nDCG@5 / R@5) | multi_hop (nDCG@5 / R@5) | single_hop (nDCG@5 / R@5) |
| :--- | --: | --: | --: |
| `S0_bm25` | 43.58% / 57.14% | 70.30% / 62.50% | 66.55% / 74.36% |
| `S4_vanilla_rag` | 51.15% / 71.43% | 46.51% / 62.50% | 57.14% / 69.23% |
| `S2_hybrid_rrf` | 42.39% / 71.43% | 65.42% / 56.25% | 63.87% / 71.79% |
| `S3_hybrid_rerank` | 47.76% / 71.43% | 71.57% / 62.50% | 75.43% / 82.05% |
| `S5_graphrag` | 29.35% / 42.86% | 50.79% / 62.50% | 50.28% / 64.10% |
| `S6_hipporag_ppr` | 56.67% / 85.71% | 41.36% / 56.25% | 54.91% / 66.67% |
| `S7_raptor_tree` | 51.15% / 71.43% | 43.37% / 56.25% | 55.25% / 66.67% |
| `SAG_prod` | 63.39% / 85.71% | 73.15% / 75.00% | 74.54% / 84.62% |

## 6. Paired Bootstrap Statistical Significance (95% CI, Two-Sided p-value)

| Metric | System A vs System B | n | Mean A | Mean B | Delta (A - B) | 95% CI | p-value | Significant? |
| :--- | :--- | --: | --: | --: | --: | :--- | --: | :-: |
| `ndcg@5` | `S0_bm25` vs `S4_vanilla_rag` | 50 | 63.63% | 55.45% | +8.18% | `[-1.95%, +18.56%]` | 0.1379 | **no** |
| `recall@5` | `S0_bm25` vs `S4_vanilla_rag` | 50 | 71.00% | 69.00% | +2.00% | `[-10.00%, +14.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S0_bm25` vs `S2_hybrid_rrf` | 50 | 63.63% | 60.99% | +2.65% | `[-4.42%, +10.51%]` | 0.5217 | **no** |
| `recall@5` | `S0_bm25` vs `S2_hybrid_rrf` | 50 | 71.00% | 70.50% | +0.50% | `[-10.00%, +11.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S0_bm25` vs `S3_hybrid_rerank` | 50 | 63.63% | 71.25% | -7.61% | `[-15.08%, -0.05%]` | 0.0545 | **no** |
| `recall@5` | `S0_bm25` vs `S3_hybrid_rerank` | 50 | 71.00% | 79.00% | -8.00% | `[-18.00%, +2.00%]` | 0.2174 | **no** |
| `ndcg@5` | `S0_bm25` vs `S5_graphrag` | 50 | 63.63% | 47.39% | +16.24% | `[+7.24%, +26.19%]` | 0.0025 | **YES** |
| `recall@5` | `S0_bm25` vs `S5_graphrag` | 50 | 71.00% | 61.00% | +10.00% | `[-2.00%, +24.00%]` | 0.2154 | **no** |
| `ndcg@5` | `S0_bm25` vs `S6_hipporag_ppr` | 50 | 63.63% | 54.08% | +9.56% | `[+0.35%, +19.93%]` | 0.0680 | **no** |
| `recall@5` | `S0_bm25` vs `S6_hipporag_ppr` | 50 | 71.00% | 68.50% | +2.50% | `[-9.50%, +16.00%]` | 0.7751 | **no** |
| `ndcg@5` | `S0_bm25` vs `S7_raptor_tree` | 50 | 63.63% | 53.72% | +9.91% | `[+0.77%, +19.82%]` | 0.0530 | **no** |
| `recall@5` | `S0_bm25` vs `S7_raptor_tree` | 50 | 71.00% | 66.50% | +4.50% | `[-7.50%, +17.00%]` | 0.5532 | **no** |
| `ndcg@5` | `S0_bm25` vs `SAG_prod` | 50 | 63.63% | 72.87% | -9.24% | `[-18.06%, -0.57%]` | 0.0485 | **YES** |
| `recall@5` | `S0_bm25` vs `SAG_prod` | 50 | 71.00% | 84.00% | -13.00% | `[-24.00%, -2.00%]` | 0.0425 | **YES** |
| `ndcg@5` | `S4_vanilla_rag` vs `S2_hybrid_rrf` | 50 | 55.45% | 60.99% | -5.54% | `[-12.09%, +1.20%]` | 0.1054 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S2_hybrid_rrf` | 50 | 69.00% | 70.50% | -1.50% | `[-8.50%, +5.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S3_hybrid_rerank` | 50 | 55.45% | 71.25% | -15.79% | `[-24.77%, -8.03%]` | 0.0010 | **YES** |
| `recall@5` | `S4_vanilla_rag` vs `S3_hybrid_rerank` | 50 | 69.00% | 79.00% | -10.00% | `[-20.00%, -2.00%]` | 0.0635 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S5_graphrag` | 50 | 55.45% | 47.39% | +8.06% | `[+0.22%, +16.36%]` | 0.0500 | **YES** |
| `recall@5` | `S4_vanilla_rag` vs `S5_graphrag` | 50 | 69.00% | 61.00% | +8.00% | `[-2.00%, +18.00%]` | 0.3023 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S6_hipporag_ppr` | 50 | 55.45% | 54.08% | +1.38% | `[-2.22%, +6.24%]` | 0.7171 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S6_hipporag_ppr` | 50 | 69.00% | 68.50% | +0.50% | `[-5.50%, +6.50%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S7_raptor_tree` | 50 | 55.45% | 53.72% | +1.73% | `[-1.26%, +6.32%]` | 0.6942 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S7_raptor_tree` | 50 | 69.00% | 66.50% | +2.50% | `[+0.00%, +7.00%]` | 0.4853 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `SAG_prod` | 50 | 55.45% | 72.87% | -17.42% | `[-25.62%, -9.40%]` | 0.0005 | **YES** |
| `recall@5` | `S4_vanilla_rag` vs `SAG_prod` | 50 | 69.00% | 84.00% | -15.00% | `[-27.00%, -2.00%]` | 0.0445 | **YES** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 50 | 60.99% | 71.25% | -10.26% | `[-18.24%, -3.77%]` | 0.0045 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 50 | 70.50% | 79.00% | -8.50% | `[-16.50%, -2.00%]` | 0.0640 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S5_graphrag` | 50 | 60.99% | 47.39% | +13.60% | `[+6.76%, +20.83%]` | 0.0015 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `S5_graphrag` | 50 | 70.50% | 61.00% | +9.50% | `[-1.00%, +21.50%]` | 0.1759 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S6_hipporag_ppr` | 50 | 60.99% | 54.08% | +6.91% | `[+0.64%, +13.33%]` | 0.0490 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `S6_hipporag_ppr` | 50 | 70.50% | 68.50% | +2.00% | `[-6.00%, +10.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S7_raptor_tree` | 50 | 60.99% | 53.72% | +7.26% | `[+1.25%, +13.39%]` | 0.0345 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `S7_raptor_tree` | 50 | 70.50% | 66.50% | +4.00% | `[-4.00%, +12.00%]` | 0.6287 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `SAG_prod` | 50 | 60.99% | 72.87% | -11.88% | `[-19.01%, -4.81%]` | 0.0040 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `SAG_prod` | 50 | 70.50% | 84.00% | -13.50% | `[-24.50%, -3.00%]` | 0.0280 | **YES** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S5_graphrag` | 50 | 71.25% | 47.39% | +23.85% | `[+13.58%, +33.70%]` | 0.0005 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S5_graphrag` | 50 | 79.00% | 61.00% | +18.00% | `[+6.00%, +32.00%]` | 0.0195 | **YES** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S6_hipporag_ppr` | 50 | 71.25% | 54.08% | +17.17% | `[+8.60%, +26.71%]` | 0.0005 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S6_hipporag_ppr` | 50 | 79.00% | 68.50% | +10.50% | `[+1.00%, +21.00%]` | 0.0710 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S7_raptor_tree` | 50 | 71.25% | 53.72% | +17.52% | `[+9.18%, +26.92%]` | 0.0005 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S7_raptor_tree` | 50 | 79.00% | 66.50% | +12.50% | `[+4.00%, +22.00%]` | 0.0115 | **YES** |
| `ndcg@5` | `S3_hybrid_rerank` vs `SAG_prod` | 50 | 71.25% | 72.87% | -1.62% | `[-8.82%, +5.59%]` | 0.6747 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `SAG_prod` | 50 | 79.00% | 84.00% | -5.00% | `[-16.00%, +7.00%]` | 0.5087 | **no** |
| `ndcg@5` | `S5_graphrag` vs `S6_hipporag_ppr` | 50 | 47.39% | 54.08% | -6.69% | `[-13.98%, +0.21%]` | 0.0690 | **no** |
| `recall@5` | `S5_graphrag` vs `S6_hipporag_ppr` | 50 | 61.00% | 68.50% | -7.50% | `[-17.50%, +2.00%]` | 0.2239 | **no** |
| `ndcg@5` | `S5_graphrag` vs `S7_raptor_tree` | 50 | 47.39% | 53.72% | -6.33% | `[-13.70%, +0.66%]` | 0.0994 | **no** |
| `recall@5` | `S5_graphrag` vs `S7_raptor_tree` | 50 | 61.00% | 66.50% | -5.50% | `[-16.00%, +4.50%]` | 0.4513 | **no** |
| `ndcg@5` | `S5_graphrag` vs `SAG_prod` | 50 | 47.39% | 72.87% | -25.48% | `[-34.74%, -16.57%]` | 0.0005 | **YES** |
| `recall@5` | `S5_graphrag` vs `SAG_prod` | 50 | 61.00% | 84.00% | -23.00% | `[-35.00%, -12.00%]` | 0.0010 | **YES** |
| `ndcg@5` | `S6_hipporag_ppr` vs `S7_raptor_tree` | 50 | 54.08% | 53.72% | +0.35% | `[-0.95%, +2.16%]` | 1.0000 | **no** |
| `recall@5` | `S6_hipporag_ppr` vs `S7_raptor_tree` | 50 | 68.50% | 66.50% | +2.00% | `[+0.00%, +6.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S6_hipporag_ppr` vs `SAG_prod` | 50 | 54.08% | 72.87% | -18.79% | `[-27.92%, -10.16%]` | 0.0005 | **YES** |
| `recall@5` | `S6_hipporag_ppr` vs `SAG_prod` | 50 | 68.50% | 84.00% | -15.50% | `[-28.50%, -3.00%]` | 0.0295 | **YES** |
| `ndcg@5` | `S7_raptor_tree` vs `SAG_prod` | 50 | 53.72% | 72.87% | -19.15% | `[-28.13%, -10.38%]` | 0.0005 | **YES** |
| `recall@5` | `S7_raptor_tree` vs `SAG_prod` | 50 | 66.50% | 84.00% | -17.50% | `[-30.00%, -4.50%]` | 0.0210 | **YES** |
