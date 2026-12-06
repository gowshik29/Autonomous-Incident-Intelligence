"""Unit tests for configuration security validation, JWT/bcrypt, and audit hash chains."""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings
from backend.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from backend.database.audit import append_audit_event, verify_audit_chain
from backend.database.models import AuditEvent


def test_production_rejects_placeholder_and_identical_secrets() -> None:
    with pytest.raises(ValueError, match="non-placeholder"):
        Settings(
            APP_ENV="production",
            JWT_SECRET_KEY="CHANGE_ME_123456789012345678901234567890",
            APPROVAL_HMAC_SECRET="valid-unique-secret-key-for-approvals-000001",
        )

    with pytest.raises(ValueError, match="distinct"):
        same = "a-very-strong-unique-secret-value-exceeding-32-chars"
        Settings(
            APP_ENV="production",
            JWT_SECRET_KEY=same,
            APPROVAL_HMAC_SECRET=same,
        )


def test_wildcard_cors_rejected() -> None:
    cfg = Settings(APP_ENV="test", CORS_ALLOW_ORIGINS="*")
    with pytest.raises(ValueError, match="Wildcard"):
        _ = cfg.cors_origins_list


def test_password_hashing_and_verification() -> None:
    hashed = hash_password("Sup3rS3cure!Pass")
    assert hashed != "Sup3rS3cure!Pass"
    assert verify_password("Sup3rS3cure!Pass", hashed) is True
    assert verify_password("WrongPassword", hashed) is False
    assert verify_password("Sup3rS3cure!Pass", "not-a-valid-bcrypt-hash") is False


def test_jwt_access_and_refresh_type_separation() -> None:
    cfg = Settings(
        APP_ENV="test",
        JWT_SECRET_KEY="unit-test-secret-key-with-plenty-of-entropy-12345",
        APPROVAL_HMAC_SECRET="unit-test-approval-key-with-plenty-of-entropy-67890",
    )
    access = create_access_token(subject="u-1", username="alice", roles=["engineer"], settings=cfg)
    refresh = create_refresh_token(subject="u-1", username="alice", roles=["engineer"], settings=cfg)

    decoded = decode_token(access, expected_type="access", settings=cfg)
    assert decoded["sub"] == "u-1"
    assert decoded["roles"] == ["engineer"]

    # Refresh token must NOT be accepted as an access token
    with pytest.raises(HTTPException) as exc_info:
        decode_token(refresh, expected_type="access", settings=cfg)
    assert exc_info.value.status_code == 401


async def test_audit_hash_chain_detects_tampering(db_session: AsyncSession) -> None:
    await append_audit_event(
        db_session,
        event_type="TEST_EVENT_1",
        actor_id="user-1",
        actor_role="admin",
        resource_type="incident",
        resource_id="inc-1",
        outcome="allowed",
        details={"step": 1},
    )
    second = await append_audit_event(
        db_session,
        event_type="TEST_EVENT_2",
        actor_id="user-1",
        actor_role="admin",
        resource_type="incident",
        resource_id="inc-1",
        outcome="allowed",
        details={"step": 2},
    )
    await db_session.commit()

    valid, count, err = await verify_audit_chain(db_session)
    assert valid is True
    assert count == 2
    assert err is None

    # Simulate illicit DB tampering on the second row
    await db_session.execute(update(AuditEvent).where(AuditEvent.seq_id == second.seq_id).values(outcome="tampered"))
    await db_session.commit()

    valid_after, _, err_after = await verify_audit_chain(db_session)
    assert valid_after is False
    assert err_after is not None
    assert "Tampered record detected" in err_after
