# Clean RAG & SAG Benchmark v2 — RetrievalCI Bench-v0 (EnterpriseRAG-Bench Stratified)

## 1. Provenance, Anti-Leakage Certificate & Pinned Hardware
- **Dataset Key**: `retrievalci_v0` (`split=all`, `81` docs, `50` questions)
- **Corpus SHA-256**: `60d8bb09feff1484...` | **Questions SHA-256**: `a0ad5ac0c5462e1e...`
- **Integrity Gates**: `anti_leakage_passed=True` | `flexible_k_used=False` | `post_hoc_harness_filtering=False` | `cache_replay_used=False`
- **Hardware (Shared Single-Node)**: GPU=`NVIDIA L40S` (44.99 GB VRAM) | CPU=`24` cores | RAM=`902.91` GB | Qdrant=`local_loopback_127.0.0.1:6333` | Postgres=`local_loopback_127.0.0.1:5432`
- **Shared Model Stack**: Embedder=`Qwen/Qwen3-Embedding-0.6B` | Reranker=`BAAI/bge-reranker-v2-m3` | Generator=`Qwen/Qwen2.5-7B-Instruct` (`temp=0.0`) | Judge=`disabled`
- **Protocol**: `top_k=5` | Warmup=`3` dummy queries | Latency Passes=`2`

## 2. Same-Hardware Controlled Retrieval Scorecard (Strict Fixed-K BEIR/MTEB)

| System | nDCG@5 (95% CI) | Recall@5 (95% CI) | MRR@5 | MAP@5 | P@5 (Fixed) | nDCG@10 | Recall@10 | Avg Ret. Docs |
| :--- | :--- | :--- | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | **97.30%** (`94.4–99.5%`) | **98.15%** (`95.2–100.0%`) | 97.78% | 96.04% | 34.67% | 97.90% | 100.00% | 9.40 |
| `S1_dense` | **95.30%** (`91.0–98.4%`) | **95.37%** (`91.1–98.9%`) | 97.78% | 93.33% | 33.33% | 96.64% | 98.89% | 8.93 |
| `S2_hybrid_rrf` | **97.48%** (`94.9–99.5%`) | **99.17%** (`97.5–100.0%`) | 97.78% | 95.90% | 35.56% | 97.46% | 100.00% | 9.62 |
| `S3_hybrid_rerank` | **99.39%** (`98.5–100.0%`) | **98.89%** (`96.7–100.0%`) | 100.00% | 98.85% | 35.11% | 99.64% | 100.00% | 8.04 |
| `S4_vanilla_rag` | **97.53%** (`95.0–99.6%`) | **97.50%** (`94.4–100.0%`) | 98.89% | 96.30% | 34.67% | 97.81% | 98.89% | 8.58 |
| `SAG_base` | **98.84%** (`97.5–99.9%`) | **98.15%** (`95.2–100.0%`) | 100.00% | 98.07% | 34.67% | 98.35% | 98.15% | 2.64 |
| `SAG_graph_tree` | **98.92%** (`97.6–100.0%`) | **98.06%** (`95.6–100.0%`) | 100.00% | 98.22% | 34.67% | 98.36% | 98.06% | 4.09 |
| `SAG_full` | **98.30%** (`96.9–99.5%`) | **98.61%** (`96.7–100.0%`) | 100.00% | 96.73% | 35.11% | 98.21% | 99.44% | 6.67 |

## 3. End-to-End RAG Quality, Grounding & Independent Judge (Same Hardware)

| System | Cit. P | Cit. R | Cit. F1 | Mandatory Cov. (Ans-Only) | Abstention F1 | False Refusal | Must-Not-Cite Viol. | Faithfulness (1–5) | Relevance (1–5) | Correctness (1–5) |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 84.44% | 68.33% | 73.33% | 40.00% | 83.33% | 4.44% | 0 | — | — | — |
| `S1_dense` | 72.22% | 56.39% | 60.94% | 31.11% | 62.50% | 13.33% | 0 | — | — | — |
| `S2_hybrid_rrf` | 72.22% | 58.43% | 62.35% | 34.44% | 76.92% | 6.67% | 0 | — | — | — |
| `S3_hybrid_rerank` | 93.33% | 75.65% | 80.57% | 38.15% | 100.00% | 0.00% | 0 | — | — | — |
| `S4_vanilla_rag` | 80.00% | 64.91% | 69.38% | 37.41% | 90.91% | 2.22% | 0 | — | — | — |
| `SAG_base` | 92.22% | 79.54% | 83.76% | 22.59% | 83.33% | 4.44% | 0 | — | — | — |
| `SAG_graph_tree` | 88.15% | 76.94% | 80.45% | 21.11% | 83.33% | 4.44% | 0 | — | — | — |
| `SAG_full` | 83.33% | 74.44% | 76.35% | 27.04% | 66.67% | 11.11% | 0 | — | — | — |

