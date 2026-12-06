"""Incident CRUD API endpoints with RBAC, pagination, and audit logging."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.v1.schemas import (
    IncidentCreateRequest,
    IncidentResponse,
    IncidentUpdateRequest,
    PaginatedResponse,
)
from backend.core.security import get_current_user, require_roles
from backend.database.audit import append_audit_event
from backend.database.models import Incident, User
from backend.database.session import get_db_session

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.get("", response_model=PaginatedResponse[IncidentResponse])
async def list_incidents(
    status_filter: str | None = Query(default=None, alias="status"),
    severity: str | None = Query(default=None),
    service: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
    _user: User = Depends(get_current_user),
) -> PaginatedResponse[IncidentResponse]:
    """List incidents with optional status, severity, and service filters."""
    stmt = select(Incident)
    count_stmt = select(func.count(Incident.id))

    if status_filter:
        stmt = stmt.where(Incident.status == status_filter)
        count_stmt = count_stmt.where(Incident.status == status_filter)
    if severity:
        stmt = stmt.where(Incident.severity == severity)
        count_stmt = count_stmt.where(Incident.severity == severity)
    if service:
        stmt = stmt.where(Incident.primary_service == service)
        count_stmt = count_stmt.where(Incident.primary_service == service)

    total = int((await session.execute(count_stmt)).scalar_one())
    rows = (
        (await session.execute(stmt.order_by(Incident.created_at.desc()).limit(limit).offset(offset))).scalars().all()
    )
    return PaginatedResponse(
        items=[IncidentResponse.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=IncidentResponse, status_code=status.HTTP_201_CREATED)
async def create_incident(
    payload: IncidentCreateRequest,
    session: AsyncSession = Depends(get_db_session),
    user: User = Depends(require_roles(["engineer", "sre_approver", "admin"])),
) -> IncidentResponse:
    """Create a new incident record (engineer, sre_approver, or admin)."""
    incident = Incident(
        title=payload.title,
        description=payload.description,
        severity=payload.severity,
        status="open",
        primary_service=payload.primary_service,
        category=payload.category,
        raw_payload=payload.raw_payload,
        normalized_payload={},
        reported_by=user.id,
    )
    session.add(incident)
    await session.flush()

    await append_audit_event(
        session,
        event_type="INCIDENT_CREATED",
        actor_id=user.id,
        actor_role=",".join(user.role_names),
        resource_type="incident",
        resource_id=incident.id,
        outcome="allowed",
        details={
            "title": incident.title,
            "severity": incident.severity,
            "primary_service": incident.primary_service,
        },
    )
    await session.commit()
    await session.refresh(incident)
    return IncidentResponse.model_validate(incident)


@router.get("/{incident_id}", response_model=IncidentResponse)
async def get_incident(
    incident_id: str,
    session: AsyncSession = Depends(get_db_session),
    _user: User = Depends(get_current_user),
) -> IncidentResponse:
    """Retrieve a single incident by ID."""
    incident = await session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")
    return IncidentResponse.model_validate(incident)


@router.patch("/{incident_id}", response_model=IncidentResponse)
async def update_incident(
    incident_id: str,
    payload: IncidentUpdateRequest,
    session: AsyncSession = Depends(get_db_session),
    user: User = Depends(require_roles(["engineer", "sre_approver", "admin"])),
) -> IncidentResponse:
    """Update incident status, severity, or classification."""
    incident = await session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")

    updates = payload.model_dump(exclude_unset=True)
    for field_name, value in updates.items():
        setattr(incident, field_name, value)
    if updates.get("status") == "resolved" and incident.resolved_at is None:
        incident.resolved_at = datetime.now(UTC)

    await append_audit_event(
        session,
        event_type="INCIDENT_UPDATED",
        actor_id=user.id,
        actor_role=",".join(user.role_names),
        resource_type="incident",
        resource_id=incident.id,
        outcome="allowed",
        details={"updated_fields": sorted(updates.keys())},
    )
    await session.commit()
    await session.refresh(incident)
    return IncidentResponse.model_validate(incident)
