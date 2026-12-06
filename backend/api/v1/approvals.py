"""Human-in-the-Loop (HITL) Approval Queue and Governed Execution API endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.v1.schemas import PaginatedResponse
from backend.approvals.service import ApprovalService
from backend.core.security import get_current_user, require_roles
from backend.database.models import ApprovalRequest, User
from backend.database.session import get_db_session

router = APIRouter(prefix="/approvals", tags=["approvals-and-governance"])

_approval_service = ApprovalService()


class ApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    plan_id: str
    incident_id: str
    action_type: str
    risk_level: str
    canonical_args: dict[str, Any]
    args_sha256: str
    idempotency_key: str
    status: str
    requested_by: str | None
    decided_by: str | None
    decision_reason: str | None
    expires_at: datetime
    created_at: datetime
    decided_at: datetime | None
    consumed_at: datetime | None


class ApprovalDecisionRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


class ApprovalGrantedResponse(BaseModel):
    approval: ApprovalResponse
    approval_token: str


class ExecuteApprovedActionRequest(BaseModel):
    approval_token: str = Field(min_length=16, max_length=256)
    action_type: str = Field(min_length=2, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=8, max_length=128)


@router.get("", response_model=PaginatedResponse[ApprovalResponse])
async def list_approvals(
    status_filter: str | None = Query(default=None, alias="status"),
    incident_id: str | None = Query(default=None),
    risk_level: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_db_session),
    _user: User = Depends(get_current_user),
) -> PaginatedResponse[ApprovalResponse]:
    """List HITL approval queue items with status, incident, and risk filtering."""
    stmt = select(ApprovalRequest)
    count_stmt = select(func.count(ApprovalRequest.id))

    if status_filter:
        stmt = stmt.where(ApprovalRequest.status == status_filter)
        count_stmt = count_stmt.where(ApprovalRequest.status == status_filter)
    if incident_id:
        stmt = stmt.where(ApprovalRequest.incident_id == incident_id)
        count_stmt = count_stmt.where(ApprovalRequest.incident_id == incident_id)
    if risk_level:
        stmt = stmt.where(ApprovalRequest.risk_level == risk_level)
        count_stmt = count_stmt.where(ApprovalRequest.risk_level == risk_level)

    total = int((await session.execute(count_stmt)).scalar_one())
    rows = (
        (await session.execute(stmt.order_by(ApprovalRequest.created_at.desc()).limit(limit).offset(offset)))
        .scalars()
        .all()
    )
    return PaginatedResponse(
        items=[ApprovalResponse.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{approval_id}", response_model=ApprovalResponse)
async def get_approval(
    approval_id: str,
    session: AsyncSession = Depends(get_db_session),
    _user: User = Depends(get_current_user),
) -> ApprovalResponse:
    req = await session.get(ApprovalRequest, approval_id)
    if req is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
    return ApprovalResponse.model_validate(req)


@router.post("/{approval_id}/approve", response_model=ApprovalGrantedResponse)
async def approve_action(
    approval_id: str,
    payload: ApprovalDecisionRequest,
    session: AsyncSession = Depends(get_db_session),
    approver: User = Depends(require_roles(["sre_approver", "admin"])),
) -> ApprovalGrantedResponse:
    """Grant cryptographic approval for a pending simulated remediation action."""
    req, token = await _approval_service.approve(
        session,
        approval_id=approval_id,
        approver=approver,
        reason=payload.reason,
    )
    return ApprovalGrantedResponse(
        approval=ApprovalResponse.model_validate(req),
        approval_token=token,
    )


@router.post("/{approval_id}/reject", response_model=ApprovalResponse)
async def reject_action(
    approval_id: str,
    payload: ApprovalDecisionRequest,
    session: AsyncSession = Depends(get_db_session),
    approver: User = Depends(require_roles(["sre_approver", "admin"])),
) -> ApprovalResponse:
    """Reject a pending simulated remediation request."""
    req = await _approval_service.reject(
        session,
        approval_id=approval_id,
        approver=approver,
        reason=payload.reason,
    )
    return ApprovalResponse.model_validate(req)


@router.post("/{approval_id}/execute")
async def execute_approved_action(
    approval_id: str,
    payload: ExecuteApprovedActionRequest,
    session: AsyncSession = Depends(get_db_session),
    executor: User = Depends(require_roles(["sre_approver", "admin"])),
) -> dict[str, Any]:
    """Verify cryptographic token & canonical arguments, consume single-use approval, and run simulation."""
    return await _approval_service.execute(
        session,
        approval_id=approval_id,
        approval_token=payload.approval_token,
        action_type=payload.action_type,
        arguments=payload.arguments,
        idempotency_key=payload.idempotency_key,
        executor=executor,
    )


@router.post("/{approval_id}/rollback")
async def rollback_action(
    approval_id: str,
    payload: ApprovalDecisionRequest,
    session: AsyncSession = Depends(get_db_session),
    actor: User = Depends(require_roles(["sre_approver", "admin"])),
) -> dict[str, Any]:
    """Roll back a previously consumed reversible simulated remediation."""
    return await _approval_service.rollback(
        session,
        approval_id=approval_id,
        actor=actor,
        reason=payload.reason,
    )
