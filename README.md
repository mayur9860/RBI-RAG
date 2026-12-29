# RBI-ClauseTrack

![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![Tests](https://img.shields.io/badge/tests-43%20passing-brightgreen)
![License](https://img.shields.io/badge/license-MIT-lightgrey)

RBI-ClauseTrack is a clause-level amendment-tracking RAG engine for Reserve Bank of India (RBI) circulars, Master Directions, and notifications. It retrieves current rules with forced [n] citations, retires repealed clauses without deleting them, and exposes a point-in-time audit mode for compliance review.

Everything runs locally on CPU with SQLite by default, with optional neural embeddings/reranking (`bge-small-en-v1.5` and `bge-reranker-base`) and Postgres+pgvector support.

---

## The Problem (Regulatory Supersession)

RBI frequently publishes amendments that partially repeal earlier Master Directions—for example: *"in supersession of paragraph 6 of Master Direction DBR.AML.BC.No.81/14.01.001/2015-16"*. Standard RAG pipelines break down here in two ways:

- **Stale answers:** Both the 2016 rule (high-risk KYC updation every 2 years) and the 2026 amendment (every 3 years) stay active in the vector store and compete for the top rank.
- **Collateral data loss:** When a chunk straddles paragraphs 6 and 7, deprecating the whole chunk hides paragraph 7 (risk categorisation), which is still in force.

RBI-ClauseTrack resolves both the portal number (`RBI/DBR/2015-16/18`) and the departmental reference (`DBR.AML.BC.No.81/14.01.001/2015-16`), splits any straddling chunk cleanly at the heading boundary, marks only paragraph 6 as deprecated, and keeps paragraph 7 active. Default search filters to active chunks only; audit mode (`include_deprecated=true`) returns superseded clauses with full version lineage.

---

## Architecture

```mermaid
flowchart TD
    A[RBI PDFs / HTML / Text] --> B[Parser & Dual-ID Extractor]
    B --> C[Structure-Aware Splitter]
    C --> D[Supersession & Chunk Split]
    D -->|active| E[(SQLite / pgvector)]
    D -.->|deprecated| E
    Q[Query] --> F[BM25 Lexical]
    Q --> G[Dense Vector]
    E --> F
    E --> G
    F --> H[RRF Fusion k=60]
    G --> H
    H --> I[Reranker]
    I --> J[Cited Answer & Verifier]
```

- **Ingestion (`src/clausetrack/ingest/`):** Parses PDF/HTML/text, detects dual RBI identifiers and supersession scope, splits tables atomically, and deduplicates by SHA-256 content hash.
- **Supersession Engine (`supersession.py`):** Splits straddling chunks in place, flips superseded clauses to deprecated (never hard-deleting), links `supersedes_id` / `superseded_by_id`, and refreshes the live index with zero server restart.
- **Hybrid Search (`src/clausetrack/search/`):** Runs BM25 and dense cosine search over active chunks (or all chunks in audit mode), merges ranks with Reciprocal Rank Fusion (k=60), and reranks with either a fast lexical scorer or `BAAI/bge-reranker-base`.
- **Grounding & Refusal (`src/clausetrack/rag/`):** Generates answers with mandatory [n] citations, verifies claim-to-passage overlap with extra weight on numerals and acronyms, and refuses low-confidence out-of-scope queries.
- **API & UI (`src/clausetrack/api/`):** FastAPI server with a single-page web UI for chatting, toggling retrieval modes/audit mode, inspecting cited passages, and uploading amendments live.

---

## Verified Benchmarks

All metrics below come directly from local runs persisted in `benchmarks/reports/metrics_summary.json` and `benchmarks/reports/supersession_proof.json`.

### Real RBI Corpus Stress Test (16 Authentic 2026 PDFs, 330 Chunks, 94,772 Tokens)

Ingested in 11.24 s (1.42 docs/sec, 8,432.1 tokens/sec) with 0 failed or empty PDFs. Evaluation uses 14 anchored answerable queries and 6 out-of-scope queries from `benchmarks/rbi_suite/real_rbi_queries.json` at k=5.

| Stack | Mode | P@5 | R@5 | nDCG@10 | MRR | Latency (ms/q) |
|---|---|---:|---:|---:|---:|---:|
| Zero-dep (`hashing:1024`) | bm25 | 0.143 | 0.554 | 0.437 | 0.411 | 105.82 |
| Zero-dep (`hashing:1024`) | dense | 0.100 | 0.393 | 0.314 | 0.321 | 0.29 |
| Zero-dep (`hashing:1024`) | hybrid (RRF k=60) | 0.129 | 0.536 | 0.472 | 0.479 | 1.01 |
| Zero-dep (`lexical` rerank) | hybrid_rerank | 0.100 | 0.393 | 0.341 | 0.345 | 3.67 |
| Neural (`bge-small-en-v1.5`) | dense | 0.143 | 0.607 | 0.444 | 0.421 | 29.6 |
| Neural (`bge-small-en-v1.5`) | hybrid (RRF k=60) | 0.129 | 0.536 | 0.438 | 0.429 | 31.2 |
| Neural (`bge-small` + `bge-reranker-base`) | hybrid_rerank | 0.171 | 0.750 | 0.652 | 0.643 | 9,839.7 |

Switching from BM25 to `bge-small-en-v1.5` + `bge-reranker-base` improves nDCG@10 by +49.2% (0.437 -> 0.652), MRR by +56.4% (0.411 -> 0.643), and Recall@5 by +35.4% (0.554 -> 0.750).

### Seed Baseline vs. Real RBI & Grounding

| Corpus & Stack | BM25 nDCG@10 | Best nDCG@10 | Mean Faithfulness | Uncited / Invalid | Refusal Accuracy |
|---|---:|---:|---:|---:|---:|
| Seed (8 .txt, 34 chunks) — hashing+lexical | 0.922 | 0.945 (hybrid) | 0.862 | 0 / 0 | — |
| Real RBI (16 PDFs, 330 chunks) — hashing+lexical | 0.437 | 0.472 (hybrid) | 0.890 | 0 / 0 | 2 / 6 (33.3%) |
| Real RBI (16 PDFs, 330 chunks) — bge-small + bge-reranker-base | 0.437 | 0.652 (hybrid_rerank) | 0.890 | 0 / 0 | 4 / 6 (66.7%) |

Disjoint sample fixtures sit near lexical ceiling (0.922 BM25 nDCG@10), whereas real RBI circulars share heavy boilerplate (for example, six parallel Internal Ombudsman directions). Neural cross-encoder reranking restores ranking quality and doubles out-of-scope refusal accuracy (33.3% -> 66.7%).

### Lexical Tier Latency & Throughput (CPU, 60 Runs)

| Stage / Concurrency | Mean | p50 | p95 | p99 | Throughput |
|---|---:|---:|---:|---:|---:|
| BM25 | 0.893 ms | 0.847 ms | 1.353 ms | 1.689 ms | — |
| Dense (`hashing:1024`) | 0.412 ms | 0.385 ms | 0.658 ms | 0.796 ms | — |
| RRF Fusion (k=60) | 0.064 ms | 0.060 ms | 0.099 ms | 0.134 ms | — |
| Lexical Reranker | 2.999 ms | 2.919 ms | 3.966 ms | 4.680 ms | — |
| Total Retrieval (`hybrid_rerank`) | 4.369 ms | 4.138 ms | 5.790 ms | 6.558 ms | — |
| Concurrency c=1 (60 requests) | — | 4.43 ms | 5.76 ms | 6.45 ms | 216.32 QPS |
| Concurrency c=4 (60 requests) | — | 18.73 ms | 36.43 ms | 50.68 ms | 190.29 QPS |
| Concurrency c=8 (60 requests) | — | 33.75 ms | 64.74 ms | 101.12 ms | 187.30 QPS |

### Known Tradeoffs & Observed Issues

- **Split-chunk header banner:** In `benchmarks/reports/supersession_proof.json`, splitting a chunk spanning sections 6 and 7 updates `section_ref` to section 7 properly, but the surviving body text retains the original section 6 prefix banner.
- **CPU cross-encoder latency:** `BAAI/bge-reranker-base` adds substantial quality (+49.2% nDCG@10, 2× refusal accuracy) at ~9.84 s/query on CPU versus 4.14 ms p50 for the lexical tier. Production deployments should use GPU batching, INT8 ONNX quantization, or a smaller `CANDIDATE_K`.
- **Bilingual PDF titles:** `pypdf` extracts the top Hindi letterhead first on real RBI PDFs, so auto-detected titles can contain Devanagari mojibake rather than the English circular subject.

<details>
<summary>Chunking Strategy Ablation (Real 16 RBI PDFs, hybrid RRF, hashing, k=5)</summary>

| Chunker | Chunks | Resolved Anchors | P@5 | R@5 | nDCG@10 | MRR |
|---|---:|---:|---:|---:|---:|---:|
| fixed | 219 | 14 / 14 | 0.200 | 0.738 | 0.643 | 0.663 |
| recursive | 319 | 13 / 14 | 0.123 | 0.526 | 0.436 | 0.458 |
| structure_aware | 330 | 14 / 14 | 0.129 | 0.536 | 0.472 | 0.479 |

Larger fixed chunks score higher on coarse recall because more text fits per chunk, but they cannot split individual clauses or preserve tables atomically on amendment. `structure_aware` remains the default to keep section provenance intact.

</details>

<details>
<summary>Live Zero-Restart Supersession Proof Summary</summary>

Verified against a live `uvicorn` process (`server_restarted: false`) uploading `kyc_2016.txt` followed by `kyc_amendment_2026.txt`:

- Base v1 chunk count went from 7 to 8 chunks (7 active, 1 deprecated) via surgical straddling-chunk splitting.
- `default_excludes_deprecated`: true (top hit is the 2026 3-year clause).
- `audit_includes_deprecated`: true (top hit is the superseded 2016 2-year clause marked deprecated).
- Full API payloads are stored in `benchmarks/reports/supersession_proof.json`.

</details>

---

## Quickstart

### Windows (PowerShell)

```powershell
git clone https://github.com/mayur9860/RBI-RAG.git
cd RBI-RAG

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env

# Optional: CPU-only neural embeddings and cross-encoder reranker
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install "sentence-transformers>=3.0"

# Index sample fixtures (or scrape real RBI circulars into fixtures/raw)
python -m clausetrack.ingest.reindex --reset --seed
python -m clausetrack.ingest.rbi_scraper --category master-directions --limit 16 --out fixtures/raw

# Run tests, supersession demo, and API server
python -m pytest
python scripts/demo_supersession.py
uvicorn clausetrack.api.server:app --reload
```

### Linux / macOS

```bash
git clone https://github.com/mayur9860/RBI-RAG.git
cd RBI-RAG

python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env

python -m clausetrack.ingest.reindex --reset --seed
python -m pytest
uvicorn clausetrack.api.server:app --reload
```

Open `http://127.0.0.1:8000` for the web UI or `http://127.0.0.1:8000/docs` for OpenAPI docs.

---

## Project Structure

```text
.
├── pyproject.toml
├── Dockerfile / docker-compose.yml / Makefile
├── .github/workflows/ci.yml
├── src/clausetrack/
│   ├── storage/        # settings.py, database.py, schema.py, logging.py
│   ├── ingest/         # rbi_scraper.py, parser.py, supersession.py, embedder.py, reindex.py, splitters/
│   ├── search/         # lexical.py, vector.py, rrf.py, reranker.py, index_store.py, engine.py
│   ├── rag/            # synthesizer.py, verifier.py, providers.py, prompts.py
│   └── api/            # server.py, dto.py, web/ (index.html, app.js, styles.css)
├── benchmarks/         # metrics.py, run_suite.py, profiler.py, beir/, rbi_suite/, reports/
├── fixtures/
│   └── rbi_samples/    # 8 offline RBI-format fixtures (kyc_2016.txt, kyc_amendment_2026.txt, ...)
├── scripts/
│   └── demo_supersession.py
└── tests/              # 43 pytest unit & integration tests
```

## Key API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/health` | Liveness, active providers, and index statistics |
| POST | `/api/chat` | Ask a question and get a cited, faithfulness-scored answer |
| POST | `/api/search` | Raw hybrid retrieval with optional `include_deprecated` audit mode |
| POST | `/api/documents/upload` | Upload PDF/TXT/MD/HTML and trigger live supersession + reindex |
| POST | `/api/documents/text` | Ingest pasted circular text live |
| GET | `/api/documents` | List indexed documents, versions, and supersession links |
| GET | `/api/chunks/{id}` | Retrieve a single cited passage |
| POST | `/api/reindex` | Rebuild in-memory retrieval indexes from the database |

---

## License

MIT.
