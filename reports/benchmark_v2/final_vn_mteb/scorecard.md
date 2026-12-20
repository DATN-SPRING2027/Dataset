# Clean RAG & SAG Benchmark v2 — VN-MTEB RAG Bench 2026 (Local 130-doc Subset: ZaloLegal + HotpotQA-VN)

## 1. Provenance, Anti-Leakage Certificate & Pinned Hardware
- **Dataset Key**: `vn_mteb` (`split=all`, `130` docs, `50` questions)
- **Corpus SHA-256**: `ccf851173f924da2...` | **Questions SHA-256**: `163d3b59acee6d4c...`
- **Integrity Gates**: `anti_leakage_passed=True` | `flexible_k_used=False` | `post_hoc_harness_filtering=False` | `cache_replay_used=False`
- **Hardware (Shared Single-Node)**: GPU=`NVIDIA L40S` (44.99 GB VRAM) | CPU=`24` cores | RAM=`902.82` GB | Qdrant=`local_loopback_127.0.0.1:6333` | Postgres=`local_loopback_127.0.0.1:5432`
- **Shared Model Stack**: Embedder=`Qwen/Qwen3-Embedding-0.6B` | Reranker=`BAAI/bge-reranker-v2-m3` | Generator=`Qwen/Qwen2.5-7B-Instruct` (`temp=0.0`) | Judge=`disabled`
- **Protocol**: `top_k=5` | Warmup=`3` dummy queries | Latency Passes=`1`

## 2. Same-Hardware Controlled Retrieval Scorecard (Strict Fixed-K BEIR/MTEB)

| System | nDCG@5 (95% CI) | Recall@5 (95% CI) | MRR@5 | MAP@5 | P@5 (Fixed) | nDCG@10 | Recall@10 | Avg Ret. Docs |
| :--- | :--- | :--- | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | **95.48%** (`91.3–98.9%`) | **98.00%** (`95.0–100.0%`) | 96.17% | 93.83% | 27.20% | 96.29% | 100.00% | 9.90 |
| `S4_vanilla_rag` | **97.93%** (`95.0–100.0%`) | **99.00%** (`97.0–100.0%`) | 98.50% | 97.17% | 27.60% | 98.36% | 100.00% | 9.18 |
| `S2_hybrid_rrf` | **96.33%** (`92.9–99.3%`) | **100.00%** (`100.0–100.0%`) | 95.50% | 94.80% | 28.00% | 96.33% | 100.00% | 9.98 |
| `S3_hybrid_rerank` | **99.26%** (`97.8–100.0%`) | **100.00%** (`100.0–100.0%`) | 99.00% | 99.00% | 28.00% | 99.26% | 100.00% | 9.30 |
| `S5_graphrag` | **94.55%** (`90.4–98.1%`) | **99.00%** (`97.0–100.0%`) | 94.17% | 92.50% | 27.60% | 94.91% | 100.00% | 15.00 |
| `S6_hipporag_ppr` | **96.61%** (`92.8–99.3%`) | **99.00%** (`97.0–100.0%`) | 96.50% | 95.50% | 27.60% | 97.02% | 100.00% | 15.00 |
| `S7_raptor_tree` | **96.45%** (`92.8–99.3%`) | **99.00%** (`97.0–100.0%`) | 96.50% | 95.17% | 27.60% | 96.89% | 100.00% | 15.00 |
| `SAG_prod` | **97.84%** (`94.8–100.0%`) | **99.00%** (`97.0–100.0%`) | 98.40% | 97.07% | 27.60% | 97.84% | 99.00% | 3.28 |

## 3. End-to-End RAG Quality, Grounding & Independent Judge (Same Hardware)