## 4. Hardware Performance & Efficiency (Single-Node Loopback)

| System | Ingest (s) | Ingest docs/s | Retrieval p50 / p95 (ms) | TTFT p50 / p95 (ms) | E2E p50 / p95 (ms) | Avg Tokens/Q | Peak VRAM (GB) | Errors |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 0.07 | 1169.63 | 4.3 / 5.6 | 92.8 / 207.6 | 2901.4 / 10998.5 | 2446.5 | 28.01 | 0 |
| `S1_dense` | 6.81 | 11.90 | 25.1 / 29.6 | 79.9 / 220.4 | 2879.1 / 10945.8 | 2319.4 | 29.90 | 0 |
| `S2_hybrid_rrf` | 6.03 | 13.43 | 29.7 / 35.5 | 80.4 / 221.2 | 3337.3 / 10952.4 | 2454.9 | 29.90 | 0 |
| `S3_hybrid_rerank` | 6.12 | 13.24 | 103.8 / 118.2 | 159.9 / 305.9 | 3123.8 / 11046.5 | 2543.4 | 29.90 | 0 |
| `S4_vanilla_rag` | 5.30 | 15.29 | 24.8 / 27.7 | 93.2 / 172.0 | 3031.0 / 10657.3 | 2007.0 | 29.27 | 0 |
| `SAG_base` | 121.60 | 0.67 | 255.8 / 416.4 | 2051.8 / 3816.2 | 1956.3 / 3817.4 | 2929.0 | 29.08 | 0 |
| `SAG_graph_tree` | 222.32 | 0.36 | 1019.9 / 1348.9 | 2735.0 / 5046.6 | 2670.5 / 4943.7 | 3153.3 | 29.00 | 0 |
| `SAG_full` | 220.59 | 0.37 | 5141.9 / 8310.3 | 6950.1 / 11438.6 | 7022.5 / 11439.9 | 5184.7 | 29.02 | 0 |

## 5. Per-Tier Breakdown (nDCG@5 / Recall@5)

| System | contradiction (nDCG@5 / R@5) | multi_hop (nDCG@5 / R@5) | single_hop (nDCG@5 / R@5) |
| :--- | --: | --: | --: |
| `S0_bm25` | 100.00% / 100.00% | 96.81% / 94.44% | 97.05% / 100.00% |
| `S1_dense` | 87.74% / 90.00% | 92.46% / 89.44% | 98.52% / 100.00% |
| `S2_hybrid_rrf` | 98.39% / 100.00% | 97.88% / 97.50% | 97.05% / 100.00% |
| `S3_hybrid_rerank` | 100.00% / 100.00% | 98.18% / 96.67% | 100.00% / 100.00% |
| `S4_vanilla_rag` | 97.54% / 100.00% | 95.87% / 92.50% | 98.52% / 100.00% |
| `SAG_base` | 100.00% / 100.00% | 96.53% / 94.44% | 100.00% / 100.00% |
| `SAG_graph_tree` | 100.00% / 100.00% | 96.76% / 94.17% | 100.00% / 100.00% |
| `SAG_full` | 100.00% / 100.00% | 94.91% / 95.83% | 100.00% / 100.00% |

## 6. Paired Bootstrap Statistical Significance (95% CI, Two-Sided p-value)

