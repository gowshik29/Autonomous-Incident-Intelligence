"""Tamper-evident SHA-256 hash-chained audit trail helper."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models import AuditEvent

GENESIS_HASH = "0" * 64


def compute_audit_hash(
    *,
    event_id: str,
    event_type: str,
    actor_id: str,
    actor_role: str,
    resource_type: str,
    resource_id: str,
    outcome: str,
    details: dict[str, Any],
    created_at_iso: str,
    prev_hash: str,
) -> str:
    """Compute a deterministic SHA-256 hash chaining this audit record to prev_hash."""
    canonical = json.dumps(
        {
            "event_id": event_id,
            "event_type": event_type,
            "actor_id": actor_id,
            "actor_role": actor_role,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "outcome": outcome,
            "details": details,
            "created_at": created_at_iso,
            "prev_hash": prev_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def append_audit_event(
    session: AsyncSession,
    *,
    event_type: str,
    actor_id: str,
    actor_role: str,
    resource_type: str,
    resource_id: str,
    outcome: str,
    details: dict[str, Any] | None = None,
) -> AuditEvent:
    """Append a new hash-chained audit event within the caller's session."""
    last_stmt = select(AuditEvent.event_hash).order_by(desc(AuditEvent.seq_id)).limit(1)
    result = await session.execute(last_stmt)
    prev_hash = result.scalar_one_or_none() or GENESIS_HASH

    event_id = str(uuid.uuid4())
    created_at = datetime.now(UTC).replace(microsecond=0)
    payload_details = details or {}
    event_hash = compute_audit_hash(
        event_id=event_id,
        event_type=event_type,
        actor_id=actor_id,
        actor_role=actor_role,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        details=payload_details,
        created_at_iso=created_at.isoformat(),
        prev_hash=prev_hash,
    )

    record = AuditEvent(
        event_id=event_id,
        event_type=event_type,
        actor_id=actor_id,
        actor_role=actor_role,
        resource_type=resource_type,
        resource_id=resource_id,
        outcome=outcome,
        details=payload_details,
        prev_hash=prev_hash,
        event_hash=event_hash,
        created_at=created_at,
    )
    session.add(record)
    await session.flush()
    return record


async def verify_audit_chain(session: AsyncSession) -> tuple[bool, int, str | None]:
    """Verify hash-chain integrity across all audit_events rows.

    Returns (is_valid, verified_count, first_error_message).
    """
    stmt = select(AuditEvent).order_by(AuditEvent.seq_id.asc())
    rows = (await session.execute(stmt)).scalars().all()
    expected_prev = GENESIS_HASH

    for row in rows:
        if row.prev_hash != expected_prev:
            return (
                False,
                row.seq_id,
                f"Chain break at seq_id={row.seq_id}: prev_hash mismatch.",
            )
        created = row.created_at
        if created.tzinfo is None:
            created = created.replace(tzinfo=UTC)
        expected_hash = compute_audit_hash(
            event_id=row.event_id,
            event_type=row.event_type,
            actor_id=row.actor_id,
            actor_role=row.actor_role,
            resource_type=row.resource_type,
            resource_id=row.resource_id,
            outcome=row.outcome,
            details=row.details or {},
            created_at_iso=created.replace(microsecond=0).isoformat(),
            prev_hash=row.prev_hash,
        )
        if row.event_hash != expected_hash:
            return (
                False,
                row.seq_id,
                f"Tampered record detected at seq_id={row.seq_id}: event_hash mismatch.",
            )
        expected_prev = row.event_hash

    return True, len(rows), None
