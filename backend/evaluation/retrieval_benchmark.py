"""Independent retrieval evaluation harness comparing:
1. Dense retrieval (Qdrant + BAAI/bge-small-en-v1.5)
2. BM25 sparse retrieval (rank_bm25)
3. Hybrid retrieval (Dense + BM25 via RRF)
4. Hybrid retrieval + Cross-Encoder Reranking (ms-marco-MiniLM-L-6-v2)

Computes exact Recall@5, Recall@10, Precision@3, Precision@5, MRR@10,
nDCG@5, nDCG@10, and latency p50/p95 in milliseconds.
"""

from __future__ import annotations

import json
import math
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from backend.ingestion.chunker import chunk_document
from backend.ingestion.parsers import SourceType, parse_document
from backend.retrieval.embeddings import EmbeddingProvider, FastEmbedProvider
from backend.retrieval.hybrid import HybridRetriever, IndexedChunk, RetrievalMode
from backend.retrieval.reranker import FastEmbedCrossEncoderReranker, RerankerProvider


@dataclass
class ModeBenchmarkMetrics:
    mode: RetrievalMode
    query_count: int
    recall_at_5: float
    recall_at_10: float
    precision_at_3: float
    precision_at_5: float
    mrr_at_10: float
    ndcg_at_5: float
    ndcg_at_10: float
    latency_p50_ms: float
    latency_p95_ms: float


def _dedup_doc_names(retrieved_doc_names: list[str]) -> list[str]:
    """Deduplicate retrieved chunk doc names while preserving first-seen rank order."""
    seen: set[str] = set()
    ordered: list[str] = []
    for name in retrieved_doc_names:
        if name not in seen:
            seen.add(name)
            ordered.append(name)
    return ordered