| System | Cit. P | Cit. R | Cit. F1 | Mandatory Cov. (Ans-Only) | Abstention F1 | False Refusal | Must-Not-Cite Viol. | Faithfulness (1–5) | Relevance (1–5) | Correctness (1–5) |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 65.00% | 60.00% | 61.33% | — | — | 22.00% | 0 | — | — | — |
| `S4_vanilla_rag` | 63.00% | 57.00% | 58.67% | — | — | 20.00% | 0 | — | — | — |
| `S2_hybrid_rrf` | 67.00% | 60.00% | 62.00% | — | — | 20.00% | 0 | — | — | — |
| `S3_hybrid_rerank` | 73.67% | 68.00% | 69.00% | — | — | 16.00% | 0 | — | — | — |
| `S5_graphrag` | 75.67% | 68.00% | 70.00% | — | — | 12.00% | 0 | — | — | — |
| `S6_hipporag_ppr` | 70.00% | 62.00% | 64.33% | — | — | 22.00% | 0 | — | — | — |
| `S7_raptor_tree` | 78.67% | 71.00% | 73.00% | — | — | 8.00% | 0 | — | — | — |
| `SAG_prod` | 82.00% | 75.00% | 76.67% | — | — | 16.00% | 0 | — | — | — |

## 4. Hardware Performance & Efficiency (Single-Node Loopback)

| System | Ingest (s) | Ingest docs/s | Ingest LLM Tok | Retrieval p50 / p95 (ms) | TTFT p50 / p95 (ms) | E2E p50 / p95 (ms) | Avg Tokens/Q | Peak VRAM (GB) | Errors |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 0.01 | 10356.05 | 0 | 0.8 / 1.0 | 125.1 / 224.9 | 1858.3 / 5118.0 | 1879.2 | 28.02 | 0 |
| `S4_vanilla_rag` | 2.05 | 63.26 | 0 | 21.9 / 26.4 | 88.5 / 178.7 | 2016.0 / 6546.8 | 1433.1 | 29.05 | 0 |
| `S2_hybrid_rrf` | 1.94 | 67.06 | 0 | 22.2 / 25.3 | 95.0 / 225.9 | 1897.9 / 6682.3 | 1857.7 | 29.30 | 0 |
| `S3_hybrid_rerank` | 1.92 | 67.64 | 0 | 83.4 / 89.1 | 184.2 / 306.8 | 1932.8 / 6745.5 | 1928.4 | 29.30 | 0 |
| `S5_graphrag` | 114.33 | 1.14 | 153,385 | 37.2 / 38.5 | 167.2 / 282.9 | 2099.2 / 6864.9 | 2098.9 | 29.30 | 0 |
| `S6_hipporag_ppr` | 63.40 | 2.05 | 91,397 | 580.5 / 1040.8 | 660.8 / 1194.8 | 2547.3 / 7489.5 | 1796.9 | 29.30 | 0 |
| `S7_raptor_tree` | 28.66 | 4.54 | 49,250 | 22.3 / 22.9 | 162.2 / 284.8 | 2110.2 / 5148.9 | 2304.7 | 29.30 | 0 |
| `SAG_prod` | 149.19 | 0.87 | 0 | 344.9 / 1886.7 | 2524.1 / 3415.1 | 2445.7 / 3418.2 | 2498.0 | 28.65 | 0 |

## 5. Per-Tier Breakdown (nDCG@5 / Recall@5)

| System | multi_hop (nDCG@5 / R@5) | single_hop_legal (nDCG@5 / R@5) |
| :--- | --: | --: |
| `S0_bm25` | 93.39% / 95.00% | 96.87% / 100.00% |
| `S4_vanilla_rag` | 97.66% / 97.50% | 98.10% / 100.00% |
| `S2_hybrid_rrf` | 97.37% / 100.00% | 95.64% / 100.00% |
| `S3_hybrid_rerank` | 100.00% / 100.00% | 98.77% / 100.00% |
| `S5_graphrag` | 97.26% / 97.50% | 92.74% / 100.00% |
| `S6_hipporag_ppr` | 98.07% / 97.50% | 95.64% / 100.00% |
| `S7_raptor_tree` | 97.66% / 97.50% | 95.64% / 100.00% |
| `SAG_prod` | 97.66% / 97.50% | 97.96% / 100.00% |

