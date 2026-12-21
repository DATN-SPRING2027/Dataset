# Clean RAG & SAG Benchmark v2 — Org 1: Northstar Commerce Systems (Clean Zero-Leakage)

## 1. Provenance, Anti-Leakage Certificate & Pinned Hardware
- **Dataset Key**: `org1_northstar` (`split=all`, `205` docs, `56` questions)
- **Corpus SHA-256**: `e5da1161db37c2f1...` | **Questions SHA-256**: `51aae9d75f5c5d9c...`
- **Integrity Gates**: `anti_leakage_passed=True` | `flexible_k_used=False` | `post_hoc_harness_filtering=False` | `cache_replay_used=False`
- **Hardware (Shared Single-Node)**: GPU=`NVIDIA L40S` (44.99 GB VRAM) | CPU=`24` cores | RAM=`902.91` GB | Qdrant=`local_loopback_127.0.0.1:6333` | Postgres=`local_loopback_127.0.0.1:5432`
- **Shared Model Stack**: Embedder=`Qwen/Qwen3-Embedding-0.6B` | Reranker=`BAAI/bge-reranker-v2-m3` | Generator=`Qwen/Qwen2.5-7B-Instruct` (`temp=0.0`) | Judge=`disabled`
- **Protocol**: `top_k=5` | Warmup=`3` dummy queries | Latency Passes=`1`

## 2. Same-Hardware Controlled Retrieval Scorecard (Strict Fixed-K BEIR/MTEB)

| System | nDCG@5 (95% CI) | Recall@5 (95% CI) | MRR@5 | MAP@5 | P@5 (Fixed) | nDCG@10 | Recall@10 | Avg Ret. Docs |
| :--- | :--- | :--- | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | **62.22%** (`52.0–72.5%`) | **68.21%** (`57.1–79.0%`) | 67.47% | 56.90% | 17.78% | 65.21% | 75.93% | 9.94 |
| `S4_vanilla_rag` | **52.63%** (`42.6–63.0%`) | **61.11%** (`50.6–71.6%`) | 55.77% | 46.27% | 16.30% | 57.48% | 74.38% | 9.96 |
| `S2_hybrid_rrf` | **64.74%** (`54.4–74.9%`) | **71.91%** (`61.4–81.8%`) | 68.27% | 59.24% | 18.89% | 67.92% | 79.94% | 10.00 |
| `S3_hybrid_rerank` | **73.31%** (`64.2–81.9%`) | **77.16%** (`67.9–85.8%`) | 80.15% | 68.13% | 21.11% | 75.27% | 82.10% | 9.93 |
| `S5_graphrag` | **35.51%** (`24.8–46.2%`) | **43.21%** (`30.9–54.9%`) | 36.82% | 30.75% | 11.48% | 43.19% | 64.81% | 15.00 |
| `S6_hipporag_ppr` | **56.74%** (`46.2–67.4%`) | **62.04%** (`51.2–72.5%`) | 62.41% | 51.05% | 16.67% | 61.27% | 74.07% | 15.00 |
| `S7_raptor_tree` | **55.55%** (`45.1–66.3%`) | **60.19%** (`49.1–71.3%`) | 61.79% | 49.97% | 16.30% | 60.06% | 72.22% | 14.44 |
| `SAG_prod` | **72.21%** (`62.9–81.2%`) | **75.93%** (`66.0–84.9%`) | 77.78% | 67.29% | 21.11% | 72.21% | 75.93% | 4.41 |

## 3. End-to-End RAG Quality, Grounding & Independent Judge (Same Hardware)

| System | Cit. P | Cit. R | Cit. F1 | Mandatory Cov. (Ans-Only) | Abstention F1 | False Refusal | Must-Not-Cite Viol. | Faithfulness (1–5) | Relevance (1–5) | Correctness (1–5) |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 61.11% | 50.93% | 53.70% | 25.00% | 25.00% | 22.22% | 4 | — | — | — |
| `S4_vanilla_rag` | 37.04% | 31.48% | 32.72% | 11.11% | 12.90% | 50.00% | 2 | — | — | — |
| `S2_hybrid_rrf` | 52.47% | 45.06% | 47.53% | 13.89% | 20.00% | 29.63% | 4 | — | — | — |
| `S3_hybrid_rerank` | 54.63% | 49.38% | 50.56% | 25.00% | 25.00% | 22.22% | 4 | — | — | — |
| `S5_graphrag` | 28.40% | 25.93% | 26.36% | 11.11% | 14.81% | 42.59% | 3 | — | — | — |
| `S6_hipporag_ppr` | 46.91% | 40.74% | 42.72% | 11.11% | 14.29% | 44.44% | 2 | — | — | — |
| `S7_raptor_tree` | 44.41% | 40.12% | 40.78% | 27.78% | 20.00% | 29.63% | 2 | — | — | — |
| `SAG_prod` | 50.83% | 51.23% | 48.15% | 19.44% | 12.50% | 24.07% | 5 | — | — | — |

