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
| `S4_vanilla_rag` | **97.53%** (`95.0–99.6%`) | **97.50%** (`94.4–100.0%`) | 98.89% | 96.30% | 34.67% | 97.81% | 98.89% | 8.58 |
| `S2_hybrid_rrf` | **97.48%** (`94.9–99.5%`) | **99.17%** (`97.5–100.0%`) | 97.78% | 95.90% | 35.56% | 97.46% | 100.00% | 9.62 |
| `S3_hybrid_rerank` | **99.39%** (`98.5–100.0%`) | **98.89%** (`96.7–100.0%`) | 100.00% | 98.85% | 35.11% | 99.64% | 100.00% | 8.04 |
| `S5_graphrag` | **88.43%** (`81.2–93.9%`) | **94.35%** (`88.2–98.3%`) | 88.59% | 84.50% | 32.89% | 90.01% | 99.17% | 15.00 |
| `S6_hipporag_ppr` | **95.48%** (`91.2–98.6%`) | **95.37%** (`91.1–98.9%`) | 97.78% | 93.70% | 33.33% | 96.66% | 98.61% | 15.00 |
| `S7_raptor_tree` | **95.30%** (`91.0–98.4%`) | **95.37%** (`91.1–98.9%`) | 97.78% | 93.33% | 33.33% | 96.64% | 98.89% | 13.78 |
| `SAG_prod` | **98.92%** (`97.6–100.0%`) | **98.06%** (`95.6–100.0%`) | 100.00% | 98.22% | 34.67% | 98.36% | 98.06% | 4.09 |

## 3. End-to-End RAG Quality, Grounding & Independent Judge (Same Hardware)

| System | Cit. P | Cit. R | Cit. F1 | Mandatory Cov. (Ans-Only) | Abstention F1 | False Refusal | Must-Not-Cite Viol. | Faithfulness (1–5) | Relevance (1–5) | Correctness (1–5) |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 84.44% | 68.33% | 73.33% | 40.00% | 83.33% | 4.44% | 0 | — | — | — |
| `S4_vanilla_rag` | 80.00% | 64.91% | 69.38% | 37.41% | 90.91% | 2.22% | 0 | — | — | — |
| `S2_hybrid_rrf` | 72.22% | 58.43% | 62.35% | 34.44% | 76.92% | 6.67% | 0 | — | — | — |
| `S3_hybrid_rerank` | 93.33% | 75.65% | 80.57% | 38.15% | 100.00% | 0.00% | 0 | — | — | — |
| `S5_graphrag` | 58.89% | 49.26% | 51.90% | 28.15% | 58.82% | 15.56% | 0 | — | — | — |
| `S6_hipporag_ppr` | 82.22% | 61.76% | 67.66% | 33.70% | 71.43% | 8.89% | 0 | — | — | — |
| `S7_raptor_tree` | 72.22% | 57.31% | 61.83% | 27.41% | 66.67% | 11.11% | 0 | — | — | — |
| `SAG_prod` | 88.15% | 76.94% | 80.45% | 21.11% | 83.33% | 4.44% | 0 | — | — | — |

## 4. Hardware Performance & Efficiency (Single-Node Loopback)

| System | Ingest (s) | Ingest docs/s | Ingest LLM Tok | Retrieval p50 / p95 (ms) | TTFT p50 / p95 (ms) | E2E p50 / p95 (ms) | Avg Tokens/Q | Peak VRAM (GB) | Errors |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 0.07 | 1169.63 | 0 | 4.3 / 5.6 | 92.8 / 207.6 | 2901.4 / 10998.5 | 2446.5 | 28.01 | 0 |
| `S4_vanilla_rag` | 5.30 | 15.29 | 0 | 24.8 / 27.7 | 93.2 / 172.0 | 3031.0 / 10657.3 | 2007.0 | 29.27 | 0 |
| `S2_hybrid_rrf` | 6.03 | 13.43 | 0 | 29.7 / 35.5 | 80.4 / 221.2 | 3337.3 / 10952.4 | 2454.9 | 29.90 | 0 |
| `S3_hybrid_rerank` | 6.12 | 13.24 | 0 | 103.8 / 118.2 | 159.9 / 305.9 | 3123.8 / 11046.5 | 2543.4 | 29.90 | 0 |
| `S5_graphrag` | 238.60 | 0.34 | 418,416 | 70.4 / 75.4 | 157.4 / 291.6 | 2963.8 / 10460.5 | 2700.1 | 29.91 | 0 |
| `S6_hipporag_ppr` | 163.40 | 0.50 | 322,364 | 978.8 / 1307.9 | 1102.7 / 1469.1 | 3450.9 / 11503.5 | 2433.5 | 29.91 | 0 |
| `S7_raptor_tree` | 55.85 | 1.45 | 130,463 | 31.9 / 33.1 | 111.3 / 273.5 | 2638.1 / 10906.1 | 2894.2 | 29.91 | 0 |
| `SAG_prod` | 222.32 | 0.36 | 0 | 1019.9 / 1348.9 | 2735.0 / 5046.6 | 2670.5 / 4943.7 | 3153.3 | 29.00 | 0 |

