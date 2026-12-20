# Clean RAG & SAG Benchmark v2 — WixQA Enterprise Support KB

## 1. Provenance, Anti-Leakage Certificate & Pinned Hardware
- **Dataset Key**: `wixqa_enterprise` (`split=all`, `30` docs, `20` questions)
- **Corpus SHA-256**: `2fb58a5a5747f578...` | **Questions SHA-256**: `df37022318214b7e...`
- **Integrity Gates**: `anti_leakage_passed=True` | `flexible_k_used=False` | `post_hoc_harness_filtering=False` | `cache_replay_used=False`
- **Hardware (Shared Single-Node)**: GPU=`NVIDIA L40S` (44.99 GB VRAM) | CPU=`24` cores | RAM=`902.82` GB | Qdrant=`local_loopback_127.0.0.1:6333` | Postgres=`local_loopback_127.0.0.1:5432`
- **Shared Model Stack**: Embedder=`Qwen/Qwen3-Embedding-0.6B` | Reranker=`BAAI/bge-reranker-v2-m3` | Generator=`Qwen/Qwen2.5-7B-Instruct` (`temp=0.0`) | Judge=`disabled`
- **Protocol**: `top_k=5` | Warmup=`3` dummy queries | Latency Passes=`1`

## 2. Same-Hardware Controlled Retrieval Scorecard (Strict Fixed-K BEIR/MTEB)

| System | nDCG@5 (95% CI) | Recall@5 (95% CI) | MRR@5 | MAP@5 | P@5 (Fixed) | nDCG@10 | Recall@10 | Avg Ret. Docs |
| :--- | :--- | :--- | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | **74.20%** (`58.3–87.4%`) | **85.00%** (`70.0–97.5%`) | 74.58% | 68.50% | 25.00% | 78.27% | 95.00% | 9.80 |
| `S4_vanilla_rag` | **97.35%** (`93.3–100.0%`) | **100.00%** (`100.0–100.0%`) | 97.50% | 95.83% | 30.00% | 97.35% | 100.00% | 8.80 |
| `S2_hybrid_rrf` | **91.62%** (`78.5–100.0%`) | **95.00%** (`85.0–100.0%`) | 90.00% | 90.42% | 29.00% | 93.40% | 100.00% | 10.00 |
| `S3_hybrid_rerank` | **97.75%** (`93.3–100.0%`) | **100.00%** (`100.0–100.0%`) | 97.50% | 96.67% | 30.00% | 97.75% | 100.00% | 8.90 |
| `S5_graphrag` | **91.06%** (`83.0–98.1%`) | **100.00%** (`100.0–100.0%`) | 88.50% | 87.42% | 30.00% | 91.06% | 100.00% | 15.00 |
| `S6_hipporag_ppr` | **97.54%** (`93.2–100.0%`) | **100.00%** (`100.0–100.0%`) | 97.50% | 96.25% | 30.00% | 97.54% | 100.00% | 15.00 |
| `S7_raptor_tree` | **97.54%** (`93.2–100.0%`) | **100.00%** (`100.0–100.0%`) | 97.50% | 96.25% | 30.00% | 97.54% | 100.00% | 14.75 |
| `SAG_prod` | **94.95%** (`88.8–99.4%`) | **100.00%** (`100.0–100.0%`) | 95.00% | 92.25% | 30.00% | 94.95% | 100.00% | 4.25 |

## 3. End-to-End RAG Quality, Grounding & Independent Judge (Same Hardware)

