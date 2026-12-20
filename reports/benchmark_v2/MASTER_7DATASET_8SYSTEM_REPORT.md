# Master Same-Hardware Benchmark Report — 7 Datasets × 8 Systems (SAG vs RAG / GraphRAG / HippoRAG / RAPTOR)

## 1. Experimental Protocol & Forensic Integrity Certificate
- **Generated (UTC)**: `2026-12-20T08:07:33.018818+00:00`
- **Coverage**: **`7` datasets**, **`885` documents**, **`326` evaluation questions**, **`8` systems** (`56` full dataset×system evaluations)
- **Pinned Single-Node Hardware (Identical Across All 56 Runs)**: GPU=`NVIDIA L40S` | Qdrant=`127.0.0.1:6333` | Postgres=`127.0.0.1:5432` (clean DB + Qdrant reset per system)
- **Pinned Shared Model Stack**: Embedder=`Qwen/Qwen3-Embedding-0.6B` | Reranker=`BAAI/bge-reranker-v2-m3` | Generator=`Qwen/Qwen2.5-7B-Instruct` (`temp=0.0`) | Judge=`disabled (Phase B ready via saved raw_measurements)`
- **Integrity Gates**: `anti_leakage_passed=True (7/7)` | `flexible_k_used=False (7/7)` | `post_hoc_harness_filtering=False (7/7)` | `cache_replay_used=False (7/7)` | **Total Query Errors = `0`** | **Integrity Failures = `0`**

## 2. Overall Macro-Average Scorecard (All 7 Datasets, Same NVIDIA L40S Hardware)

| System | Architecture | Macro nDCG@5 | Macro R@5 | Macro MRR@5 | Macro P@5 (Fixed) | Macro Cit F1 | Avg Ret p50 (ms) | Avg E2E p50 / p95 (ms) | Total Ingest (s) | **Total Ingest LLM Tok** | Max VRAM (GB) |
| :--- | :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | BM25 Lexical | 72.70% | 78.98% | 73.48% | 21.69% | 47.99% | 1.7 | 1992.6 / 5395.8 | 0.2 | **0** | 28.02 |
| `S4_vanilla_rag` | Vanilla RAG (Fixed-Window Dense) | 70.78% | 77.44% | 70.57% | 21.51% | 45.61% | 23.7 | 2091.1 / 5455.1 | 28.8 | **0** | 29.57 |
| `S2_hybrid_rrf` | Hybrid RAG (BM25 + Dense RRF) | 74.26% | 79.94% | 74.39% | 22.26% | 46.97% | 25.2 | 2159.6 / 5859.1 | 30.3 | **0** | 30.60 |
| `S3_hybrid_rerank` | Advanced RAG (Hybrid + bge-reranker-v2-m3) | 81.21% | 86.01% | 81.66% | 23.69% | 51.80% | 100.2 | 2228.9 / 6016.8 | 30.2 | **0** | 30.60 |
| `S5_graphrag` | Microsoft GraphRAG Local Search | 64.18% | 73.65% | 62.86% | 20.34% | 42.45% | 50.5 | 2199.9 / 5722.2 | 1394.4 | **2,183,850** | 30.61 |
| `S6_hipporag_ppr` | HippoRAG 2 (OpenIE KG + PPR) | 69.55% | 76.06% | 69.61% | 21.03% | 41.75% | 629.3 | 2535.5 / 5976.2 | 882.3 | **1,640,170** | 30.61 |
| `S7_raptor_tree` | RAPTOR Collapsed-Tree | 70.39% | 76.37% | 70.88% | 21.15% | 53.00% | 29.0 | 2224.2 / 6732.0 | 270.2 | **701,647** | 30.61 |
| `SAG_prod` | Production SAG (E0/E1 + DenseGraph + Leiden) | **80.45%** | **85.50%** | 81.53% | 23.57% | 54.57% | 457.7 | 2093.8 / 3258.6 | 1397.1 | **0** | 33.05 |

## 3. Hard Enterprise Subset Macro-Average (`org1_northstar`, `org2_nova`, `org3_cloudops`, `org4_mediflow`)
> Excludes high-ceiling datasets (`retrievalci_v0`, `vn_mteb`) and small `wixqa_enterprise` to isolate performance on challenging multi-document enterprise corpora (BM25 baseline 58–64% nDCG@5).

| System | Hard-4 nDCG@5 | Hard-4 Recall@5 | Hard-4 MRR@5 | Hard-4 Cit F1 | Delta vs Vanilla RAG (nDCG@5) | Delta vs GraphRAG (nDCG@5) |
| :--- | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 60.47% | 67.93% | 61.46% | 41.39% | +9.81pp | +16.67pp |
| `S4_vanilla_rag` | 50.67% | 61.40% | 49.78% | 38.21% | +0.00pp | +6.86pp |
| `S2_hybrid_rrf` | 58.60% | 66.35% | 59.36% | 41.53% | +7.94pp | +14.80pp |
| `S3_hybrid_rerank` | 68.01% | 75.79% | 68.79% | 43.26% | +17.35pp | +24.21pp |
| `S5_graphrag` | 43.80% | 55.55% | 42.19% | 37.15% | -6.86pp | +0.00pp |
| `S6_hipporag_ppr` | 49.30% | 59.51% | 48.88% | 33.40% | -1.36pp | +5.50pp |
| `S7_raptor_tree` | 50.86% | 60.05% | 51.10% | 41.17% | +0.19pp | +7.06pp |
| `SAG_prod` | **67.86%** | **75.36%** | 69.34% | 39.80% | +17.20pp | +24.06pp |

