"""Deterministic Fail-Closed Action Authorization Engine.

Security invariant: Authorization decisions are 100% deterministic Python logic
backed by static risk registries and cryptographic verification — NEVER delegated
to an LLM output or trusted from client-supplied claims.
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from backend.database.models import ApprovalRequest, User
from backend.mcp.gateway import canonical_args_hash, compute_approval_hmac
from backend.mcp.schemas import classify_action_risk

APPROVER_ROLES = frozenset({"sre_approver", "admin"})


@dataclass(frozen=True)
class AuthorizationDecision:
    allowed: bool
    code: str
    message: str
    risk_level: str


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


class AuthorizationEngine:
    """Stateless, fail-closed policy evaluator for HITL approvals and simulated executions."""

    def evaluate_approval_decision(
        self,
        *,
        request: ApprovalRequest,
        approver: User,
        now: datetime | None = None,
    ) -> AuthorizationDecision:
        """Verify whether `approver` is allowed to approve `request` right now."""
        current_time = now or datetime.now(UTC)
        policy = classify_action_risk(request.action_type)

        if policy.risk_level == "CRITICAL":
            return AuthorizationDecision(
                allowed=False,
                code="CRITICAL_ACTION_PROHIBITED",
                message=f"Action '{request.action_type}' is unconditionally prohibited.",
                risk_level="CRITICAL",
            )

        approver_roles = set(approver.role_names)
        if not approver_roles.intersection(APPROVER_ROLES):
            return AuthorizationDecision(
                allowed=False,
                code="FORBIDDEN_APPROVER_ROLE",
                message="Only users with 'sre_approver' or 'admin' role may approve remediations.",
                risk_level=policy.risk_level,
            )

        if request.status != "pending":
            return AuthorizationDecision(
                allowed=False,
                code="INVALID_APPROVAL_STATE",
                message=f"Approval request is in state '{request.status}', expected 'pending'.",
                risk_level=policy.risk_level,
            )

        if current_time > _ensure_utc(request.expires_at):
            return AuthorizationDecision(
                allowed=False,
                code="APPROVAL_EXPIRED",
                message="Approval request expired before decision.",
                risk_level=policy.risk_level,
            )

        # Enforce Four-Eyes rule on HIGH-risk operational actions
        if policy.requires_four_eyes and request.requested_by and request.requested_by == approver.id:
            return AuthorizationDecision(
                allowed=False,
                code="FOUR_EYES_VIOLATION",
                message=(
                    f"HIGH-risk action '{request.action_type}' requires an independent approver "
                    "(self-approval is prohibited)."
                ),
                risk_level=policy.risk_level,
            )

        return AuthorizationDecision(
            allowed=True,
            code="APPROVED_BY_POLICY",
            message="Approval decision permitted.",
            risk_level=policy.risk_level,
        )

    def evaluate_execution(
        self,
        *,
        request: ApprovalRequest,
        approval_token: str,
        action_type: str,
        arguments: dict[str, Any],
        idempotency_key: str,
        executor: User,
        hmac_secret: str,
        now: datetime | None = None,
    ) -> AuthorizationDecision:
        """Verify cryptographic token, expiry, single-use state, action, and canonical arg binding."""
        current_time = now or datetime.now(UTC)
        policy = classify_action_risk(action_type)

        if policy.risk_level == "CRITICAL":
            return AuthorizationDecision(
                allowed=False,
                code="CRITICAL_ACTION_PROHIBITED",
                message=f"Action '{action_type}' is unconditionally prohibited.",
                risk_level="CRITICAL",
            )

        if not set(executor.role_names).intersection(APPROVER_ROLES):
            return AuthorizationDecision(
                allowed=False,
                code="FORBIDDEN_EXECUTOR_ROLE",
                message="Only 'sre_approver' or 'admin' may execute approved simulated actions.",
                risk_level=policy.risk_level,
            )

        if request.status == "consumed":
            return AuthorizationDecision(
                allowed=False,
                code="APPROVAL_REPLAY_DETECTED",
                message="Approval token has already been consumed (replay prevented).",
                risk_level=policy.risk_level,
            )

        if request.status != "approved":
            return AuthorizationDecision(
                allowed=False,
                code="APPROVAL_NOT_APPROVED",
                message=f"Approval is in state '{request.status}'; execution denied.",
                risk_level=policy.risk_level,
            )

        expires_at = _ensure_utc(request.expires_at)
        if current_time > expires_at:
            return AuthorizationDecision(
                allowed=False,
                code="APPROVAL_EXPIRED",
                message="Approval token has expired.",
                risk_level=policy.risk_level,
            )

        if request.action_type != action_type:
            return AuthorizationDecision(
                allowed=False,
                code="ACTION_MISMATCH",
                message=(f"Approval binds '{request.action_type}', not '{action_type}'."),
                risk_level=policy.risk_level,
            )

        if not hmac.compare_digest(request.idempotency_key, idempotency_key):
            return AuthorizationDecision(
                allowed=False,
                code="IDEMPOTENCY_KEY_MISMATCH",
                message="Provided idempotency key does not match the approved request.",
                risk_level=policy.risk_level,
            )

        _, incoming_sha = canonical_args_hash(arguments)
        if not hmac.compare_digest(request.args_sha256, incoming_sha):
            return AuthorizationDecision(
                allowed=False,
                code="ARGUMENT_TAMPERING_DETECTED",
                message="Execution arguments hash does not match the approved canonical arguments.",
                risk_level=policy.risk_level,
            )

        expected_hmac = compute_approval_hmac(
            approval_id=request.id,
            incident_id=request.incident_id,
            action_type=request.action_type,
            args_sha256=request.args_sha256,
            nonce=request.nonce,
            approver_id=request.decided_by or "",
            expires_at_epoch=int(expires_at.timestamp()),
            secret=hmac_secret,
        )
        if (
            not request.signature_hmac
            or not hmac.compare_digest(request.signature_hmac, approval_token)
            or not hmac.compare_digest(expected_hmac, approval_token)
        ):
            return AuthorizationDecision(
                allowed=False,
                code="INVALID_APPROVAL_SIGNATURE",
                message="Cryptographic approval token signature verification failed.",
                risk_level=policy.risk_level,
            )

        return AuthorizationDecision(
            allowed=True,
            code="EXECUTION_AUTHORIZED",
            message="Cryptographic approval and policy checks passed.",
            risk_level=policy.risk_level,
        )
