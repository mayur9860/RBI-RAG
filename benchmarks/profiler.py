"""Non-invasive systems latency & throughput profiler.

Wraps the existing retrieval components (BM25Index, DenseIndex,
reciprocal_rank_fusion, reranker, and RetrievalService.search) WITHOUT
modifying any core retrieval code.

Measures:
  - Per-stage latency: bm25_ms, dense_ms, rrf_ms, rerank_ms, total_retrieval_ms
  - Optional llm_ms (extractive or active LLM provider)
  - Percentile summary: mean, p50, p95, p99 across N executions
  - Local retrieval throughput (QPS) at concurrency c = 1, 4, 8

Usage:
    python -m benchmarks.profiler --queries benchmarks/rbi_suite/real_rbi_queries.json --runs 60 --k 5
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from clausetrack.storage.settings import settings
from clausetrack.storage.database import init_db, session_scope
from clausetrack.storage.schema import STATUS_ACTIVE
from clausetrack.rag.synthesizer import generate_answer
from clausetrack.search.lexical import BM25Index
from clausetrack.search.index_store import load_snapshot
from clausetrack.search.vector import DenseIndex
from clausetrack.search.rrf import reciprocal_rank_fusion
from clausetrack.search.reranker import get_reranker
from clausetrack.search.engine import get_retrieval_service


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    xs = sorted(values)
    idx = (len(xs) - 1) * (p / 100.0)
    lo = int(idx)
    hi = min(lo + 1, len(xs) - 1)
    frac = idx - lo
    return xs[lo] * (1.0 - frac) + xs[hi] * frac


def _stats(values: list[float]) -> dict[str, float]:
    if not values:
        return {"mean": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0}
    return {
        "mean": round(statistics.fmean(values), 3),
        "p50": round(_percentile(values, 50), 3),
        "p95": round(_percentile(values, 95), 3),
        "p99": round(_percentile(values, 99), 3),
    }


def profile_stages(
    queries: list[str],
    runs: int,
    top_k: int,
    candidate_k: int,
    with_llm: bool = False,
) -> dict:
    with session_scope() as session:
        snapshot = load_snapshot(session)
    bm25 = BM25Index(snapshot)
    dense = DenseIndex(snapshot)
    reranker = get_reranker()
    allowed = {i for i, c in enumerate(snapshot.chunks) if c.status == STATUS_ACTIVE}

    # Warm-up pass (exclude cold-start model/JIT effects from steady-state percentiles)
    if queries:
        q0 = queries[0]
        b0 = bm25.search(q0, candidate_k, allowed)
        d0 = dense.search(q0, candidate_k, allowed)
        f0 = reciprocal_rank_fusion({"bm25": b0, "dense": d0}, k=settings.rrf_k, top_k=candidate_k)
        passages0 = [snapshot.chunks[i].text for i, _, _ in f0]
        reranker.rerank(q0, passages0, top_k)

    stage_times: dict[str, list[float]] = {
        "bm25_ms": [],
        "dense_ms": [],
        "rrf_ms": [],
        "rerank_ms": [],
        "total_retrieval_ms": [],
    }
    if with_llm:
        stage_times["llm_ms"] = []

    svc = get_retrieval_service()
    svc.mark_dirty()
    svc.ensure_index()

    for r in range(runs):
        q = queries[r % len(queries)]

        t0 = time.perf_counter()
        bm25_hits = bm25.search(q, candidate_k, allowed)
        t1 = time.perf_counter()
        dense_hits = dense.search(q, candidate_k, allowed)
        t2 = time.perf_counter()
        fused = reciprocal_rank_fusion(
            {"bm25": bm25_hits, "dense": dense_hits},
            k=settings.rrf_k,
            top_k=candidate_k,
        )
        t3 = time.perf_counter()
        passages = [snapshot.chunks[i].text for i, _, _ in fused]
        reranker.rerank(q, passages, top_k)
        t4 = time.perf_counter()

        stage_times["bm25_ms"].append((t1 - t0) * 1000.0)
        stage_times["dense_ms"].append((t2 - t1) * 1000.0)
        stage_times["rrf_ms"].append((t3 - t2) * 1000.0)
        stage_times["rerank_ms"].append((t4 - t3) * 1000.0)
        stage_times["total_retrieval_ms"].append((t4 - t0) * 1000.0)

        if with_llm and r < min(runs, 10):
            chunks, _ = svc.search(q, mode="hybrid_rerank", top_k=top_k)
            tl0 = time.perf_counter()
            generate_answer(q, chunks)
            tl1 = time.perf_counter()
            stage_times["llm_ms"].append((tl1 - tl0) * 1000.0)

    return {
        "corpus_chunks": len(snapshot),
        "active_chunks": len(allowed),
        "runs": runs,
        "top_k": top_k,
        "candidate_k": candidate_k,
        "embedding_provider": settings.embedding_provider,
        "embedding_model": settings.embedding_model if settings.embedding_provider == "sentence-transformers" else f"hashing:{settings.embedding_dim}",
        "reranker_provider": reranker.name,
        "stages": {k: _stats(v) for k, v in stage_times.items()},
    }


def profile_qps(
    queries: list[str],
    concurrencies: list[int],
    requests_per_level: int,
    mode: str,
    top_k: int,
) -> dict[str, dict]:
    svc = get_retrieval_service()
    svc.ensure_index()

    def _run_one(q: str) -> float:
        t0 = time.perf_counter()
        svc.search(q, mode=mode, top_k=top_k)
        return (time.perf_counter() - t0) * 1000.0

    # Warm-up
    _run_one(queries[0])

    results: dict[str, dict] = {}
    for c in concurrencies:
        work = [queries[i % len(queries)] for i in range(requests_per_level)]
        t_start = time.perf_counter()
        latencies: list[float] = []
        with ThreadPoolExecutor(max_workers=c) as ex:
            futs = [ex.submit(_run_one, q) for q in work]
            for f in as_completed(futs):
                latencies.append(f.result())
        wall_s = time.perf_counter() - t_start
        qps = len(work) / max(wall_s, 1e-9)
        results[f"c={c}"] = {
            "concurrency": c,
            "requests": len(work),
            "wall_seconds": round(wall_s, 3),
            "qps": round(qps, 2),
            "latency_ms": _stats(latencies),
        }
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Non-invasive systems profiler for RBI-ClauseTrack.")
    parser.add_argument("--queries", default="benchmarks/rbi_suite/real_rbi_queries.json")
    parser.add_argument("--runs", type=int, default=60)
    parser.add_argument("--requests-per-level", type=int, default=60)
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--candidate-k", type=int, default=40)
    parser.add_argument("--mode", default="hybrid_rerank")
    parser.add_argument("--with-llm", action="store_true")
    parser.add_argument("--out", default="benchmarks/reports/systems_profile.json")
    args = parser.parse_args()

    init_db()
    data = json.loads(Path(args.queries).read_text(encoding="utf-8"))
    queries = [q["text"] for q in data["queries"]]

    stage_report = profile_stages(queries, args.runs, args.k, args.candidate_k, with_llm=args.with_llm)
    qps_report = profile_qps(queries, [1, 4, 8], args.requests_per_level, args.mode, args.k)

    report = {
        "stage_latency": stage_report,
        "throughput_qps": qps_report,
        "qps_mode": args.mode,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"\nWrote {out}")


if __name__ == "__main__":
    main()