| System | Cit. P | Cit. R | Cit. F1 | Mandatory Cov. (Ans-Only) | Abstention F1 | False Refusal | Must-Not-Cite Viol. | Faithfulness (1–5) | Relevance (1–5) | Correctness (1–5) |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 40.00% | 33.33% | 35.67% | — | — | 25.00% | 0 | — | — | — |
| `S4_vanilla_rag` | 47.50% | 34.17% | 38.33% | — | — | 10.00% | 0 | — | — | — |
| `S2_hybrid_rrf` | 45.00% | 35.00% | 38.33% | — | — | 10.00% | 0 | — | — | — |
| `S3_hybrid_rerank` | 45.00% | 37.50% | 40.00% | — | — | 10.00% | 0 | — | — | — |
| `S5_graphrag` | 30.00% | 25.00% | 26.67% | — | — | 0.00% | 0 | — | — | — |
| `S6_hipporag_ppr` | 30.00% | 25.00% | 26.67% | — | — | 20.00% | 0 | — | — | — |
| `S7_raptor_tree` | 82.50% | 65.83% | 71.50% | — | — | 0.00% | 0 | — | — | — |
| `SAG_prod` | 70.00% | 63.33% | 65.67% | — | — | 30.00% | 0 | — | — | — |

## 4. Hardware Performance & Efficiency (Single-Node Loopback)

| System | Ingest (s) | Ingest docs/s | Ingest LLM Tok | Retrieval p50 / p95 (ms) | TTFT p50 / p95 (ms) | E2E p50 / p95 (ms) | Avg Tokens/Q | Peak VRAM (GB) | Errors |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 0.01 | 3257.73 | 0 | 0.6 / 1.0 | 184.0 / 195.7 | 3838.1 / 7769.8 | 2380.8 | 28.01 | 0 |
| `S4_vanilla_rag` | 1.33 | 22.48 | 0 | 23.9 / 36.5 | 146.6 / 169.4 | 4771.1 / 9068.4 | 2022.2 | 28.57 | 0 |
| `S2_hybrid_rrf` | 1.17 | 25.64 | 0 | 22.3 / 25.4 | 150.6 / 179.8 | 4508.2 / 10289.6 | 2374.9 | 28.66 | 0 |
| `S3_hybrid_rerank` | 1.10 | 27.19 | 0 | 85.3 / 95.8 | 186.9 / 276.6 | 4640.3 / 10108.0 | 2255.5 | 28.66 | 0 |
| `S5_graphrag` | 59.23 | 0.51 | 79,998 | 29.9 / 30.9 | 174.4 / 228.5 | 4553.7 / 6534.2 | 2240.2 | 28.66 | 0 |
| `S6_hipporag_ppr` | 27.14 | 1.11 | 47,103 | 348.9 / 536.6 | 478.8 / 667.2 | 4138.5 / 8984.7 | 1950.2 | 28.66 | 0 |
| `S7_raptor_tree` | 14.19 | 2.11 | 24,798 | 22.0 / 22.5 | 215.7 / 257.1 | 5004.4 / 10942.9 | 2663.7 | 28.66 | 0 |
| `SAG_prod` | 44.75 | 0.67 | 0 | 313.4 / 566.7 | 2145.4 / 3450.7 | 2061.8 / 2919.1 | 4016.9 | 28.38 | 0 |

## 5. Per-Tier Breakdown (nDCG@5 / Recall@5)

| System | multi_hop (nDCG@5 / R@5) | single_hop (nDCG@5 / R@5) |
| :--- | --: | --: |
| `S0_bm25` | 73.86% / 77.78% | 74.48% / 90.91% |
| `S4_vanilla_rag` | 98.22% / 100.00% | 96.64% / 100.00% |
| `S2_hybrid_rrf` | 96.59% / 100.00% | 87.55% / 90.91% |
| `S3_hybrid_rerank` | 99.11% / 100.00% | 96.64% / 100.00% |
| `S5_graphrag` | 91.05% / 100.00% | 91.07% / 100.00% |
| `S6_hipporag_ppr` | 98.64% / 100.00% | 96.64% / 100.00% |
| `S7_raptor_tree` | 98.64% / 100.00% | 96.64% / 100.00% |
| `SAG_prod` | 96.97% / 100.00% | 93.29% / 100.00% |