## 5. Per-Tier Breakdown (nDCG@5 / Recall@5)

| System | contradiction (nDCG@5 / R@5) | multi_hop (nDCG@5 / R@5) | single_hop (nDCG@5 / R@5) |
| :--- | --: | --: | --: |
| `S0_bm25` | 100.00% / 100.00% | 96.81% / 94.44% | 97.05% / 100.00% |
| `S4_vanilla_rag` | 97.54% / 100.00% | 95.87% / 92.50% | 98.52% / 100.00% |
| `S2_hybrid_rrf` | 98.39% / 100.00% | 97.88% / 97.50% | 97.05% / 100.00% |
| `S3_hybrid_rerank` | 100.00% / 100.00% | 98.18% / 96.67% | 100.00% / 100.00% |
| `S5_graphrag` | 70.16% / 80.00% | 90.90% / 89.72% | 90.59% / 100.00% |
| `S6_hipporag_ppr` | 87.74% / 90.00% | 93.00% / 89.44% | 98.52% / 100.00% |
| `S7_raptor_tree` | 87.74% / 90.00% | 92.46% / 89.44% | 98.52% / 100.00% |
| `SAG_prod` | 100.00% / 100.00% | 96.76% / 94.17% | 100.00% / 100.00% |

## 6. Paired Bootstrap Statistical Significance (95% CI, Two-Sided p-value)

