# Benchmark Report — Real RBI Corpus (16 Authentic PDFs)

> Generated strictly from local runs persisted in `evaluation/results/metrics_summary.json`.

## 1. Corpus & Ingestion Throughput

| Metric | Value |
|---|---|
| Source | `rbi.org.in` / `rbidocs.rbi.org.in` (1 MC, 10 MD, 5 Notifications) |
| Files fetched / ingested | 16 / 16 (0 empty, 0 failed) |
| Documents / Chunks in DB | 16 / 330 |
| Total tokens | 94,772 |
| Wall time | 11.239 s |
| Throughput | **1.424 docs/sec** / **8,432.13 tokens/sec** |

## 2. Track B — Retrieval Accuracy (`real_rbi_queries.json`, k=5, 14 Answerable Queries)

### 2a. Zero-Dependency Baseline (`hashing:1024` + `lexical` reranker)

| Mode | P@5 | R@5 | nDCG@10 | MRR | Latency (ms/q) |
|---|---:|---:|---:|---:|---:|
| `bm25` | 0.143 | 0.554 | 0.436 | 0.411 | 105.82 |
| `dense` | 0.100 | 0.393 | 0.315 | 0.321 | 0.29 |
| `hybrid` (RRF `k=60`) | 0.129 | 0.536 | **0.472** | **0.479** | 1.01 |
| `hybrid_rerank` (lexical) | 0.100 | 0.393 | 0.341 | 0.345 | 3.67 |

### 2b. Neural Stack (`BAAI/bge-small-en-v1.5` + `BAAI/bge-reranker-base`, CPU, `candidate_k=20`)

| Mode | P@5 | R@5 | nDCG@10 | MRR | Latency (ms/q) |
|---|---:|---:|---:|---:|---:|
| `bm25` | 0.143 | 0.554 | 0.436 | 0.411 | 1.1 |
| `dense` (`bge-small`) | 0.143 | 0.607 | 0.444 | 0.421 | 29.6 |
| `hybrid` (RRF `k=60`) | 0.129 | 0.536 | 0.438 | 0.429 | 31.2 |
| `hybrid_rerank` (`bge-reranker-base`) | **0.171** | **0.750** | **0.652** | **0.643** | 9839.7 |

## 3. Chunking Strategy Ablation (Real 16 RBI PDFs, `hybrid` RRF, `hashing`, k=5)

| Chunker | Chunks | Resolved Queries | P@5 | R@5 | nDCG@10 | MRR |
|---|---:|---:|---:|---:|---:|---:|
| `fixed` | 219 | 14/14 | 0.200 | 0.738 | 0.643 | 0.663 |
| `recursive` | 319 | 13/14 | 0.123 | 0.526 | 0.436 | 0.458 |
| `structure_aware` | 330 | 14/14 | 0.129 | 0.536 | 0.472 | 0.479 |

## 4. Faithfulness & Unanswerable Refusal Accuracy (`extractive` generation)

| Stack | Mean Faithfulness | Uncited Claims | Invalid Citations | Refusal Accuracy (6 Out-of-Scope) |
|---|---:|---:|---:|---:|
| `hashing` + `lexical` | 0.890 | 0 | 0 | 2/6 (33.3%) |
| `bge-small` + `bge-reranker-base` | 0.890 | 0 | 0 | **4/6 (66.7%)** |

## 5. Systems Profiling (`hashing:1024` + `lexical`, 60 runs, CPU)

### Per-Stage Latency (ms)

| Stage | Mean | p50 | p95 | p99 |
|---|---:|---:|---:|---:|
| `bm25_ms` | 0.893 | 0.847 | 1.353 | 1.689 |
| `dense_ms` | 0.412 | 0.385 | 0.658 | 0.796 |
| `rrf_ms` | 0.064 | 0.060 | 0.099 | 0.134 |
| `rerank_ms` | 2.999 | 2.919 | 3.966 | 4.680 |
| `total_retrieval_ms` | 4.369 | 4.138 | 5.790 | 6.558 |

### Local Retrieval Throughput (QPS, `hybrid_rerank`, 60 requests/level)

| Concurrency | Wall (s) | QPS | p50 (ms) | p95 (ms) | p99 (ms) |
|---|---:|---:|---:|---:|---:|
| `c=1` | 0.277 | **216.32** | 4.42 | 5.76 | 6.45 |
| `c=4` | 0.315 | 190.29 | 18.73 | 36.42 | 50.68 |
| `c=8` | 0.320 | 187.30 | 33.75 | 64.74 | 101.11 |

## 6. Track A (`BEIR/FiQA-2018`)

- **Status:** Deferred (upstream host `public.ukp.informatik.tu-darmstadt.de` throttled download to ~10 KB/s; cancelled at 2.0 MB / 200 s to avoid stalling).

## 7. Observed Real-Data Failure Cases

1. **Split-chunk header prefix artifact:** `_split_chunk_by_scope` updates `section_ref` to `7. Risk Categorisation`, but the surviving active chunk text retains the pre-split `[Section: 6. Periodic Updation of KYC]` banner.
2. **Bilingual PDF title mojibake:** `pypdf` extracts the top Hindi letterhead first on real RBI PDFs, yielding garbled `Document.title` strings and occasional numeric table lines mistaken as headings.
3. **Lexical fallback reranker vs. neural cross-encoder:** On real RBI PDFs, lexical reranking dropped `nDCG@10` from `0.472` to `0.341` and refusal accuracy to `33.3%`, whereas `BAAI/bge-reranker-base` lifted `nDCG@10` to `0.652` and refusal to `66.7%` at ~`9.8 s/query` on CPU.
