"""Enterprise Hybrid RAG Retriever: Qdrant Dense + BM25 Sparse + RRF + Cross-Encoder Reranking.

Features:
- Technical-identifier-preserving BM25 tokenizer (preserves HTTP_503, pg_pool, OOMKilled).
- Qdrant HNSW dense vector retrieval with payload metadata filtering.
- Reciprocal Rank Fusion (RRF, k=60).
- Local ONNX Cross-Encoder reranking.
- Context-window token budgeting and structured source citations.
- Explicit ablation modes ("dense", "bm25", "hybrid", "hybrid_rerank") for evaluation.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from prometheus_client import Histogram
from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PointStruct,
    VectorParams,
)
from rank_bm25 import BM25Okapi

from backend.core.logging import get_logger
from backend.retrieval.embeddings import EmbeddingProvider
from backend.retrieval.reranker import RerankerProvider

logger = get_logger("opspilot.retrieval")

RetrievalMode = Literal["dense", "bm25", "hybrid", "hybrid_rerank"]

RETRIEVAL_DURATION = Histogram(
    "opspilot_retrieval_duration_seconds",
    "Hybrid RAG retrieval latency in seconds",
    ["mode"],
)

_TECH_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_.:/-]*")


def tokenize_technical(text: str) -> list[str]:
    """Tokenize text while preserving compound identifiers and emitting sub-parts."""
    lowered = text.lower()
    raw_tokens = _TECH_TOKEN_RE.findall(lowered)
    expanded: list[str] = []
    for tok in raw_tokens:
        expanded.append(tok)
        if "-" in tok or "_" in tok or "/" in tok or ":" in tok:
            parts = [p for p in re.split(r"[-_/:.]+", tok) if len(p) >= 2]
            if len(parts) > 1:
                expanded.extend(parts)
    return expanded


@dataclass
class IndexedChunk:
    """Canonical chunk stored in both Qdrant and the BM25 sparse corpus."""

    chunk_id: str
    point_id: str
    document_id: str
    title: str
    version: int
    chunk_index: int
    section: str
    content: str
    service_scope: str
    doc_type: str
    is_active: bool = True
    token_estimate: int = 128
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class RetrievedPassage:
    """Source-grounded passage returned by HybridRetriever."""

    chunk_id: str
    document_id: str
    title: str
    version: int
    chunk_index: int
    section: str
    service_scope: str
    doc_type: str
    content: str
    token_estimate: int
    score: float
    score_breakdown: dict[str, float] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def citation_label(self) -> str:
        doc_short = self.document_id[:8]
        return f"[doc:{doc_short} v{self.version} #{self.chunk_index} | {self.title} > {self.section}]"


@dataclass
class RetrievalResponse:
    """Structured search response with grounded passages, token accounting, and latency."""

    query: str
    mode: RetrievalMode
    passages: list[RetrievedPassage]
    total_tokens_used: int
    max_context_tokens: int
    latency_ms: float
    stage_timings_ms: dict[str, float]


def reciprocal_rank_fusion(
    ranked_lists: list[list[str]],
    *,
    k: int = 60,
    weights: list[float] | None = None,
) -> list[tuple[str, float]]:
    """Fuse multiple ranked ID lists via Reciprocal Rank Fusion: sum(w / (k + rank))."""
    w = weights or [1.0] * len(ranked_lists)
    scores: dict[str, float] = {}
    for list_idx, id_list in enumerate(ranked_lists):
        weight = w[list_idx]
        for rank, item_id in enumerate(id_list, start=1):
            scores[item_id] = scores.get(item_id, 0.0) + (weight / (k + rank))
    return sorted(scores.items(), key=lambda pair: pair[1], reverse=True)


class HybridRetriever:
    """Qdrant dense + BM25 sparse + RRF fusion + cross-encoder reranking retriever."""

    def __init__(
        self,
        *,
        embedder: EmbeddingProvider,
        reranker: RerankerProvider | None = None,
        qdrant_url: str | None = None,
        collection_name: str = "opspilot_runbooks",
        qdrant_client: QdrantClient | None = None,
        rrf_k: int = 60,
    ) -> None:
        self.embedder = embedder
        self.reranker = reranker
        self.collection_name = collection_name
        self.rrf_k = rrf_k

        if qdrant_client is not None:
            self.qdrant = qdrant_client
        elif qdrant_url:
            try:
                client = QdrantClient(url=qdrant_url, timeout=5.0)
                client.get_collections()
                self.qdrant = client
                logger.info("qdrant_connected", url=qdrant_url)
            except Exception as exc:
                logger.warning("qdrant_unreachable_using_in_memory", url=qdrant_url, reason=str(exc))
                self.qdrant = QdrantClient(":memory:")
        else:
            self.qdrant = QdrantClient(":memory:")

        self._ensure_collection()
        self._chunks: dict[str, IndexedChunk] = {}
        self._bm25_ids: list[str] = []
        self._bm25_index: BM25Okapi | None = None

    def _ensure_collection(self) -> None:
        existing = {c.name for c in self.qdrant.get_collections().collections}
        if self.collection_name not in existing:
            self.qdrant.create_collection(
                collection_name=self.collection_name,
                vectors_config=VectorParams(
                    size=self.embedder.dimension,
                    distance=Distance.COSINE,
                ),
            )

    def _rebuild_bm25(self) -> None:
        active_chunks = list(self._chunks.values())
        self._bm25_ids = [c.chunk_id for c in active_chunks]
        if not active_chunks:
            self._bm25_index = None
            return
        corpus_tokens = [
            tokenize_technical(f"{c.title} {c.section} {c.service_scope} {c.content}") for c in active_chunks
        ]
        self._bm25_index = BM25Okapi(corpus_tokens)

    def index_chunks(self, chunks: list[IndexedChunk]) -> int:
        """Embed and upsert chunks into Qdrant and refresh the BM25 sparse index."""
        if not chunks:
            return 0
        vectors = self.embedder.embed_documents([c.content for c in chunks])
        points: list[PointStruct] = []
        for chunk, vec in zip(chunks, vectors, strict=True):
            self._chunks[chunk.chunk_id] = chunk
            points.append(
                PointStruct(
                    id=chunk.point_id,
                    vector=vec,
                    payload={
                        "chunk_id": chunk.chunk_id,
                        "document_id": chunk.document_id,
                        "title": chunk.title,
                        "version": chunk.version,
                        "chunk_index": chunk.chunk_index,
                        "section": chunk.section,
                        "service_scope": chunk.service_scope,
                        "doc_type": chunk.doc_type,
                        "is_active": chunk.is_active,
                    },
                )
            )
        self.qdrant.upsert(collection_name=self.collection_name, points=points)
        self._rebuild_bm25()
        return len(points)

    def mark_document_inactive(self, document_id: str) -> None:
        """Mark older versions of a document inactive in both Qdrant and BM25 metadata."""
        point_ids: list[str] = []
        for chunk in self._chunks.values():
            if chunk.document_id == document_id:
                chunk.is_active = False
                point_ids.append(chunk.point_id)
        if point_ids:
            self.qdrant.set_payload(
                collection_name=self.collection_name,
                payload={"is_active": False},
                points=point_ids,
            )

    def _matches_filters(
        self,
        chunk: IndexedChunk,
        *,
        service_scope: str | None,
        doc_type: str | None,
        active_only: bool,
    ) -> bool:
        if active_only and not chunk.is_active:
            return False
        if service_scope and chunk.service_scope != service_scope:
            return False
        if doc_type and chunk.doc_type != doc_type:
            return False
        return True

    def _build_qdrant_filter(
        self,
        *,
        service_scope: str | None,
        doc_type: str | None,
        active_only: bool,
    ) -> Filter | None:
        conditions: list[FieldCondition] = []
        if active_only:
            conditions.append(FieldCondition(key="is_active", match=MatchValue(value=True)))
        if service_scope:
            conditions.append(FieldCondition(key="service_scope", match=MatchValue(value=service_scope)))
        if doc_type:
            conditions.append(FieldCondition(key="doc_type", match=MatchValue(value=doc_type)))
        return Filter(must=conditions) if conditions else None

    def _dense_search(
        self,
        query: str,
        *,
        limit: int,
        service_scope: str | None,
        doc_type: str | None,
        active_only: bool,
    ) -> list[tuple[str, float]]:
        query_vec = self.embedder.embed_query(query)
        q_filter = self._build_qdrant_filter(
            service_scope=service_scope,
            doc_type=doc_type,
            active_only=active_only,
        )
        result = self.qdrant.query_points(
            collection_name=self.collection_name,
            query=query_vec,
            query_filter=q_filter,
            limit=limit,
            with_payload=True,
        )
        ranked: list[tuple[str, float]] = []
        for hit in result.points:
            payload = hit.payload or {}
            cid = str(payload.get("chunk_id") or "")
            if cid in self._chunks:
                ranked.append((cid, float(hit.score)))
        return ranked

    def _bm25_search(
        self,
        query: str,
        *,
        limit: int,
        service_scope: str | None,
        doc_type: str | None,
        active_only: bool,
    ) -> list[tuple[str, float]]:
        if self._bm25_index is None or not self._bm25_ids:
            return []
        tokens = tokenize_technical(query)
        if not tokens:
            return []
        raw_scores = self._bm25_index.get_scores(tokens)
        scored: list[tuple[str, float]] = []
        for cid, score in zip(self._bm25_ids, raw_scores, strict=True):
            if score <= 0.0:
                continue
            chunk = self._chunks.get(cid)
            if chunk is None:
                continue
            if not self._matches_filters(
                chunk,
                service_scope=service_scope,
                doc_type=doc_type,
                active_only=active_only,
            ):
                continue
            scored.append((cid, float(score)))
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:limit]

    def search(
        self,
        query: str,
        *,
        mode: RetrievalMode = "hybrid_rerank",
        top_k: int = 5,
        candidate_pool: int = 15,
        service_scope: str | None = None,
        doc_type: str | None = None,
        active_only: bool = True,
        max_context_tokens: int = 3000,
    ) -> RetrievalResponse:
        """Execute dense, BM25, hybrid RRF, or hybrid+rerank search with context budgeting."""
        t0 = time.perf_counter()
        stage_timings: dict[str, float] = {}
        top_k = max(1, min(top_k, 20))
        pool = max(top_k, candidate_pool)

        dense_map: dict[str, float] = {}
        bm25_map: dict[str, float] = {}
        rrf_map: dict[str, float] = {}
        rerank_map: dict[str, float] = {}

        if mode in ("dense", "hybrid", "hybrid_rerank"):
            td = time.perf_counter()
            dense_hits = self._dense_search(
                query,
                limit=pool,
                service_scope=service_scope,
                doc_type=doc_type,
                active_only=active_only,
            )
            stage_timings["dense_ms"] = round((time.perf_counter() - td) * 1000, 2)
            dense_map = dict(dense_hits)
        else:
            dense_hits = []

        if mode in ("bm25", "hybrid", "hybrid_rerank"):
            tb = time.perf_counter()
            bm25_hits = self._bm25_search(
                query,
                limit=pool,
                service_scope=service_scope,
                doc_type=doc_type,
                active_only=active_only,
            )
            stage_timings["bm25_ms"] = round((time.perf_counter() - tb) * 1000, 2)
            bm25_map = dict(bm25_hits)
        else:
            bm25_hits = []

        if mode == "dense":
            ordered: list[tuple[str, float]] = dense_hits
        elif mode == "bm25":
            ordered = bm25_hits
        else:
            tr = time.perf_counter()
            fused = reciprocal_rank_fusion(
                [[cid for cid, _ in dense_hits], [cid for cid, _ in bm25_hits]],
                k=self.rrf_k,
            )
            stage_timings["rrf_ms"] = round((time.perf_counter() - tr) * 1000, 2)
            rrf_map = dict(fused)
            ordered = fused[:pool]

            if mode == "hybrid_rerank" and self.reranker is not None and ordered:
                tx = time.perf_counter()
                candidate_ids = [cid for cid, _ in ordered]
                candidate_texts = [self._chunks[cid].content for cid in candidate_ids]
                ce_scores = self.reranker.score(query, candidate_texts)
                rerank_map = dict(zip(candidate_ids, ce_scores, strict=True))
                ordered = sorted(rerank_map.items(), key=lambda pair: pair[1], reverse=True)
                stage_timings["rerank_ms"] = round((time.perf_counter() - tx) * 1000, 2)

        # Context-window token budgeting & content deduplication
        selected: list[RetrievedPassage] = []
        seen_content_prefixes: set[str] = set()
        tokens_used = 0

        for cid, final_score in ordered:
            if len(selected) >= top_k:
                break
            chunk = self._chunks.get(cid)
            if chunk is None:
                continue
            dedup_key = chunk.content[:200].strip()
            if dedup_key in seen_content_prefixes:
                continue
            if selected and (tokens_used + chunk.token_estimate) > max_context_tokens:
                continue

            seen_content_prefixes.add(dedup_key)
            tokens_used += chunk.token_estimate

            breakdown: dict[str, float] = {}
            if cid in dense_map:
                breakdown["dense"] = round(dense_map[cid], 5)
            if cid in bm25_map:
                breakdown["bm25"] = round(bm25_map[cid], 5)
            if cid in rrf_map:
                breakdown["rrf"] = round(rrf_map[cid], 5)
            if cid in rerank_map:
                breakdown["rerank"] = round(rerank_map[cid], 5)

            selected.append(
                RetrievedPassage(
                    chunk_id=chunk.chunk_id,
                    document_id=chunk.document_id,
                    title=chunk.title,
                    version=chunk.version,
                    chunk_index=chunk.chunk_index,
                    section=chunk.section,
                    service_scope=chunk.service_scope,
                    doc_type=chunk.doc_type,
                    content=chunk.content,
                    token_estimate=chunk.token_estimate,
                    score=round(float(final_score), 5),
                    score_breakdown=breakdown,
                    metadata=chunk.metadata,
                )
            )

        elapsed_s = time.perf_counter() - t0
        RETRIEVAL_DURATION.labels(mode=mode).observe(elapsed_s)

        return RetrievalResponse(
            query=query,
            mode=mode,
            passages=selected,
            total_tokens_used=tokens_used,
            max_context_tokens=max_context_tokens,
            latency_ms=round(elapsed_s * 1000, 2),
            stage_timings_ms=stage_timings,
        )