## 6. Paired Bootstrap Statistical Significance (95% CI, Two-Sided p-value)

| Metric | System A vs System B | n | Mean A | Mean B | Delta (A - B) | 95% CI | p-value | Significant? |
| :--- | :--- | --: | --: | --: | --: | :--- | --: | :-: |
| `ndcg@5` | `S0_bm25` vs `S4_vanilla_rag` | 50 | 95.48% | 97.93% | -2.45% | `[-5.02%, -0.48%]` | 0.0310 | **YES** |
| `recall@5` | `S0_bm25` vs `S4_vanilla_rag` | 50 | 98.00% | 99.00% | -1.00% | `[-3.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S0_bm25` vs `S2_hybrid_rrf` | 50 | 95.48% | 96.33% | -0.85% | `[-3.02%, +1.42%]` | 0.4348 | **no** |
| `recall@5` | `S0_bm25` vs `S2_hybrid_rrf` | 50 | 98.00% | 100.00% | -2.00% | `[-5.00%, +0.00%]` | 0.5137 | **no** |
| `ndcg@5` | `S0_bm25` vs `S3_hybrid_rerank` | 50 | 95.48% | 99.26% | -3.78% | `[-7.74%, -0.80%]` | 0.0175 | **YES** |
| `recall@5` | `S0_bm25` vs `S3_hybrid_rerank` | 50 | 98.00% | 100.00% | -2.00% | `[-5.00%, +0.00%]` | 0.5137 | **no** |
| `ndcg@5` | `S0_bm25` vs `S5_graphrag` | 50 | 95.48% | 94.55% | +0.93% | `[-3.29%, +5.37%]` | 0.7036 | **no** |
| `recall@5` | `S0_bm25` vs `S5_graphrag` | 50 | 98.00% | 99.00% | -1.00% | `[-3.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S0_bm25` vs `S6_hipporag_ppr` | 50 | 95.48% | 96.61% | -1.13% | `[-4.44%, +2.05%]` | 0.4248 | **no** |
| `recall@5` | `S0_bm25` vs `S6_hipporag_ppr` | 50 | 98.00% | 99.00% | -1.00% | `[-3.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S0_bm25` vs `S7_raptor_tree` | 50 | 95.48% | 96.45% | -0.97% | `[-4.16%, +2.11%]` | 0.4663 | **no** |
| `recall@5` | `S0_bm25` vs `S7_raptor_tree` | 50 | 98.00% | 99.00% | -1.00% | `[-3.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S0_bm25` vs `SAG_prod` | 50 | 95.48% | 97.84% | -2.36% | `[-5.22%, -0.23%]` | 0.0720 | **no** |
| `recall@5` | `S0_bm25` vs `SAG_prod` | 50 | 98.00% | 99.00% | -1.00% | `[-3.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S2_hybrid_rrf` | 50 | 97.93% | 96.33% | +1.59% | `[-0.02%, +3.92%]` | 0.2374 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S2_hybrid_rrf` | 50 | 99.00% | 100.00% | -1.00% | `[-3.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S3_hybrid_rerank` | 50 | 97.93% | 99.26% | -1.33% | `[-3.31%, +0.00%]` | 0.2639 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S3_hybrid_rerank` | 50 | 99.00% | 100.00% | -1.00% | `[-3.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S5_graphrag` | 50 | 97.93% | 94.55% | +3.38% | `[+0.46%, +7.11%]` | 0.0710 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S5_graphrag` | 50 | 99.00% | 99.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S6_hipporag_ppr` | 50 | 97.93% | 96.61% | +1.32% | `[-0.32%, +3.69%]` | 0.4758 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S6_hipporag_ppr` | 50 | 99.00% | 99.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S7_raptor_tree` | 50 | 97.93% | 96.45% | +1.48% | `[+0.00%, +3.69%]` | 0.4758 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S7_raptor_tree` | 50 | 99.00% | 99.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `SAG_prod` | 50 | 97.93% | 97.84% | +0.09% | `[-0.39%, +0.57%]` | 1.0000 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `SAG_prod` | 50 | 99.00% | 99.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 50 | 96.33% | 99.26% | -2.93% | `[-5.97%, -0.70%]` | 0.0660 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 50 | 100.00% | 100.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S5_graphrag` | 50 | 96.33% | 94.55% | +1.78% | `[-1.33%, +4.91%]` | 0.2934 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S5_graphrag` | 50 | 100.00% | 99.00% | +1.00% | `[+0.00%, +3.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S6_hipporag_ppr` | 50 | 96.33% | 96.61% | -0.28% | `[-2.51%, +1.92%]` | 1.0000 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S6_hipporag_ppr` | 50 | 100.00% | 99.00% | +1.00% | `[+0.00%, +3.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S7_raptor_tree` | 50 | 96.33% | 96.45% | -0.12% | `[-2.35%, +2.08%]` | 1.0000 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S7_raptor_tree` | 50 | 100.00% | 99.00% | +1.00% | `[+0.00%, +3.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `SAG_prod` | 50 | 96.33% | 97.84% | -1.51% | `[-3.99%, +0.27%]` | 0.2374 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `SAG_prod` | 50 | 100.00% | 99.00% | +1.00% | `[+0.00%, +3.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S5_graphrag` | 50 | 99.26% | 94.55% | +4.71% | `[+1.62%, +8.69%]` | 0.0090 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S5_graphrag` | 50 | 100.00% | 99.00% | +1.00% | `[+0.00%, +3.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S6_hipporag_ppr` | 50 | 99.26% | 96.61% | +2.65% | `[+0.40%, +5.71%]` | 0.1189 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `S6_hipporag_ppr` | 50 | 100.00% | 99.00% | +1.00% | `[+0.00%, +3.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S7_raptor_tree` | 50 | 99.26% | 96.45% | +2.81% | `[+0.56%, +6.00%]` | 0.0580 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `S7_raptor_tree` | 50 | 100.00% | 99.00% | +1.00% | `[+0.00%, +3.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `SAG_prod` | 50 | 99.26% | 97.84% | +1.42% | `[+0.00%, +3.46%]` | 0.2559 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `SAG_prod` | 50 | 100.00% | 99.00% | +1.00% | `[+0.00%, +3.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S5_graphrag` vs `S6_hipporag_ppr` | 50 | 94.55% | 96.61% | -2.06% | `[-5.13%, +0.83%]` | 0.1954 | **no** |
| `recall@5` | `S5_graphrag` vs `S6_hipporag_ppr` | 50 | 99.00% | 99.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S5_graphrag` vs `S7_raptor_tree` | 50 | 94.55% | 96.45% | -1.90% | `[-5.03%, +1.04%]` | 0.2579 | **no** |
| `recall@5` | `S5_graphrag` vs `S7_raptor_tree` | 50 | 99.00% | 99.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S5_graphrag` vs `SAG_prod` | 50 | 94.55% | 97.84% | -3.29% | `[-6.98%, -0.45%]` | 0.1089 | **no** |
| `recall@5` | `S5_graphrag` vs `SAG_prod` | 50 | 99.00% | 99.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S6_hipporag_ppr` vs `S7_raptor_tree` | 50 | 96.61% | 96.45% | +0.16% | `[+0.00%, +0.48%]` | 1.0000 | **no** |
| `recall@5` | `S6_hipporag_ppr` vs `S7_raptor_tree` | 50 | 99.00% | 99.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S6_hipporag_ppr` vs `SAG_prod` | 50 | 96.61% | 97.84% | -1.23% | `[-3.69%, +0.41%]` | 0.4758 | **no** |
| `recall@5` | `S6_hipporag_ppr` vs `SAG_prod` | 50 | 99.00% | 99.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S7_raptor_tree` vs `SAG_prod` | 50 | 96.45% | 97.84% | -1.39% | `[-3.85%, +0.32%]` | 0.3633 | **no** |
| `recall@5` | `S7_raptor_tree` vs `SAG_prod` | 50 | 99.00% | 99.00% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