## 4. Full 7-Dataset × 8-System Matrix — `nDCG@5` (Strict Fixed-K)

| System | `retrievalci_v0` | `vn_mteb` | `wixqa_enterprise` | `org1_northstar` | `org2_nova` | `org3_cloudops` | `org4_mediflow` | **Macro (7)** | **Hard-4** |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 97.30% | 95.48% | 74.20% | 62.22% | 57.97% | 63.63% | 58.07% | **72.70%** | **60.47%** |
| `S4_vanilla_rag` | 97.53% | 97.93% | 97.35% | 52.63% | 49.23% | 55.45% | 45.35% | **70.78%** | **50.67%** |
| `S2_hybrid_rrf` | 97.48% | 96.33% | 91.62% | 64.74% | 53.44% | 60.99% | 55.24% | **74.26%** | **58.60%** |
| `S3_hybrid_rerank` | 99.39% | 99.26% | 97.75% | 73.31% | 66.74% | 71.25% | 60.76% | **81.21%** | **68.01%** |
| `S5_graphrag` | 88.43% | 94.55% | 91.06% | 35.51% | 48.44% | 47.39% | 43.87% | **64.18%** | **43.80%** |
| `S6_hipporag_ppr` | 95.48% | 96.61% | 97.54% | 56.74% | 41.65% | 54.08% | 44.75% | **69.55%** | **49.30%** |
| `S7_raptor_tree` | 95.30% | 96.45% | 97.54% | 55.55% | 45.90% | 53.72% | 48.25% | **70.39%** | **50.86%** |
| `SAG_prod` | **98.92%** | **97.84%** | **94.95%** | **72.21%** | **63.84%** | **72.87%** | **62.53%** | **80.45%** | **67.86%** |

## 5. Full 7-Dataset × 8-System Matrix — `Recall@5` (Strict Fixed-K)

| System | `retrievalci_v0` | `vn_mteb` | `wixqa_enterprise` | `org1_northstar` | `org2_nova` | `org3_cloudops` | `org4_mediflow` | **Macro (7)** | **Hard-4** |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 98.15% | 98.00% | 85.00% | 68.21% | 67.67% | 71.00% | 64.83% | **78.98%** | **67.93%** |
| `S4_vanilla_rag` | 97.50% | 99.00% | 100.00% | 61.11% | 60.67% | 69.00% | 54.83% | **77.44%** | **61.40%** |
| `S2_hybrid_rrf` | 99.17% | 100.00% | 95.00% | 71.91% | 60.67% | 70.50% | 62.33% | **79.94%** | **66.35%** |
| `S3_hybrid_rerank` | 98.89% | 100.00% | 100.00% | 77.16% | 76.67% | 79.00% | 70.33% | **86.01%** | **75.79%** |
| `S5_graphrag` | 94.35% | 99.00% | 100.00% | 43.21% | 60.67% | 61.00% | 57.33% | **73.65%** | **55.55%** |
| `S6_hipporag_ppr` | 95.37% | 99.00% | 100.00% | 62.04% | 53.67% | 68.50% | 53.83% | **76.06%** | **59.51%** |
| `S7_raptor_tree` | 95.37% | 99.00% | 100.00% | 60.19% | 56.67% | 66.50% | 56.83% | **76.37%** | **60.05%** |
| `SAG_prod` | **98.06%** | **99.00%** | **100.00%** | **75.93%** | **72.67%** | **84.00%** | **68.83%** | **85.50%** | **75.36%** |

## 6. Full 7-Dataset × 8-System Matrix — `Citation F1` (Inline Grounding)

| System | `retrievalci_v0` | `vn_mteb` | `wixqa_enterprise` | `org1_northstar` | `org2_nova` | `org3_cloudops` | `org4_mediflow` | **Macro (7)** | **Hard-4** |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| `S0_bm25` | 73.33% | 61.33% | 35.67% | 53.70% | 37.60% | 37.33% | 36.93% | **47.99%** | **41.39%** |
| `S4_vanilla_rag` | 69.38% | 58.67% | 38.33% | 32.72% | 38.00% | 50.48% | 31.67% | **45.61%** | **38.21%** |
| `S2_hybrid_rrf` | 62.35% | 62.00% | 38.33% | 47.53% | 41.67% | 45.93% | 31.00% | **46.97%** | **41.53%** |
| `S3_hybrid_rerank` | 80.57% | 69.00% | 40.00% | 50.56% | 40.00% | 42.33% | 40.14% | **51.80%** | **43.26%** |
| `S5_graphrag` | 51.90% | 70.00% | 26.67% | 26.36% | 42.60% | 48.13% | 31.50% | **42.45%** | **37.15%** |
| `S6_hipporag_ppr` | 67.66% | 64.33% | 26.67% | 42.72% | 24.80% | 36.57% | 29.50% | **41.75%** | **33.40%** |
| `S7_raptor_tree` | 61.83% | 73.00% | 71.50% | 40.78% | 41.13% | 44.37% | 38.39% | **53.00%** | **41.17%** |
| `SAG_prod` | **80.45%** | **76.67%** | **65.67%** | **48.15%** | **39.60%** | **39.22%** | **32.22%** | **54.57%** | **39.80%** |