## 4. Hardware Performance & Efficiency (Single-Node Loopback)

| System | Ingest (s) | Ingest docs/s | Ingest LLM Tok | Retrieval p50 / p95 (ms) | TTFT p50 / p95 (ms) | E2E p50 / p95 (ms) | Avg Tokens/Q | Peak VRAM (GB) | Errors |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 0.12 | 1665.26 | 0 | 4.4 / 7.2 | 141.9 / 210.3 | 1240.3 / 2721.8 | 1982.6 | 28.01 | 0 |
| `S4_vanilla_rag` | 14.61 | 14.03 | 0 | 25.8 / 32.1 | 122.0 / 183.6 | 934.6 / 2166.9 | 1461.4 | 29.57 | 0 |
| `S2_hybrid_rrf` | 17.19 | 11.92 | 0 | 31.4 / 42.2 | 177.8 / 237.0 | 1092.4 / 2666.6 | 2040.0 | 30.60 | 0 |
| `S3_hybrid_rerank` | 17.11 | 11.98 | 0 | 107.1 / 154.7 | 280.5 / 384.3 | 1350.2 / 3043.1 | 2381.3 | 30.60 | 0 |
| `S5_graphrag` | 654.39 | 0.31 | 1,119,748 | 111.9 / 118.5 | 331.6 / 363.1 | 1247.0 / 3560.9 | 2624.6 | 30.61 | 0 |
| `S6_hipporag_ppr` | 430.55 | 0.48 | 906,881 | 574.8 / 1082.6 | 768.5 / 1173.3 | 1794.1 / 2813.5 | 1953.8 | 30.61 | 0 |
| `S7_raptor_tree` | 120.45 | 1.70 | 387,262 | 55.0 / 57.3 | 243.4 / 309.3 | 1331.0 / 6774.4 | 2302.2 | 30.61 | 0 |
| `SAG_prod` | 505.86 | 0.41 | 0 | 351.7 / 768.7 | 1640.3 / 2552.4 | 1607.0 / 2553.5 | 2680.6 | 33.05 | 0 |

## 5. Per-Tier Breakdown (nDCG@5 / Recall@5)

| System | contradiction (nDCG@5 / R@5) | multi_hop (nDCG@5 / R@5) | single_hop (nDCG@5 / R@5) |
| :--- | --: | --: | --: |
| `S0_bm25` | 76.89% / 83.33% | 44.42% / 41.67% | 72.29% / 83.87% |
| `S4_vanilla_rag` | 55.03% / 66.67% | 34.37% / 40.00% | 64.17% / 74.19% |
| `S2_hybrid_rrf` | 84.43% / 83.33% | 43.35% / 46.67% | 76.63% / 87.10% |
| `S3_hybrid_rerank` | 84.43% / 83.33% | 56.38% / 55.83% | 83.16% / 90.32% |
| `S5_graphrag` | 16.67% / 33.33% | 25.48% / 31.67% | 43.80% / 51.61% |
| `S6_hipporag_ppr` | 43.55% / 50.00% | 42.55% / 45.00% | 67.17% / 74.19% |
| `S7_raptor_tree` | 43.55% / 50.00% | 43.68% / 45.00% | 64.37% / 70.97% |
| `SAG_prod` | 76.89% / 83.33% | 57.13% / 57.50% | 81.49% / 87.10% |

## 6. Paired Bootstrap Statistical Significance (95% CI, Two-Sided p-value)

