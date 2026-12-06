"""Cryptographic HITL Approval lifecycle service with atomic single-use consumption
and simulated remediation execution + rollback support.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import get_settings
from backend.core.errors import OpsPilotError
from backend.core.logging import get_logger
from backend.database.audit import append_audit_event
from backend.database.models import (
    ApprovalRequest,
    Incident,
    MetricPoint,
    RemediationPlan,
    Service,
    User,
)
from backend.mcp.gateway import CallerContext, MCPToolGateway, compute_approval_hmac
from backend.mcp.schemas import classify_action_risk
from backend.security.policy import APPROVER_ROLES, AuthorizationEngine

logger = get_logger("opspilot.approvals")


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


class ApprovalService:
    """Manages approval decisions, replay-proof atomic execution, verification, and rollback."""

    def __init__(self, engine: AuthorizationEngine | None = None) -> None:
        self.authz = engine or AuthorizationEngine()

    async def approve(
        self,
        session: AsyncSession,
        *,
        approval_id: str,
        approver: User,
        reason: str,
        now: datetime | None = None,
    ) -> tuple[ApprovalRequest, str]:
        """Approve a pending request and mint its single-use HMAC-SHA256 execution token."""
        req = await session.get(ApprovalRequest, approval_id)
        if req is None:
            raise OpsPilotError(
                "Approval request not found.",
                status_code=status.HTTP_404_NOT_FOUND,
                error_code="APPROVAL_NOT_FOUND",
            )

        current_time = now or datetime.now(UTC)
        decision = self.authz.evaluate_approval_decision(request=req, approver=approver, now=current_time)
        if not decision.allowed:
            if decision.code == "APPROVAL_EXPIRED" and req.status == "pending":
                req.status = "expired"
                await session.flush()
            await append_audit_event(
                session,
                event_type="APPROVAL_DECISION_DENIED",
                actor_id=approver.id,
                actor_role=",".join(approver.role_names),
                resource_type="approval_request",
                resource_id=req.id,
                outcome="denied",
                details={"code": decision.code, "reason": decision.message},
            )
            await session.commit()
            http_status = (
                status.HTTP_409_CONFLICT
                if decision.code in ("INVALID_APPROVAL_STATE", "APPROVAL_EXPIRED")
                else status.HTTP_403_FORBIDDEN
            )
            raise OpsPilotError(
                decision.message,
                status_code=http_status,
                error_code=decision.code,
            )

        settings = get_settings()
        expires_epoch = int(_ensure_utc(req.expires_at).timestamp())
        token = compute_approval_hmac(
            approval_id=req.id,
            incident_id=req.incident_id,
            action_type=req.action_type,
            args_sha256=req.args_sha256,
            nonce=req.nonce,
            approver_id=approver.id,
            expires_at_epoch=expires_epoch,
            secret=settings.APPROVAL_HMAC_SECRET,
        )

        req.status = "approved"
        req.decided_by = approver.id
        req.decided_at = current_time
        req.decision_reason = reason
        req.signature_hmac = token
        await session.flush()

        await append_audit_event(
            session,
            event_type="APPROVAL_GRANTED",
            actor_id=approver.id,
            actor_role=",".join(approver.role_names),
            resource_type="approval_request",
            resource_id=req.id,
            outcome="approved",
            details={
                "action_type": req.action_type,
                "risk_level": req.risk_level,
                "args_sha256": req.args_sha256,
                "reason": reason,
            },
        )
        await session.commit()
        await session.refresh(req)
        return req, token

    async def reject(
        self,
        session: AsyncSession,
        *,
        approval_id: str,
        approver: User,
        reason: str,
    ) -> ApprovalRequest:
        """Reject a pending approval request and log the decision."""
        req = await session.get(ApprovalRequest, approval_id)
        if req is None:
            raise OpsPilotError(
                "Approval request not found.",
                status_code=status.HTTP_404_NOT_FOUND,
                error_code="APPROVAL_NOT_FOUND",
            )
        if not set(approver.role_names).intersection(APPROVER_ROLES):
            raise OpsPilotError(
                "Only 'sre_approver' or 'admin' may reject approval requests.",
                status_code=status.HTTP_403_FORBIDDEN,
                error_code="FORBIDDEN_APPROVER_ROLE",
            )
        if req.status != "pending":
            raise OpsPilotError(
                f"Cannot reject approval in state '{req.status}'.",
                status_code=status.HTTP_409_CONFLICT,
                error_code="INVALID_APPROVAL_STATE",
            )

        req.status = "rejected"
        req.decided_by = approver.id
        req.decided_at = datetime.now(UTC)
        req.decision_reason = reason

        await append_audit_event(
            session,
            event_type="APPROVAL_REJECTED",
            actor_id=approver.id,
            actor_role=",".join(approver.role_names),
            resource_type="approval_request",
            resource_id=req.id,
            outcome="rejected",
            details={"action_type": req.action_type, "reason": reason},
        )
        await session.commit()
        await session.refresh(req)
        return req

    async def execute(
        self,
        session: AsyncSession,
        *,
        approval_id: str,
        approval_token: str,
        action_type: str,
        arguments: dict[str, Any],
        idempotency_key: str,
        executor: User,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Atomically verify & consume a single-use approval and apply simulated remediation."""
        req = await session.get(ApprovalRequest, approval_id)
        if req is None:
            raise OpsPilotError(
                "Approval request not found.",
                status_code=status.HTTP_404_NOT_FOUND,
                error_code="APPROVAL_NOT_FOUND",
            )

        current_time = now or datetime.now(UTC)
        settings = get_settings()
        decision = self.authz.evaluate_execution(
            request=req,
            approval_token=approval_token,
            action_type=action_type,
            arguments=arguments,
            idempotency_key=idempotency_key,
            executor=executor,
            hmac_secret=settings.APPROVAL_HMAC_SECRET,
            now=current_time,
        )
        if not decision.allowed:
            if decision.code == "APPROVAL_EXPIRED" and req.status == "approved":
                req.status = "expired"
                await session.flush()
            await append_audit_event(
                session,
                event_type="EXECUTION_DENIED",
                actor_id=executor.id,
                actor_role=",".join(executor.role_names),
                resource_type="approval_request",
                resource_id=req.id,
                outcome="denied",
                details={"code": decision.code, "attempted_action": action_type},
            )
            await session.commit()
            http_status = (
                status.HTTP_409_CONFLICT
                if decision.code in ("APPROVAL_REPLAY_DETECTED", "APPROVAL_NOT_APPROVED", "APPROVAL_EXPIRED")
                else status.HTTP_403_FORBIDDEN
            )
            raise OpsPilotError(
                decision.message,
                status_code=http_status,
                error_code=decision.code,
            )

        # Atomic compare-and-swap transition prevents concurrent replay race conditions
        cas_result = await session.execute(
            update(ApprovalRequest)
            .where(
                ApprovalRequest.id == req.id,
                ApprovalRequest.status == "approved",
            )
            .values(status="consumed", consumed_at=current_time)
        )
        if cas_result.rowcount != 1:
            await append_audit_event(
                session,
                event_type="EXECUTION_CONCURRENT_REPLAY_BLOCKED",
                actor_id=executor.id,
                actor_role=",".join(executor.role_names),
                resource_type="approval_request",
                resource_id=req.id,
                outcome="denied",
                details={"code": "APPROVAL_REPLAY_DETECTED"},
            )
            await session.commit()
            raise OpsPilotError(
                "Approval token was already consumed by a concurrent request.",
                status_code=status.HTTP_409_CONFLICT,
                error_code="APPROVAL_REPLAY_DETECTED",
            )

        # Apply simulated remediation state change strictly in the isolated DB/simulator model
        target_service = str(arguments.get("target_service") or arguments.get("service") or "")
        before_metrics: dict[str, float] = {}

        if target_service:
            svc = (await session.execute(select(Service).where(Service.name == target_service))).scalar_one_or_none()
            if svc is not None:
                # Snapshot latest pre-remediation metrics before recording simulated recovery
                latest_pts = (
                    (
                        await session.execute(
                            select(MetricPoint)
                            .where(MetricPoint.service_id == svc.id)
                            .order_by(MetricPoint.observed_at.asc())
                        )
                    )
                    .scalars()
                    .all()
                )
                for pt in latest_pts:
                    before_metrics[pt.metric_name] = float(pt.value)

                svc.health_status = "healthy"
                # Record simulated post-remediation improvement telemetry if fault metrics existed
                if before_metrics:
                    for m_name, old_val in before_metrics.items():
                        improved_val = round(old_val * 0.2, 3) if old_val > 0 else 0.0
                        session.add(
                            MetricPoint(
                                service_id=svc.id,
                                metric_name=m_name,
                                value=improved_val,
                                labels={"phase": "post_simulated_remediation", "approval_id": req.id},
                            )
                        )

        plan = await session.get(RemediationPlan, req.plan_id)
        if plan is not None:
            plan.status = "executed"

        incident = await session.get(Incident, req.incident_id)
        await session.flush()

        # Run Verification Agent through MCPToolGateway
        verification: dict[str, Any] | None = None
        if target_service:
            gateway = MCPToolGateway(session)
            caller = CallerContext(
                actor_id=executor.id,
                roles=frozenset(executor.role_names),
                is_agent=False,
            )
            verification = await gateway.invoke(
                "verify_service_recovery",
                {
                    "incident_id": req.incident_id,
                    "service_name": target_service,
                    "before_metrics": before_metrics,
                },
                caller,
            )
            if incident is not None and verification["verdict"] == "resolved":
                incident.status = "resolved"
                incident.resolved_at = current_time
            elif incident is not None:
                incident.status = "remediating"

        await append_audit_event(
            session,
            event_type="SIMULATED_REMEDIATION_EXECUTED",
            actor_id=executor.id,
            actor_role=",".join(executor.role_names),
            resource_type="approval_request",
            resource_id=req.id,
            outcome="executed",
            details={
                "action_type": req.action_type,
                "target_service": target_service,
                "verification_verdict": verification["verdict"] if verification else None,
            },
        )
        await session.commit()
        return {
            "executed": True,
            "simulated_environment": True,
            "approval_id": req.id,
            "incident_id": req.incident_id,
            "action_type": req.action_type,
            "target_service": target_service,
            "consumed_at": current_time.isoformat(),
            "verification": verification,
        }

    async def rollback(
        self,
        session: AsyncSession,
        *,
        approval_id: str,
        actor: User,
        reason: str,
    ) -> dict[str, Any]:
        """Roll back a previously consumed reversible simulated remediation."""
        req = await session.get(ApprovalRequest, approval_id)
        if req is None:
            raise OpsPilotError(
                "Approval request not found.",
                status_code=status.HTTP_404_NOT_FOUND,
                error_code="APPROVAL_NOT_FOUND",
            )
        if not set(actor.role_names).intersection(APPROVER_ROLES):
            raise OpsPilotError(
                "Only 'sre_approver' or 'admin' may trigger simulated rollback.",
                status_code=status.HTTP_403_FORBIDDEN,
                error_code="FORBIDDEN_ROLLBACK_ROLE",
            )
        if req.status != "consumed":
            raise OpsPilotError(
                f"Only consumed actions can be rolled back (current state: '{req.status}').",
                status_code=status.HTTP_409_CONFLICT,
                error_code="INVALID_ROLLBACK_STATE",
            )

        policy = classify_action_risk(req.action_type)
        if not policy.reversible:
            raise OpsPilotError(
                f"Action '{req.action_type}' is not marked reversible.",
                status_code=status.HTTP_400_BAD_REQUEST,
                error_code="ACTION_NOT_REVERSIBLE",
            )

        req.status = "rolled_back"
        plan = await session.get(RemediationPlan, req.plan_id)
        if plan is not None:
            plan.status = "rolled_back"

        target_service = str(
            (req.canonical_args or {}).get("target_service") or (req.canonical_args or {}).get("service") or ""
        )
        if target_service:
            svc = (await session.execute(select(Service).where(Service.name == target_service))).scalar_one_or_none()
            if svc is not None:
                svc.health_status = "degraded"

        incident = await session.get(Incident, req.incident_id)
        if incident is not None:
            incident.status = "investigating"
            incident.resolved_at = None

        await append_audit_event(
            session,
            event_type="SIMULATED_ROLLBACK_EXECUTED",
            actor_id=actor.id,
            actor_role=",".join(actor.role_names),
            resource_type="approval_request",
            resource_id=req.id,
            outcome="rolled_back",
            details={"action_type": req.action_type, "target_service": target_service, "reason": reason},
        )
        await session.commit()
        return {
            "rolled_back": True,
            "approval_id": req.id,
            "action_type": req.action_type,
            "target_service": target_service,
            "reason": reason,
        }
