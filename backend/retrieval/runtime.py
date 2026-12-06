"""Runtime factory and DB hydration helper for OpsPilot AI's HybridRetriever."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings, get_settings
from backend.core.logging import get_logger
from backend.database.models import Document, DocumentChunk
from backend.retrieval.embeddings import (
    EmbeddingProvider,
    FastEmbedProvider,
    HashEmbeddingProvider,
)
from backend.retrieval.hybrid import HybridRetriever, IndexedChunk
from backend.retrieval.reranker import (
    FastEmbedCrossEncoderReranker,
    LexicalOverlapReranker,
    RerankerProvider,
)

logger = get_logger("opspilot.retrieval.runtime")

_retriever_instance: HybridRetriever | None = None


def build_retriever(
    *,
    settings: Settings | None = None,
    use_lightweight_test_models: bool = False,
) -> HybridRetriever:
    """Construct a HybridRetriever with real ONNX models or deterministic test doubles."""
    cfg = settings or get_settings()
    embedder: EmbeddingProvider
    reranker: RerankerProvider

    if use_lightweight_test_models or cfg.APP_ENV == "test":
        embedder = HashEmbeddingProvider(dimension=128)
        reranker = LexicalOverlapReranker()
        qdrant_url = None
    else:
        embedder = FastEmbedProvider(model_name=cfg.EMBEDDING_MODEL)
        reranker = FastEmbedCrossEncoderReranker(model_name=cfg.RERANKER_MODEL)
        qdrant_url = cfg.QDRANT_URL

    return HybridRetriever(
        embedder=embedder,
        reranker=reranker,
        qdrant_url=qdrant_url,
        collection_name=cfg.QDRANT_COLLECTION,
    )


def get_retriever() -> HybridRetriever:
    """Return the singleton HybridRetriever instance."""
    global _retriever_instance
    if _retriever_instance is None:
        _retriever_instance = build_retriever()
    return _retriever_instance


def set_retriever(retriever: HybridRetriever | None) -> None:
    """Override or reset the singleton HybridRetriever (used in tests and benchmarks)."""
    global _retriever_instance
    _retriever_instance = retriever


async def hydrate_retriever_from_db(session: AsyncSession, retriever: HybridRetriever) -> int:
    """Load persisted document chunks from PostgreSQL/SQLite into the retriever."""
    stmt = (
        select(DocumentChunk, Document)
        .join(Document, DocumentChunk.document_id == Document.id)
        .order_by(Document.ingested_at.asc(), DocumentChunk.chunk_index.asc())
    )
    rows = (await session.execute(stmt)).all()
    if not rows:
        return 0

    chunks = [
        IndexedChunk(
            chunk_id=chunk.id,
            point_id=chunk.qdrant_point_id or chunk.id,
            document_id=doc.id,
            title=doc.title,
            version=doc.version,
            chunk_index=chunk.chunk_index,
            section=str((chunk.chunk_metadata or {}).get("section") or "Overview"),
            content=chunk.content,
            service_scope=doc.service_scope or "platform",
            doc_type=str((doc.doc_metadata or {}).get("doc_type") or "runbook"),
            is_active=doc.is_active,
            token_estimate=int((chunk.chunk_metadata or {}).get("token_estimate") or 128),
            metadata=chunk.chunk_metadata or {},
        )
        for chunk, doc in rows
    ]
    count = retriever.index_chunks(chunks)
    logger.info("retriever_hydrated_from_db", chunk_count=count)
    return count
