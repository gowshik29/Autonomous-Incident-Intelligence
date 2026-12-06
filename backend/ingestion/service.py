"""Document ingestion service handling deduplication, version tracking,
PostgreSQL persistence, and synchronization with HybridRetriever (Qdrant + BM25).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.logging import get_logger
from backend.database.models import Document, DocumentChunk
from backend.ingestion.chunker import chunk_document, compute_content_hash
from backend.ingestion.parsers import SourceType, parse_document
from backend.retrieval.hybrid import HybridRetriever, IndexedChunk

logger = get_logger("opspilot.ingestion")


@dataclass
class IngestionOutcome:
    """Result returned by IngestionService.ingest."""

    status: str  # "indexed" | "duplicate" | "new_version"
    document_id: str
    title: str
    version: int
    content_hash: str
    chunk_count: int
    service_scope: str
    metadata: dict[str, Any]


class IngestionService:
    """Coordinates parsing, deduplication, version bump, DB persistence, and vector indexing."""

    def __init__(self, retriever: HybridRetriever | None = None) -> None:
        self.retriever = retriever

    async def ingest(
        self,
        session: AsyncSession,
        *,
        source_type: SourceType,
        content: str | bytes,
        title: str | None = None,
        source_path: str | None = None,
        service_scope: str | None = None,
        chunk_size_chars: int = 900,
        chunk_overlap_chars: int = 150,
    ) -> IngestionOutcome:
        """Ingest a document with exact SHA-256 dedup and version tracking."""
        parsed = parse_document(source_type=source_type, content=content, title=title)
        content_hash = compute_content_hash(parsed.raw_text)

        # 1. Exact duplicate check
        existing_same = (
            await session.execute(select(Document).where(Document.content_hash == content_hash))
        ).scalar_one_or_none()
        if existing_same is not None:
            existing_chunks = (
                (await session.execute(select(DocumentChunk).where(DocumentChunk.document_id == existing_same.id)))
                .scalars()
                .all()
            )
            logger.info(
                "document_duplicate_skipped",
                document_id=existing_same.id,
                title=existing_same.title,
                version=existing_same.version,
            )
            return IngestionOutcome(
                status="duplicate",
                document_id=existing_same.id,
                title=existing_same.title,
                version=existing_same.version,
                content_hash=content_hash,
                chunk_count=len(existing_chunks),
                service_scope=existing_same.service_scope or "platform",
                metadata=existing_same.doc_metadata,
            )

        # 2. Version check for updated document with same title & source_type
        prior_docs = (
            (
                await session.execute(
                    select(Document)
                    .where(Document.title == parsed.title, Document.source_type == parsed.source_type)
                    .order_by(Document.version.desc())
                )
            )
            .scalars()
            .all()
        )

        version = 1
        outcome_status = "indexed"
        superseded_ids: list[str] = []
        if prior_docs:
            version = prior_docs[0].version + 1
            outcome_status = "new_version"
            for prev in prior_docs:
                if prev.is_active:
                    prev.is_active = False
                    superseded_ids.append(prev.id)

        # 3. Chunk & extract metadata
        chunk_specs, doc_meta = chunk_document(
            parsed,
            chunk_size_chars=chunk_size_chars,
            chunk_overlap_chars=chunk_overlap_chars,
            explicit_service=service_scope,
        )
        resolved_service = str(doc_meta.get("service_scope") or "platform")

        doc_record = Document(
            title=parsed.title,
            source_type=parsed.source_type,
            source_path=source_path,
            content_hash=content_hash,
            version=version,
            service_scope=resolved_service,
            is_active=True,
            doc_metadata=doc_meta,
        )
        session.add(doc_record)
        await session.flush()

        indexed_chunks: list[IndexedChunk] = []
        for spec in chunk_specs:
            point_id = str(uuid.uuid4())
            chunk_row = DocumentChunk(
                document_id=doc_record.id,
                chunk_index=spec.chunk_index,
                content=spec.content,
                qdrant_point_id=point_id,
                chunk_metadata={
                    **spec.metadata,
                    "title": doc_record.title,
                    "version": version,
                    "is_active": True,
                    "token_estimate": spec.token_estimate,
                },
            )
            session.add(chunk_row)
            await session.flush()

            indexed_chunks.append(
                IndexedChunk(
                    chunk_id=chunk_row.id,
                    point_id=point_id,
                    document_id=doc_record.id,
                    title=doc_record.title,
                    version=version,
                    chunk_index=spec.chunk_index,
                    section=spec.section,
                    content=spec.content,
                    service_scope=resolved_service,
                    doc_type=str(doc_meta.get("doc_type") or "runbook"),
                    is_active=True,
                    token_estimate=spec.token_estimate,
                    metadata=chunk_row.chunk_metadata,
                )
            )

        await session.flush()

        # 4. Sync with HybridRetriever (Qdrant + BM25)
        if self.retriever is not None:
            for old_doc_id in superseded_ids:
                self.retriever.mark_document_inactive(old_doc_id)
            self.retriever.index_chunks(indexed_chunks)

        logger.info(
            "document_ingested",
            status=outcome_status,
            document_id=doc_record.id,
            title=doc_record.title,
            version=version,
            chunk_count=len(indexed_chunks),
            service_scope=resolved_service,
        )
        return IngestionOutcome(
            status=outcome_status,
            document_id=doc_record.id,
            title=doc_record.title,
            version=version,
            content_hash=content_hash,
            chunk_count=len(indexed_chunks),
            service_scope=resolved_service,
            metadata=doc_meta,
        )