| Metric | System A vs System B | n | Mean A | Mean B | Delta (A - B) | 95% CI | p-value | Significant? |
| :--- | :--- | --: | --: | --: | --: | :--- | --: | :-: |
| `ndcg@5` | `S0_bm25` vs `S4_vanilla_rag` | 45 | 97.30% | 97.53% | -0.23% | `[-4.03%, +3.35%]` | 0.8971 | **no** |
| `recall@5` | `S0_bm25` vs `S4_vanilla_rag` | 45 | 98.15% | 97.50% | +0.65% | `[-1.94%, +3.70%]` | 0.7641 | **no** |
| `ndcg@5` | `S0_bm25` vs `S2_hybrid_rrf` | 45 | 97.30% | 97.48% | -0.18% | `[-3.73%, +3.06%]` | 0.9375 | **no** |
| `recall@5` | `S0_bm25` vs `S2_hybrid_rrf` | 45 | 98.15% | 99.17% | -1.02% | `[-2.78%, +0.00%]` | 0.4993 | **no** |
| `ndcg@5` | `S0_bm25` vs `S3_hybrid_rerank` | 45 | 97.30% | 99.39% | -2.10% | `[-4.74%, -0.15%]` | 0.1154 | **no** |
| `recall@5` | `S0_bm25` vs `S3_hybrid_rerank` | 45 | 98.15% | 98.89% | -0.74% | `[-2.22%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S0_bm25` vs `S5_graphrag` | 45 | 97.30% | 88.43% | +8.87% | `[+3.35%, +16.12%]` | 0.0040 | **YES** |
| `recall@5` | `S0_bm25` vs `S5_graphrag` | 45 | 98.15% | 94.35% | +3.80% | `[-0.46%, +10.19%]` | 0.1894 | **no** |
| `ndcg@5` | `S0_bm25` vs `S6_hipporag_ppr` | 45 | 97.30% | 95.48% | +1.81% | `[-2.40%, +6.47%]` | 0.4163 | **no** |
| `recall@5` | `S0_bm25` vs `S6_hipporag_ppr` | 45 | 98.15% | 95.37% | +2.78% | `[+0.00%, +6.67%]` | 0.2634 | **no** |
| `ndcg@5` | `S0_bm25` vs `S7_raptor_tree` | 45 | 97.30% | 95.30% | +1.99% | `[-2.20%, +6.65%]` | 0.3748 | **no** |
| `recall@5` | `S0_bm25` vs `S7_raptor_tree` | 45 | 98.15% | 95.37% | +2.78% | `[+0.00%, +6.67%]` | 0.2634 | **no** |
| `ndcg@5` | `S0_bm25` vs `SAG_prod` | 45 | 97.30% | 98.92% | -1.62% | `[-4.77%, +0.99%]` | 0.2729 | **no** |
| `recall@5` | `S0_bm25` vs `SAG_prod` | 45 | 98.15% | 98.06% | +0.09% | `[-2.04%, +2.22%]` | 1.0000 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S2_hybrid_rrf` | 45 | 97.53% | 97.48% | +0.05% | `[-2.02%, +2.36%]` | 0.9810 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S2_hybrid_rrf` | 45 | 97.50% | 99.17% | -1.67% | `[-4.44%, +0.00%]` | 0.5172 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S3_hybrid_rerank` | 45 | 97.53% | 99.39% | -1.87% | `[-4.60%, +0.46%]` | 0.1869 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S3_hybrid_rerank` | 45 | 97.50% | 98.89% | -1.39% | `[-4.17%, +0.56%]` | 0.5172 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S5_graphrag` | 45 | 97.53% | 88.43% | +9.10% | `[+2.83%, +16.43%]` | 0.0125 | **YES** |
| `recall@5` | `S4_vanilla_rag` vs `S5_graphrag` | 45 | 97.50% | 94.35% | +3.15% | `[-1.30%, +9.26%]` | 0.3188 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S6_hipporag_ppr` | 45 | 97.53% | 95.48% | +2.05% | `[-0.48%, +5.70%]` | 0.2294 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S6_hipporag_ppr` | 45 | 97.50% | 95.37% | +2.13% | `[-0.56%, +5.65%]` | 0.2454 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `S7_raptor_tree` | 45 | 97.53% | 95.30% | +2.23% | `[-0.30%, +5.91%]` | 0.1739 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `S7_raptor_tree` | 45 | 97.50% | 95.37% | +2.13% | `[-0.56%, +5.65%]` | 0.2454 | **no** |
| `ndcg@5` | `S4_vanilla_rag` vs `SAG_prod` | 45 | 97.53% | 98.92% | -1.39% | `[-3.86%, +0.82%]` | 0.2859 | **no** |
| `recall@5` | `S4_vanilla_rag` vs `SAG_prod` | 45 | 97.50% | 98.06% | -0.56% | `[-3.33%, +2.22%]` | 1.0000 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 45 | 97.48% | 99.39% | -1.92% | `[-4.52%, +0.14%]` | 0.1249 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S3_hybrid_rerank` | 45 | 99.17% | 98.89% | +0.28% | `[+0.00%, +0.83%]` | 1.0000 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S5_graphrag` | 45 | 97.48% | 88.43% | +9.05% | `[+2.59%, +17.09%]` | 0.0160 | **YES** |
| `recall@5` | `S2_hybrid_rrf` vs `S5_graphrag` | 45 | 99.17% | 94.35% | +4.81% | `[+1.11%, +10.93%]` | 0.0570 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S6_hipporag_ppr` | 45 | 97.48% | 95.48% | +1.99% | `[-1.02%, +5.54%]` | 0.2604 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S6_hipporag_ppr` | 45 | 99.17% | 95.37% | +3.80% | `[+0.83%, +7.78%]` | 0.0660 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `S7_raptor_tree` | 45 | 97.48% | 95.30% | +2.17% | `[-0.87%, +5.77%]` | 0.2129 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `S7_raptor_tree` | 45 | 99.17% | 95.37% | +3.80% | `[+0.83%, +7.78%]` | 0.0660 | **no** |
| `ndcg@5` | `S2_hybrid_rrf` vs `SAG_prod` | 45 | 97.48% | 98.92% | -1.44% | `[-4.16%, +0.93%]` | 0.3338 | **no** |
| `recall@5` | `S2_hybrid_rrf` vs `SAG_prod` | 45 | 99.17% | 98.06% | +1.11% | `[+0.00%, +2.78%]` | 0.5008 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S5_graphrag` | 45 | 99.39% | 88.43% | +10.97% | `[+5.34%, +18.40%]` | 0.0005 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S5_graphrag` | 45 | 98.89% | 94.35% | +4.54% | `[+0.74%, +10.56%]` | 0.0570 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S6_hipporag_ppr` | 45 | 99.39% | 95.48% | +3.91% | `[+0.95%, +8.10%]` | 0.0205 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S6_hipporag_ppr` | 45 | 98.89% | 95.37% | +3.52% | `[+0.56%, +7.41%]` | 0.1314 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `S7_raptor_tree` | 45 | 99.39% | 95.30% | +4.09% | `[+1.16%, +8.26%]` | 0.0130 | **YES** |
| `recall@5` | `S3_hybrid_rerank` vs `S7_raptor_tree` | 45 | 98.89% | 95.37% | +3.52% | `[+0.56%, +7.41%]` | 0.1314 | **no** |
| `ndcg@5` | `S3_hybrid_rerank` vs `SAG_prod` | 45 | 99.39% | 98.92% | +0.47% | `[-0.89%, +1.95%]` | 0.5362 | **no** |
| `recall@5` | `S3_hybrid_rerank` vs `SAG_prod` | 45 | 98.89% | 98.06% | +0.83% | `[-0.56%, +2.78%]` | 0.5008 | **no** |
| `ndcg@5` | `S5_graphrag` vs `S6_hipporag_ppr` | 45 | 88.43% | 95.48% | -7.05% | `[-15.24%, -0.05%]` | 0.0720 | **no** |
| `recall@5` | `S5_graphrag` vs `S6_hipporag_ppr` | 45 | 94.35% | 95.37% | -1.02% | `[-7.50%, +4.63%]` | 0.8041 | **no** |
| `ndcg@5` | `S5_graphrag` vs `S7_raptor_tree` | 45 | 88.43% | 95.30% | -6.88% | `[-15.02%, +0.15%]` | 0.0780 | **no** |
| `recall@5` | `S5_graphrag` vs `S7_raptor_tree` | 45 | 94.35% | 95.37% | -1.02% | `[-7.50%, +4.63%]` | 0.8041 | **no** |
| `ndcg@5` | `S5_graphrag` vs `SAG_prod` | 45 | 88.43% | 98.92% | -10.49% | `[-17.90%, -4.85%]` | 0.0005 | **YES** |
| `recall@5` | `S5_graphrag` vs `SAG_prod` | 45 | 94.35% | 98.06% | -3.70% | `[-9.81%, +0.19%]` | 0.1884 | **no** |
| `ndcg@5` | `S6_hipporag_ppr` vs `S7_raptor_tree` | 45 | 95.48% | 95.30% | +0.18% | `[+0.00%, +0.54%]` | 1.0000 | **no** |
| `recall@5` | `S6_hipporag_ppr` vs `S7_raptor_tree` | 45 | 95.37% | 95.37% | +0.00% | `[+0.00%, +0.00%]` | 1.0000 | **no** |
| `ndcg@5` | `S6_hipporag_ppr` vs `SAG_prod` | 45 | 95.48% | 98.92% | -3.44% | `[-7.45%, -0.44%]` | 0.0475 | **YES** |
| `recall@5` | `S6_hipporag_ppr` vs `SAG_prod` | 45 | 95.37% | 98.06% | -2.69% | `[-6.76%, +0.28%]` | 0.1874 | **no** |
| `ndcg@5` | `S7_raptor_tree` vs `SAG_prod` | 45 | 95.30% | 98.92% | -3.62% | `[-7.58%, -0.61%]` | 0.0380 | **YES** |
| `recall@5` | `S7_raptor_tree` vs `SAG_prod` | 45 | 95.37% | 98.06% | -2.69% | `[-6.76%, +0.28%]` | 0.1874 | **no** |

## 8. Appendix — External Historical References (NON-MATCHED Hardware/Protocol)

> **Warning:** The figures below come from published/historical runs on different hardware, embedders, networks, or retrieval-only modes. They are NOT directly comparable to the Same-Hardware tables above.

| Reference System | Source / Protocol | Reported Recall | Reported Precision | Notes |
| :--- | :--- | --: | --: | :--- |
| `Azure AI Search (Gemini embed)` | Historical Mode A retrieve-only | 90.90% | 67.80% | Different cloud/embedder/date; not comparable on latency |
| `Vertex AI RAG Engine` | Historical Mode A retrieve-only | 94.50% | 54.70% | Different cloud/embedder/date; not comparable on latency |
| `AWS Bedrock KB (Cohere embed)` | Historical Mode A retrieve-only | 87.90% | 70.10% | Different cloud/embedder/date; not comparable on latency |
| `OpenAI File Search` | Historical Mode A retrieve-only | 89.30% | 53.40% | Different cloud/embedder/date; not comparable on latency |