## 6. Paired Bootstrap Statistical Significance (95% CI, Two-Sided p-value)

| Metric | System A vs System B | n | Mean A | Mean B | Delta (A - B) | 95% CI | p-value | Significant? |
| :--- | :--- | --: | --: | --: | --: | :--- | --: | :-: |
| `ndcg@5` | `S0_bm25` vs `S4_vanilla_rag` | 20 | 74.20% | 97.35% | -23.15% | `[-39.39%, -9.78%]` | 0.0055 | **YES** |
| `recall@5` | `S0_bm25` vs `S4_vanilla_rag` | 20 | 85.00% | 100.00% | -15.00% | `[-30.00%, -2.50%]` | 0.1384 | **no** |
| `ndcg@5` | `S0_bm25` vs `S2_hybrid_rrf` | 20 | 74.20% | 91.62% | -17.42% | `[-28.01%, -7.89%]` | 0.0115 | **YES** |
| `recall@5` | `S0_bm25` vs `S2_hybrid_rrf` | 20 | 85.00% | 95.00% | -10.00% | `[-22.50%, +0.00%]` | 0.2619 | **no** |
| `ndcg@5` | `S0_bm25` vs `S3_hybrid_rerank` | 20 | 74.20% | 97.75% | -23.55% | `[-37.08%, -11.84%]` | 0.0015 | **YES** |
| `recall@5` | `S0_bm25` vs `S3_hybrid_rerank` | 20 | 85.00% | 100.00% | -15.00% | `[-30.00%, -2.50%]` | 0.1384 | **no** |
| `ndcg@5` | `S0_bm25` vs `S5_graphrag` | 20 | 74.20% | 91.06% | -16.86% | `[-34.54%, -1.39%]` | 0.0720 | **no** |
| `recall@5` | `S0_bm25` vs `S5_graphrag` | 20 | 85.00% | 100.00% | -15.00% | `[-30.00%, -2.50%]` | 0.1384 | **no** |
| `ndcg@5` | `S0_bm25` vs `S6_hipporag_ppr` | 20 | 74.20% | 97.54% | -23.34% | `[-39.56%, -10.01%]` | 0.0055 | **YES** |
| `recall@5` | `S0_bm25` vs `S6_hipporag_ppr` | 20 | 85.00% | 100.00% | -15.00% | `[-30.00%, -2.50%]` | 0.1384 | **no** |
| `ndcg@5` | `S0_bm25` vs `S7_raptor_tree` | 20 | 74.20% | 97.54% | -23.34% | `[-39.56%, -10.01%]` | 0.0055 | **YES** |
| `recall@5` | `S0_bm25` vs `S7_raptor_tree` | 20 | 85.00% | 100.00% | -15.00% | `[-30.00%, -2.50%]` | 0.1384 | **no** |
| `ndcg@5` | `S0_bm25` vs `SAG_prod` | 20 | 74.20% | 94.95% | -20.75% | `[-34.64%, -9.17%]` | 0.0055 | **YES** |
| `recall@5` | `S0_bm25` vs `SAG_prod` | 20 | 85.00% | 100.00% | -15.00% | `[-30.00%, -2.50%]` | 0.1384 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S2_hybrid_rrf` | 20 | 97.35% | 91.62% | +5.73% | `[-1.20%, +18.80%]` | 0.5087 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S2_hybrid_rrf` | 20 | 100.00% | 95.00% | +5.00% | `[+0.00%, +15.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S3_hybrid_rerank` | 20 | 97.35% | 97.75% | -0.40% | `[-5.54%, +5.13%]` | 1.0000 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S3_hybrid_rerank` | 20 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S5_graphrag` | 20 | 97.35% | 91.06% | +6.29% | `[-1.95%, +15.28%]` | 0.2264 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S5_graphrag` | 20 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S6_hipporag_ppr` | 20 | 97.35% | 97.54% | -0.19% | `[-1.20%, +0.64%]` | 1.0000 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S6_hipporag_ppr` | 20 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S7_raptor_tree` | 20 | 97.35% | 97.54% | -0.19% | `[-1.20%, +0.64%]` | 1.0000 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S7_raptor_tree` | 20 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `SAG_prod` | 20 | 97.35% | 94.95% | +2.40% | `[-0.46%, +7.06%]` | 0.3738 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `SAG_prod` | 20 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 20 | 91.62% | 97.75% | -6.13% | `[-15.19%, +0.07%]` | 0.2684 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 20 | 95.00% | 100.00% | -5.00% | `[-15.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S5_graphrag` | 20 | 91.62% | 91.06% | +0.56% | `[-14.97%, +12.08%]` | 0.9740 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S5_graphrag` | 20 | 95.00% | 100.00% | -5.00% | `[-15.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S6_hipporag_ppr` | 20 | 91.62% | 97.54% | -5.92% | `[-19.39%, +1.23%]` | 0.5087 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S6_hipporag_ppr` | 20 | 95.00% | 100.00% | -5.00% | `[-15.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S7_raptor_tree` | 20 | 91.62% | 97.54% | -5.92% | `[-19.39%, +1.23%]` | 0.5087 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S7_raptor_tree` | 20 | 95.00% | 100.00% | -5.00% | `[-15.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `SAG_prod` | 20 | 91.62% | 94.95% | -3.33% | `[-12.44%, +2.11%]` | 0.5087 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `SAG_prod` | 20 | 95.00% | 100.00% | -5.00% | `[-15.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S5_graphrag` | 20 | 97.75% | 91.06% | +6.69% | `[-2.25%, +15.42%]` | 0.1924 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `S5_graphrag` | 20 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S6_hipporag_ppr` | 20 | 97.75% | 97.54% | +0.21% | `[-5.32%, +5.54%]` | 1.0000 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `S6_hipporag_ppr` | 20 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S7_raptor_tree` | 20 | 97.75% | 97.54% | +0.21% | `[-5.32%, +5.54%]` | 1.0000 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `S7_raptor_tree` | 20 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `SAG_prod` | 20 | 97.75% | 94.95% | +2.81% | `[-0.40%, +7.25%]` | 0.2509 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `SAG_prod` | 20 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S5_graphrag` vs `S6_hipporag_ppr` | 20 | 91.06% | 97.54% | -6.48% | `[-15.11%, +1.81%]` | 0.1844 | **no** |
| `recall@5` | `S5_graphrag` vs `S6_hipporag_ppr` | 20 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S5_graphrag` vs `S7_raptor_tree` | 20 | 91.06% | 97.54% | -6.48% | `[-15.11%, +1.81%]` | 0.1844 | **no** |
| `recall@5` | `S5_graphrag` vs `S7_raptor_tree` | 20 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S5_graphrag` vs `SAG_prod` | 20 | 91.06% | 94.95% | -3.88% | `[-12.88%, +5.43%]` | 0.4843 | **no** |
| `recall@5` | `S5_graphrag` vs `SAG_prod` | 20 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S6_hipporag_ppr` vs `S7_raptor_tree` | 20 | 97.54% | 97.54% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `recall@5` | `S6_hipporag_ppr` vs `S7_raptor_tree` | 20 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S6_hipporag_ppr` vs `SAG_prod` | 20 | 97.54% | 94.95% | +2.59% | `[+0.00%, +7.38%]` | 0.2659 | **no** |
| `recall@5` | `S6_hipporag_ppr` vs `SAG_prod` | 20 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S7_raptor_tree` vs `SAG_prod` | 20 | 97.54% | 94.95% | +2.59% | `[+0.00%, +7.38%]` | 0.2659 | **no** |
| `recall@5` | `S7_raptor_tree` vs `SAG_prod` | 20 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