| Metric | System A vs System B | n | Mean A | Mean B | Delta (A - B) | 95% CI | p-value | Significant? |
| :--- | :--- | --: | --: | --: | --: | :--- | --: | :-: |
| `ndcg@5` | `S0_bm25` vs `S4_vanilla_rag` | 54 | 62.22% | 52.63% | +9.60% | `[-0.73%, +20.16%]` | 0.0845 | **no** |
| `recall@5` | `S0_bm25` vs `S4_vanilla_rag` | 54 | 68.21% | 61.11% | +7.10% | `[-2.78%, +17.90%]` | 0.2149 | **no** |
| `ndcg@5` | `S0_bm25` vs `S2_hybrid_rrf` | 54 | 62.22% | 64.74% | -2.51% | `[-9.73%, +5.32%]` | 0.4813 | **no** |
| `recall@5` | `S0_bm25` vs `S2_hybrid_rrf` | 54 | 68.21% | 71.91% | -3.70% | `[-9.88%, +1.85%]` | 0.2944 | **no** |
| `ndcg@5` | `S0_bm25` vs `S3_hybrid_rerank` | 54 | 62.22% | 73.31% | -11.09% | `[-18.94%, -3.36%]` | 0.0055 | **YES** |
| `recall@5` | `S0_bm25` vs `S3_hybrid_rerank` | 54 | 68.21% | 77.16% | -8.95% | `[-16.05%, -2.47%]` | 0.0145 | **YES** |
| `ndcg@5` | `S0_bm25` vs `S5_graphrag` | 54 | 62.22% | 35.51% | +26.72% | `[+14.57%, +40.00%]` | 0.0010 | **YES** |
| `recall@5` | `S0_bm25` vs `S5_graphrag` | 54 | 68.21% | 43.21% | +25.00% | `[+12.04%, +38.89%]` | 0.0010 | **YES** |
| `ndcg@5` | `S0_bm25` vs `S6_hipporag_ppr` | 54 | 62.22% | 56.74% | +5.48% | `[-4.15%, +15.91%]` | 0.2834 | **no** |
| `recall@5` | `S0_bm25` vs `S6_hipporag_ppr` | 54 | 68.21% | 62.04% | +6.17% | `[-3.09%, +15.74%]` | 0.2099 | **no** |
| `ndcg@5` | `S0_bm25` vs `S7_raptor_tree` | 54 | 62.22% | 55.55% | +6.67% | `[-3.65%, +17.36%]` | 0.2049 | **no** |
| `recall@5` | `S0_bm25` vs `S7_raptor_tree` | 54 | 68.21% | 60.19% | +8.02% | `[-1.54%, +18.83%]` | 0.1294 | **no** |
| `ndcg@5` | `S0_bm25` vs `SAG_prod` | 54 | 62.22% | 72.21% | -9.99% | `[-17.40%, -2.43%]` | 0.0090 | **YES** |
| `recall@5` | `S0_bm25` vs `SAG_prod` | 54 | 68.21% | 75.93% | -7.72% | `[-15.43%, -0.31%]` | 0.0615 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S2_hybrid_rrf` | 54 | 52.63% | 64.74% | -12.11% | `[-20.44%, -4.47%]` | 0.0050 | **YES** |
| `recall@5` | `S4_vanilla_rag` vs `S2_hybrid_rrf` | 54 | 61.11% | 71.91% | -10.80% | `[-20.68%, -1.54%]` | 0.0445 | **YES** |
| `ndcg@5` | `S4_vanilla_rag` vs `S3_hybrid_rerank` | 54 | 52.63% | 73.31% | -20.69% | `[-29.37%, -11.99%]` | 0.0005 | **YES** |
| `recall@5` | `S4_vanilla_rag` vs `S3_hybrid_rerank` | 54 | 61.11% | 77.16% | -16.05% | `[-25.31%, -7.72%]` | 0.0015 | **YES** |
| `ndcg@5` | `S4_vanilla_rag` vs `S5_graphrag` | 54 | 52.63% | 35.51% | +17.12% | `[+8.03%, +26.91%]` | 0.0010 | **YES** |
| `recall@5` | `S4_vanilla_rag` vs `S5_graphrag` | 54 | 61.11% | 43.21% | +17.90% | `[+7.41%, +29.32%]` | 0.0015 | **YES** |
| `ndcg@5` | `S4_vanilla_rag` vs `S6_hipporag_ppr` | 54 | 52.63% | 56.74% | -4.12% | `[-9.66%, +1.11%]` | 0.1369 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S6_hipporag_ppr` | 54 | 61.11% | 62.04% | -0.93% | `[-6.48%, +4.63%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S7_raptor_tree` | 54 | 52.63% | 55.55% | -2.93% | `[-8.71%, +3.33%]` | 0.3623 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S7_raptor_tree` | 54 | 61.11% | 60.19% | +0.93% | `[-5.56%, +8.33%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `SAG_prod` | 54 | 52.63% | 72.21% | -19.59% | `[-28.83%, -11.18%]` | 0.0005 | **YES** |
| `recall@5` | `S4_vanilla_rag` vs `SAG_prod` | 54 | 61.11% | 75.93% | -14.81% | `[-25.00%, -5.25%]` | 0.0060 | **YES** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 54 | 64.74% | 73.31% | -8.57% | `[-17.09%, +0.17%]` | 0.0600 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 54 | 71.91% | 77.16% | -5.25% | `[-12.65%, +2.16%]` | 0.2054 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S5_graphrag` | 54 | 64.74% | 35.51% | +29.23% | `[+19.12%, +40.08%]` | 0.0005 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `S5_graphrag` | 54 | 71.91% | 43.21% | +28.70% | `[+16.67%, +41.05%]` | 0.0005 | **YES** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S6_hipporag_ppr` | 54 | 64.74% | 56.74% | +8.00% | `[+1.57%, +14.60%]` | 0.0220 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `S6_hipporag_ppr` | 54 | 71.91% | 62.04% | +9.88% | `[+2.16%, +18.52%]` | 0.0240 | **YES** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S7_raptor_tree` | 54 | 64.74% | 55.55% | +9.19% | `[+2.82%, +15.99%]` | 0.0085 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `S7_raptor_tree` | 54 | 71.91% | 60.19% | +11.73% | `[+3.40%, +21.30%]` | 0.0100 | **YES** |
| `ndcg@5` | `S2_hybrid_rrf` vs `SAG_prod` | 54 | 64.74% | 72.21% | -7.47% | `[-15.48%, +1.05%]` | 0.0835 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `SAG_prod` | 54 | 71.91% | 75.93% | -4.01% | `[-11.73%, +4.32%]` | 0.3898 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S5_graphrag` | 54 | 73.31% | 35.51% | +37.80% | `[+27.58%, +48.63%]` | 0.0005 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S5_graphrag` | 54 | 77.16% | 43.21% | +33.95% | `[+22.22%, +46.60%]` | 0.0005 | **YES** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S6_hipporag_ppr` | 54 | 73.31% | 56.74% | +16.57% | `[+7.51%, +25.71%]` | 0.0015 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S6_hipporag_ppr` | 54 | 77.16% | 62.04% | +15.12% | `[+6.79%, +24.38%]` | 0.0025 | **YES** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S7_raptor_tree` | 54 | 73.31% | 55.55% | +17.76% | `[+8.46%, +26.89%]` | 0.0010 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S7_raptor_tree` | 54 | 77.16% | 60.19% | +16.98% | `[+8.33%, +26.54%]` | 0.0010 | **YES** |
| `ndcg@5` | `S3_hybrid_rerank` vs `SAG_prod` | 54 | 73.31% | 72.21% | +1.10% | `[-5.66%, +8.10%]` | 0.7771 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `SAG_prod` | 54 | 77.16% | 75.93% | +1.23% | `[-4.63%, +7.72%]` | 0.7756 | **no** |
| `ndcg@5` | `S5_graphrag` vs `S6_hipporag_ppr` | 54 | 35.51% | 56.74% | -21.23% | `[-30.25%, -13.37%]` | 0.0005 | **YES** |
| `recall@5` | `S5_graphrag` vs `S6_hipporag_ppr` | 54 | 43.21% | 62.04% | -18.83% | `[-29.63%, -8.95%]` | 0.0010 | **YES** |
| `ndcg@5` | `S5_graphrag` vs `S7_raptor_tree` | 54 | 35.51% | 55.55% | -20.04% | `[-29.08%, -11.73%]` | 0.0005 | **YES** |
| `recall@5` | `S5_graphrag` vs `S7_raptor_tree` | 54 | 43.21% | 60.19% | -16.98% | `[-27.16%, -7.72%]` | 0.0015 | **YES** |
| `ndcg@5` | `S5_graphrag` vs `SAG_prod` | 54 | 35.51% | 72.21% | -36.70% | `[-47.65%, -26.20%]` | 0.0005 | **YES** |
| `recall@5` | `S5_graphrag` vs `SAG_prod` | 54 | 43.21% | 75.93% | -32.72% | `[-44.44%, -20.99%]` | 0.0005 | **YES** |
| `ndcg@5` | `S6_hipporag_ppr` vs `S7_raptor_tree` | 54 | 56.74% | 55.55% | +1.19% | `[-0.71%, +3.68%]` | 0.3683 | **no** |
| `recall@5` | `S6_hipporag_ppr` vs `S7_raptor_tree` | 54 | 62.04% | 60.19% | +1.85% | `[+0.00%, +5.56%]` | 1.0000 | **no** |
| `ndcg@5` | `S6_hipporag_ppr` vs `SAG_prod` | 54 | 56.74% | 72.21% | -15.47% | `[-24.28%, -6.94%]` | 0.0025 | **YES** |
| `recall@5` | `S6_hipporag_ppr` vs `SAG_prod` | 54 | 62.04% | 75.93% | -13.89% | `[-24.38%, -4.01%]` | 0.0125 | **YES** |
| `ndcg@5` | `S7_raptor_tree` vs `SAG_prod` | 54 | 55.55% | 72.21% | -16.66% | `[-26.08%, -7.74%]` | 0.0025 | **YES** |
| `recall@5` | `S7_raptor_tree` vs `SAG_prod` | 54 | 60.19% | 75.93% | -15.74% | `[-26.85%, -5.25%]` | 0.0075 | **YES** |