## 7. Statistical Win / Tie / Loss Summary (`SAG_prod` vs Reference Systems, Paired Bootstrap `p < 0.05`)

| Opponent | `nDCG@5` W / T / L (7 datasets) | `nDCG@5` Mean Delta (`SAG - Opp`) | `Recall@5` W / T / L (7 datasets) | `Recall@5` Mean Delta (`SAG - Opp`) | Opponent Total Ingest LLM Tokens |
| :--- | :-: | --: | :-: | --: | --: |
| `S0_bm25` | **3W** / 4T / 0L | +7.76pp | **1W** / 6T / 0L | +6.52pp | 0 |
| `S4_vanilla_rag` | **4W** / 3T / 0L | +9.67pp | **3W** / 4T / 0L | +8.05pp | 0 |
| `S2_hybrid_rrf` | **2W** / 5T / 0L | +6.19pp | **1W** / 6T / 0L | +5.56pp | 0 |
| `S3_hybrid_rerank` | **0W** / 7T / 0L | -0.76pp | **0W** / 7T / 0L | -0.51pp | 0 |
| `S5_graphrag` | **5W** / 2T / 0L | +16.27pp | **2W** / 5T / 0L | +11.85pp | 2,183,850 |
| `S6_hipporag_ppr` | **5W** / 2T / 0L | +10.90pp | **4W** / 3T / 0L | +9.44pp | 1,640,170 |
| `S7_raptor_tree` | **5W** / 2T / 0L | +10.06pp | **3W** / 4T / 0L | +9.13pp | 701,647 |

## 8. Per-Dataset Ingestion & Graph/Tree Forensic Telemetry

| Dataset | Docs / Qs | `SAG_prod` Units / Tree Status / Ingest LLM Tok | `S5_graphrag` Fallbacks / Entities / Comms / LLM Tok | `S6_hipporag_ppr` Fallbacks / Entities / Edges / LLM Tok | `S7_raptor_tree` Nodes / Levels / LLM Tok |
| :--- | --: | :--- | :--- | :--- | :--- |
| `retrievalci_v0` | 81 / 50 | 3622u / `tree_pub=True` (`active`) / **0** | 1/315 / 1969e / 80c / 418,416 | 5/315 / 4966e / 20763ed / 322,364 | 690n / `{'0': 595, '1': 79, '2': 14, '3': 2}` / 130,463 |
| `vn_mteb` | 130 / 50 | 407u / `tree_pub=True` (`active`) / **0** | 0/142 / 702e / 80c / 153,385 | 4/142 / 1215e / 3650ed / 91,397 | 216n / `{'0': 172, '1': 32, '2': 9, '3': 3}` / 49,250 |
| `wixqa_enterprise` | 30 / 20 | 139u / `tree_pub=True` (`active`) / **0** | 0/59 / 345e / 57c / 79,998 | 1/59 / 652e / 2531ed / 47,103 | 147n / `{'0': 125, '1': 19, '2': 3}` / 24,798 |
| `org1_northstar` | 205 / 56 | 8343u / `tree_pub=False` (`rejected_or_empty_after_job(succeeded)`) / **0** | 6/745 / 2515e / 80c / 1,119,748 | 17/745 / 3693e / 32417ed / 906,881 | 1562n / `{'0': 1333, '1': 192, '2': 32, '3': 5}` / 387,262 |
| `org2_nova` | 148 / 50 | 254u / `tree_pub=True` (`active`) / **0** | 0/148 / 401e / 29c / 138,964 | 0/148 / 523e / 3529ed / 91,531 | 180n / `{'0': 155, '1': 22, '2': 3}` / 38,180 |
| `org3_cloudops` | 145 / 50 | 248u / `tree_pub=True` (`active`) / **0** | 0/146 / 414e / 20c / 138,027 | 0/146 / 511e / 3457ed / 90,628 | 174n / `{'0': 153, '1': 19, '2': 2}` / 35,128 |
| `org4_mediflow` | 146 / 50 | 249u / `tree_pub=True` (`active`) / **0** | 0/146 / 403e / 23c / 135,312 | 0/146 / 527e / 3518ed / 90,266 | 176n / `{'0': 154, '1': 20, '2': 2}` / 36,566 |