| Metric | System A vs System B | n | Mean A | Mean B | Delta (A - B) | 95% CI | p-value | Significant? |
| :--- | :--- | --: | --: | --: | --: | :--- | --: | :-: |
| `ndcg@5` | `S0_bm25` vs `S1_dense` | 45 | 97.30% | 95.30% | +1.99% | `[-2.20%, +6.65%]` | 0.3748 | **no** |
| `recall@5` | `S0_bm25` vs `S1_dense` | 45 | 98.15% | 95.37% | +2.78% | `[+0.00%, +6.67%]` | 0.2634 | **no** |
| `ndcg@5` | `S0_bm25` vs `S2_hybrid_rrf` | 45 | 97.30% | 97.48% | -0.18% | `[-3.73%, +3.06%]` | 0.9375 | **no** |
| `recall@5` | `S0_bm25` vs `S2_hybrid_rrf` | 45 | 98.15% | 99.17% | -1.02% | `[-2.78%, +0.00%]` | 0.4993 | **no** |
| `ndcg@5` | `S0_bm25` vs `S3_hybrid_rerank` | 45 | 97.30% | 99.39% | -2.10% | `[-4.74%, -0.15%]` | 0.1154 | **no** |
| `recall@5` | `S0_bm25` vs `S3_hybrid_rerank` | 45 | 98.15% | 98.89% | -0.74% | `[-2.22%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S0_bm25` vs `S4_vanilla_rag` | 45 | 97.30% | 97.53% | -0.23% | `[-4.03%, +3.35%]` | 0.8971 | **no** |
| `recall@5` | `S0_bm25` vs `S4_vanilla_rag` | 45 | 98.15% | 97.50% | +0.65% | `[-1.94%, +3.70%]` | 0.7641 | **no** |
| `ndcg@5` | `S0_bm25` vs `SAG_base` | 45 | 97.30% | 98.84% | -1.55% | `[-4.65%, +0.72%]` | 0.2989 | **no** |
| `recall@5` | `S0_bm25` vs `SAG_base` | 45 | 98.15% | 98.15% | +0.00% | `[-2.22%, +2.22%]` | 1.0000 | **no** |
| `ndcg@5` | `S0_bm25` vs `SAG_graph_tree` | 45 | 97.30% | 98.92% | -1.62% | `[-4.77%, +0.99%]` | 0.2729 | **no** |
| `recall@5` | `S0_bm25` vs `SAG_graph_tree` | 45 | 98.15% | 98.06% | +0.09% | `[-2.04%, +2.22%]` | 1.0000 | **no** |
| `ndcg@5` | `S0_bm25` vs `SAG_full` | 45 | 97.30% | 98.30% | -1.01% | `[-4.19%, +1.60%]` | 0.5022 | **no** |
| `recall@5` | `S0_bm25` vs `SAG_full` | 45 | 98.15% | 98.61% | -0.46% | `[-2.50%, +1.39%]` | 0.7591 | **no** |
| `ndcg@5` | `S1_dense` vs `S2_hybrid_rrf` | 45 | 95.30% | 97.48% | -2.17% | `[-5.77%, +0.87%]` | 0.2129 | **no** |
| `recall@5` | `S1_dense` vs `S2_hybrid_rrf` | 45 | 95.37% | 99.17% | -3.80% | `[-7.78%, -0.83%]` | 0.0660 | **no** |
| `ndcg@5` | `S1_dense` vs `S3_hybrid_rerank` | 45 | 95.30% | 99.39% | -4.09% | `[-8.26%, -1.16%]` | 0.0130 | **YES** |
| `recall@5` | `S1_dense` vs `S3_hybrid_rerank` | 45 | 95.37% | 98.89% | -3.52% | `[-7.41%, -0.56%]` | 0.1314 | **no** |
| `ndcg@5` | `S1_dense` vs `S4_vanilla_rag` | 45 | 95.30% | 97.53% | -2.23% | `[-5.91%, +0.30%]` | 0.1739 | **no** |
| `recall@5` | `S1_dense` vs `S4_vanilla_rag` | 45 | 95.37% | 97.50% | -2.13% | `[-5.65%, +0.56%]` | 0.2454 | **no** |
| `ndcg@5` | `S1_dense` vs `SAG_base` | 45 | 95.30% | 98.84% | -3.54% | `[-7.74%, -0.52%]` | 0.0535 | **no** |
| `recall@5` | `S1_dense` vs `SAG_base` | 45 | 95.37% | 98.15% | -2.78% | `[-7.04%, +0.56%]` | 0.2464 | **no** |
| `ndcg@5` | `S1_dense` vs `SAG_graph_tree` | 45 | 95.30% | 98.92% | -3.62% | `[-7.58%, -0.61%]` | 0.0380 | **YES** |
| `recall@5` | `S1_dense` vs `SAG_graph_tree` | 45 | 95.37% | 98.06% | -2.69% | `[-6.76%, +0.28%]` | 0.1874 | **no** |
| `ndcg@5` | `S1_dense` vs `SAG_full` | 45 | 95.30% | 98.30% | -3.00% | `[-7.08%, +0.19%]` | 0.1274 | **no** |
| `recall@5` | `S1_dense` vs `SAG_full` | 45 | 95.37% | 98.61% | -3.24% | `[-7.41%, +0.00%]` | 0.1334 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 45 | 97.48% | 99.39% | -1.92% | `[-4.52%, +0.14%]` | 0.1249 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 45 | 99.17% | 98.89% | +0.28% | `[+0.00%, +0.83%]` | 1.0000 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S4_vanilla_rag` | 45 | 97.48% | 97.53% | -0.05% | `[-2.36%, +2.02%]` | 0.9810 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S4_vanilla_rag` | 45 | 99.17% | 97.50% | +1.67% | `[+0.00%, +4.44%]` | 0.5172 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `SAG_base` | 45 | 97.48% | 98.84% | -1.37% | `[-4.17%, +0.91%]` | 0.3343 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `SAG_base` | 45 | 99.17% | 98.15% | +1.02% | `[+0.00%, +2.78%]` | 0.5022 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `SAG_graph_tree` | 45 | 97.48% | 98.92% | -1.44% | `[-4.16%, +0.93%]` | 0.3338 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `SAG_graph_tree` | 45 | 99.17% | 98.06% | +1.11% | `[+0.00%, +2.78%]` | 0.5008 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `SAG_full` | 45 | 97.48% | 98.30% | -0.83% | `[-3.56%, +1.54%]` | 0.5277 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `SAG_full` | 45 | 99.17% | 98.61% | +0.56% | `[+0.00%, +1.67%]` | 1.0000 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S4_vanilla_rag` | 45 | 99.39% | 97.53% | +1.87% | `[-0.46%, +4.60%]` | 0.1869 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `S4_vanilla_rag` | 45 | 98.89% | 97.50% | +1.39% | `[-0.56%, +4.17%]` | 0.5172 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `SAG_base` | 45 | 99.39% | 98.84% | +0.55% | `[-0.31%, +1.73%]` | 0.5032 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `SAG_base` | 45 | 98.89% | 98.15% | +0.74% | `[+0.00%, +2.22%]` | 1.0000 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `SAG_graph_tree` | 45 | 99.39% | 98.92% | +0.47% | `[-0.89%, +1.95%]` | 0.5362 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `SAG_graph_tree` | 45 | 98.89% | 98.06% | +0.83% | `[-0.56%, +2.78%]` | 0.5008 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `SAG_full` | 45 | 99.39% | 98.30% | +1.09% | `[-0.38%, +2.75%]` | 0.1919 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `SAG_full` | 45 | 98.89% | 98.61% | +0.28% | `[-0.83%, +1.67%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `SAG_base` | 45 | 97.53% | 98.84% | -1.31% | `[-3.81%, +0.83%]` | 0.3188 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `SAG_base` | 45 | 97.50% | 98.15% | -0.65% | `[-3.70%, +2.04%]` | 0.7456 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `SAG_graph_tree` | 45 | 97.53% | 98.92% | -1.39% | `[-3.86%, +0.82%]` | 0.2859 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `SAG_graph_tree` | 45 | 97.50% | 98.06% | -0.56% | `[-3.33%, +2.22%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `SAG_full` | 45 | 97.53% | 98.30% | -0.77% | `[-3.30%, +1.52%]` | 0.5772 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `SAG_full` | 45 | 97.50% | 98.61% | -1.11% | `[-3.89%, +1.11%]` | 0.7566 | **no** |
| `ndcg@5` | `SAG_base` vs `SAG_graph_tree` | 45 | 98.84% | 98.92% | -0.08% | `[-1.64%, +1.48%]` | 0.9360 | **no** |
| `recall@5` | `SAG_base` vs `SAG_graph_tree` | 45 | 98.15% | 98.06% | +0.09% | `[-2.04%, +2.22%]` | 1.0000 | **no** |
| `ndcg@5` | `SAG_base` vs `SAG_full` | 45 | 98.84% | 98.30% | +0.54% | `[-1.20%, +2.31%]` | 0.5572 | **no** |
| `recall@5` | `SAG_base` vs `SAG_full` | 45 | 98.15% | 98.61% | -0.46% | `[-2.41%, +1.39%]` | 0.7381 | **no** |
| `ndcg@5` | `SAG_graph_tree` vs `SAG_full` | 45 | 98.92% | 98.30% | +0.62% | `[-0.57%, +1.65%]` | 0.3018 | **no** |
| `recall@5` | `SAG_graph_tree` vs `SAG_full` | 45 | 98.06% | 98.61% | -0.56% | `[-1.67%, +0.00%]` | 1.0000 | **no** |

## 8. Appendix — External Historical References (NON-MATCHED Hardware/Protocol)

> **Warning:** The figures below come from published/historical runs on different hardware, embedders, networks, or retrieval-only modes. They are NOT directly comparable to the Same-Hardware tables above.

| Reference System | Source / Protocol | Reported Recall | Reported Precision | Notes |
| :--- | :--- | --: | --: | :--- |
| `Azure AI Search (Gemini embed)` | Historical Mode A retrieve-only | 90.90% | 67.80% | Different cloud/embedder/date; not comparable on latency |
| `Vertex AI RAG Engine` | Historical Mode A retrieve-only | 94.50% | 54.70% | Different cloud/embedder/date; not comparable on latency |
| `AWS Bedrock KB (Cohere embed)` | Historical Mode A retrieve-only | 87.90% | 70.10% | Different cloud/embedder/date; not comparable on latency |
| `OpenAI File Search` | Historical Mode A retrieve-only | 89.30% | 53.40% | Different cloud/embedder/date; not comparable on latency |
