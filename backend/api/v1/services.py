"""Service topology and hash-chained audit trail read endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.v1.schemas import (
    AuditEventResponse,
    AuditVerifyResponse,
    DependencyEdgeResponse,
    PaginatedResponse,
    ServiceResponse,
    TopologyResponse,
)
from backend.core.security import get_current_user, require_roles
from backend.database.audit import verify_audit_chain
from backend.database.models import AuditEvent, Service, ServiceDependency, User
from backend.database.session import get_db_session

router = APIRouter(tags=["topology-and-audit"])


@router.get("/services", response_model=list[ServiceResponse])
async def list_services(
    session: AsyncSession = Depends(get_db_session),
    _user: User = Depends(get_current_user),
) -> list[ServiceResponse]:
    """Return all registered simulated services."""
    rows = (await session.execute(select(Service).order_by(Service.name.asc()))).scalars().all()
    return [ServiceResponse.model_validate(r) for r in rows]


@router.get("/services/topology", response_model=TopologyResponse)
async def get_service_topology(
    session: AsyncSession = Depends(get_db_session),
    _user: User = Depends(get_current_user),
) -> TopologyResponse:
    """Return nodes and directed dependency edges for the simulated infrastructure."""
    services = (await session.execute(select(Service).order_by(Service.name.asc()))).scalars().all()
    id_to_name = {s.id: s.name for s in services}
    deps = (await session.execute(select(ServiceDependency))).scalars().all()

    edges = [
        DependencyEdgeResponse(
            source=id_to_name[d.source_service_id],
            target=id_to_name[d.target_service_id],
            dependency_type=d.dependency_type,
            criticality=d.criticality,
        )
        for d in deps
        if d.source_service_id in id_to_name and d.target_service_id in id_to_name
    ]
    return TopologyResponse(
        services=[ServiceResponse.model_validate(s) for s in services],
        edges=edges,
    )


@router.get("/audit", response_model=PaginatedResponse[AuditEventResponse])
async def list_audit_events(
    event_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
    _user: User = Depends(get_current_user),
) -> PaginatedResponse[AuditEventResponse]:
    """List append-only hash-chained audit events."""
    stmt = select(AuditEvent)
    count_stmt = select(func.count(AuditEvent.seq_id))
    if event_type:
        stmt = stmt.where(AuditEvent.event_type == event_type)
        count_stmt = count_stmt.where(AuditEvent.event_type == event_type)

    total = int((await session.execute(count_stmt)).scalar_one())
    rows = (await session.execute(stmt.order_by(AuditEvent.seq_id.desc()).limit(limit).offset(offset))).scalars().all()
    return PaginatedResponse(
        items=[AuditEventResponse.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/audit/verify", response_model=AuditVerifyResponse)
async def verify_audit_integrity(
    session: AsyncSession = Depends(get_db_session),
    _user: User = Depends(require_roles(["sre_approver", "admin"])),
) -> AuditVerifyResponse:
    """Cryptographically verify the SHA-256 hash chain across all audit events."""
    valid, count, err = await verify_audit_chain(session)
    return AuditVerifyResponse(valid=valid, verified_events=count, error=err)