def compute_recall_at_k(ranked_docs: list[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    hits = len(set(ranked_docs[:k]) & relevant)
    return hits / len(relevant)


def compute_precision_at_k(ranked_docs: list[str], relevant: set[str], k: int) -> float:
    top = ranked_docs[:k]
    if not top:
        return 0.0
    hits = sum(1 for d in top if d in relevant)
    return hits / k


def compute_mrr_at_k(ranked_docs: list[str], relevant: set[str], k: int) -> float:
    for rank, doc in enumerate(ranked_docs[:k], start=1):
        if doc in relevant:
            return 1.0 / rank
    return 0.0


def compute_ndcg_at_k(ranked_docs: list[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    dcg = 0.0
    for rank, doc in enumerate(ranked_docs[:k], start=1):
        rel = 1.0 if doc in relevant else 0.0
        dcg += rel / math.log2(rank + 1)
    ideal_hits = min(len(relevant), k)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    return dcg / idcg if idcg > 0 else 0.0


def load_runbook_corpus(runbooks_dir: Path) -> list[IndexedChunk]:
    """Parse and chunk all documents in datasets/runbooks into IndexedChunks."""
    chunks: list[IndexedChunk] = []
    for path in sorted(runbooks_dir.iterdir()):
        if not path.is_file():
            continue
        ext = path.suffix.lower()
        source_type: SourceType = (
            "markdown"
            if ext == ".md"
            else "csv"
            if ext == ".csv"
            else "json"
            if ext in (".json", ".jsonl")
            else "log"
            if ext == ".log"
            else "text"
        )
        parsed = parse_document(
            source_type=source_type,
            content=path.read_text(encoding="utf-8"),
            title=path.name,
        )
        specs, doc_meta = chunk_document(parsed, chunk_size_chars=750, chunk_overlap_chars=120)
        doc_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, path.name))
        for spec in specs:
            cid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{path.name}:{spec.chunk_index}"))
            chunks.append(
                IndexedChunk(
                    chunk_id=cid,
                    point_id=cid,
                    document_id=doc_id,
                    title=path.name,
                    version=1,
                    chunk_index=spec.chunk_index,
                    section=spec.section,
                    content=spec.content,
                    service_scope=str(doc_meta.get("service_scope") or "platform"),
                    doc_type=str(doc_meta.get("doc_type") or "runbook"),
                    is_active=True,
                    token_estimate=spec.token_estimate,
                    metadata=spec.metadata,
                )
            )
    return chunks


def run_retrieval_benchmark(
    *,
    runbooks_dir: Path,
    qrels_path: Path,
    embedder: EmbeddingProvider | None = None,
    reranker: RerankerProvider | None = None,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Execute the 4-way retrieval ablation benchmark and return measured metrics."""
    active_embedder = embedder or FastEmbedProvider("BAAI/bge-small-en-v1.5")
    active_reranker = reranker or FastEmbedCrossEncoderReranker("Xenova/ms-marco-MiniLM-L-6-v2")

    retriever = HybridRetriever(
        embedder=active_embedder,
        reranker=active_reranker,
        qdrant_url=None,
        collection_name="eval_benchmark_runbooks",
    )
    corpus_chunks = load_runbook_corpus(runbooks_dir)
    retriever.index_chunks(corpus_chunks)

    qrels: list[dict[str, Any]] = json.loads(qrels_path.read_text(encoding="utf-8"))
    modes: list[RetrievalMode] = ["dense", "bm25", "hybrid", "hybrid_rerank"]
    results: list[ModeBenchmarkMetrics] = []

    for mode in modes:
        r5, r10, p3, p5, mrr10, n5, n10, latencies = [], [], [], [], [], [], [], []
        for item in qrels:
            relevant = set(item["relevant_docs"])
            resp = retriever.search(
                item["query"],
                mode=mode,
                top_k=10,
                candidate_pool=25,
                max_context_tokens=12000,
            )
            ranked_docs = _dedup_doc_names([p.title for p in resp.passages])
            r5.append(compute_recall_at_k(ranked_docs, relevant, 5))
            r10.append(compute_recall_at_k(ranked_docs, relevant, 10))
            p3.append(compute_precision_at_k(ranked_docs, relevant, 3))
            p5.append(compute_precision_at_k(ranked_docs, relevant, 5))
            mrr10.append(compute_mrr_at_k(ranked_docs, relevant, 10))
            n5.append(compute_ndcg_at_k(ranked_docs, relevant, 5))
            n10.append(compute_ndcg_at_k(ranked_docs, relevant, 10))
            latencies.append(resp.latency_ms)

        results.append(
            ModeBenchmarkMetrics(
                mode=mode,
                query_count=len(qrels),
                recall_at_5=round(float(np.mean(r5)), 4),
                recall_at_10=round(float(np.mean(r10)), 4),
                precision_at_3=round(float(np.mean(p3)), 4),
                precision_at_5=round(float(np.mean(p5)), 4),
                mrr_at_10=round(float(np.mean(mrr10)), 4),
                ndcg_at_5=round(float(np.mean(n5)), 4),
                ndcg_at_10=round(float(np.mean(n10)), 4),
                latency_p50_ms=round(float(np.percentile(latencies, 50)), 2),
                latency_p95_ms=round(float(np.percentile(latencies, 95)), 2),
            )
        )

    report = {
        "embedding_model": active_embedder.model_name,
        "reranker_model": active_reranker.model_name,
        "corpus_chunks": len(corpus_chunks),
        "query_count": len(qrels),
        "modes": [asdict(m) for m in results],
    }

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    return report


def _print_table(report: dict[str, Any]) -> None:
    print(
        f"\nRetrieval Ablation Benchmark | Embedder: {report['embedding_model']} | "
        f"Reranker: {report['reranker_model']} | Chunks: {report['corpus_chunks']} | "
        f"Queries: {report['query_count']}\n"
    )
    header = (
        f"{'Mode':<15} {'R@5':>7} {'R@10':>7} {'P@3':>7} {'P@5':>7} "
        f"{'MRR@10':>8} {'nDCG@5':>8} {'nDCG@10':>8} {'p50 ms':>8} {'p95 ms':>8}"
    )
    print(header)
    print("-" * len(header))
    for row in report["modes"]:
        print(
            f"{row['mode']:<15} {row['recall_at_5']:>7.4f} {row['recall_at_10']:>7.4f} "
            f"{row['precision_at_3']:>7.4f} {row['precision_at_5']:>7.4f} "
            f"{row['mrr_at_10']:>8.4f} {row['ndcg_at_5']:>8.4f} {row['ndcg_at_10']:>8.4f} "
            f"{row['latency_p50_ms']:>8.2f} {row['latency_p95_ms']:>8.2f}"
        )


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    measured = run_retrieval_benchmark(
        runbooks_dir=root / "datasets" / "runbooks",
        qrels_path=root / "datasets" / "evaluation" / "retrieval_qrels.json",
        output_path=root / "datasets" / "evaluation" / "retrieval_benchmark_results.json",
    )
    _print_table(measured)
