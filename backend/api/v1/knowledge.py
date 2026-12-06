"""Document ingestion, hybrid RAG search, and local LLM registry API endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.v1.schemas import PaginatedResponse
from backend.core.llm.types import AUDITED_MODEL_REGISTRY
from backend.core.security import get_current_user, require_roles
from backend.database.audit import append_audit_event
from backend.database.models import Document, User
from backend.database.session import get_db_session
from backend.ingestion.parsers import SourceType
from backend.ingestion.service import IngestionService
from backend.retrieval.hybrid import RetrievalMode
from backend.retrieval.runtime import get_retriever

router = APIRouter(tags=["knowledge-and-ai"])


class DocumentIngestRequest(BaseModel):
    title: str = Field(min_length=2, max_length=255)
    source_type: SourceType = "markdown"
    content: str = Field(min_length=1, max_length=200_000)
    service_scope: str | None = Field(default=None, max_length=128)
    source_path: str | None = Field(default=None, max_length=512)


class DocumentIngestResponse(BaseModel):
    status: Literal["indexed", "duplicate", "new_version"]
    document_id: str
    title: str
    version: int
    content_hash: str
    chunk_count: int
    service_scope: str
    metadata: dict[str, Any]


class DocumentSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    source_type: str
    content_hash: str
    version: int
    service_scope: str | None
    is_active: bool
    doc_metadata: dict[str, Any]
    ingested_at: datetime


class RetrievalSearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    mode: RetrievalMode = "hybrid_rerank"
    top_k: int = Field(default=5, ge=1, le=20)
    service_scope: str | None = Field(default=None, max_length=128)
    doc_type: str | None = Field(default=None, max_length=64)
    active_only: bool = True
    max_context_tokens: int = Field(default=3000, ge=256, le=12000)


class CitationPassageResponse(BaseModel):
    chunk_id: str
    document_id: str
    title: str
    version: int
    chunk_index: int
    section: str
    service_scope: str
    doc_type: str
    citation_label: str
    content: str
    token_estimate: int
    score: float
    score_breakdown: dict[str, float]


class RetrievalSearchResponse(BaseModel):
    query: str
    mode: RetrievalMode
    passages: list[CitationPassageResponse]
    total_tokens_used: int
    max_context_tokens: int
    latency_ms: float
    stage_timings_ms: dict[str, float]


@router.post(
    "/documents/ingest",
    response_model=DocumentIngestResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_document(
    payload: DocumentIngestRequest,
    session: AsyncSession = Depends(get_db_session),
    user: User = Depends(require_roles(["engineer", "sre_approver", "admin"])),
) -> DocumentIngestResponse:
    """Ingest a runbook, architecture doc, CSV/JSON artifact, or log capture into Hybrid RAG."""
    service = IngestionService(retriever=get_retriever())
    try:
        outcome = await service.ingest(
            session,
            source_type=payload.source_type,
            content=payload.content,
            title=payload.title,
            source_path=payload.source_path,
            service_scope=payload.service_scope,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    await append_audit_event(
        session,
        event_type="DOCUMENT_INGESTED",
        actor_id=user.id,
        actor_role=",".join(user.role_names),
        resource_type="document",
        resource_id=outcome.document_id,
        outcome="allowed",
        details={
            "status": outcome.status,
            "title": outcome.title,
            "version": outcome.version,
            "chunk_count": outcome.chunk_count,
        },
    )
    await session.commit()
    return DocumentIngestResponse(
        status=outcome.status,  # type: ignore[arg-type]
        document_id=outcome.document_id,
        title=outcome.title,
        version=outcome.version,
        content_hash=outcome.content_hash,
        chunk_count=outcome.chunk_count,
        service_scope=outcome.service_scope,
        metadata=outcome.metadata,
    )


@router.get("/documents", response_model=PaginatedResponse[DocumentSummaryResponse])
async def list_documents(
    service_scope: str | None = Query(default=None),
    active_only: bool = Query(default=True),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
    _user: User = Depends(get_current_user),
) -> PaginatedResponse[DocumentSummaryResponse]:
    """List ingested documents with version and active-status filtering."""
    stmt = select(Document)
    count_stmt = select(func.count(Document.id))
    if service_scope:
        stmt = stmt.where(Document.service_scope == service_scope)
        count_stmt = count_stmt.where(Document.service_scope == service_scope)
    if active_only:
        stmt = stmt.where(Document.is_active.is_(True))
        count_stmt = count_stmt.where(Document.is_active.is_(True))

    total = int((await session.execute(count_stmt)).scalar_one())
    rows = (
        (await session.execute(stmt.order_by(Document.ingested_at.desc()).limit(limit).offset(offset))).scalars().all()
    )
    return PaginatedResponse(
        items=[DocumentSummaryResponse.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/retrieval/search", response_model=RetrievalSearchResponse)
async def search_knowledge(
    payload: RetrievalSearchRequest,
    _user: User = Depends(get_current_user),
) -> RetrievalSearchResponse:
    """Execute hybrid retrieval (Dense + BM25 + RRF + Cross-Encoder Reranking) with citations."""
    retriever = get_retriever()
    result = retriever.search(
        payload.query,
        mode=payload.mode,
        top_k=payload.top_k,
        service_scope=payload.service_scope,
        doc_type=payload.doc_type,
        active_only=payload.active_only,
        max_context_tokens=payload.max_context_tokens,
    )
    return RetrievalSearchResponse(
        query=result.query,
        mode=result.mode,
        passages=[
            CitationPassageResponse(
                chunk_id=p.chunk_id,
                document_id=p.document_id,
                title=p.title,
                version=p.version,
                chunk_index=p.chunk_index,
                section=p.section,
                service_scope=p.service_scope,
                doc_type=p.doc_type,
                citation_label=p.citation_label,
                content=p.content,
                token_estimate=p.token_estimate,
                score=p.score,
                score_breakdown=p.score_breakdown,
            )
            for p in result.passages
        ],
        total_tokens_used=result.total_tokens_used,
        max_context_tokens=result.max_context_tokens,
        latency_ms=result.latency_ms,
        stage_timings_ms=result.stage_timings_ms,
    )


@router.get("/llm/models")
async def list_audited_models(
    _user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Return all license-audited open-weight local LLM profiles."""
    return [
        {
            "model_id": profile.model_id,
            "family": profile.family,
            "license_spdx": profile.license_spdx,
            "capability_mode": profile.capability_mode,
            "supports_native_tools": profile.supports_native_tools,
            "supports_json_schema": profile.supports_json_schema,
            "max_context_tokens": profile.max_context_tokens,
            "recommended_ram_gb": profile.recommended_ram_gb,
            "quantization": profile.quantization,
        }
        for profile in AUDITED_MODEL_REGISTRY.values()
    ]
