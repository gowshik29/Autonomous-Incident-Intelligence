"""Integration tests for Phase 2 Foundation API, RBAC, Alembic migrations, and rate limiting."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from httpx import AsyncClient

from backend.core.config import Settings, get_settings
from backend.core.rate_limit import RateLimiter
from backend.database.session import dispose_engine


async def test_system_health_ready_metrics_and_openapi(client: AsyncClient) -> None:
    health = await client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert "X-Request-ID" in health.headers

    ready = await client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"]["database"] == "ok"

    metrics = await client.get("/metrics")
    assert metrics.status_code == 200
    assert "opspilot_http_requests_total" in metrics.text

    openapi = await client.get("/openapi.json")
    assert openapi.status_code == 200
    assert "/api/v1/auth/token" in openapi.json()["paths"]


async def test_auth_login_refresh_and_me(client: AsyncClient, seeded_users: dict[str, dict[str, str]]) -> None:
    eng = seeded_users["engineer"]

    # Wrong password returns 401 with structured error envelope
    bad_login = await client.post(
        "/api/v1/auth/token",
        data={"username": eng["username"], "password": "wrong-password"},
    )
    assert bad_login.status_code == 401
    assert bad_login.json()["error_code"] == "HTTP_401"

    # Correct credentials issue access + refresh tokens
    login = await client.post(
        "/api/v1/auth/token",
        data={"username": eng["username"], "password": eng["password"]},
    )
    assert login.status_code == 200
    tokens = login.json()
    assert tokens["token_type"] == "bearer"

    me = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["username"] == eng["username"]
    assert me.json()["roles"] == ["engineer"]

    refreshed = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert refreshed.status_code == 200
    assert "access_token" in refreshed.json()


async def test_rbac_user_management_and_incidents_crud(
    client: AsyncClient, seeded_users: dict[str, dict[str, str]]
) -> None:
    viewer_headers = {"Authorization": f"Bearer {seeded_users['viewer']['token']}"}
    eng_headers = {"Authorization": f"Bearer {seeded_users['engineer']['token']}"}
    admin_headers = {"Authorization": f"Bearer {seeded_users['admin']['token']}"}

    # Viewer cannot create incidents or manage users
    deny_inc = await client.post(
        "/api/v1/incidents",
        headers=viewer_headers,
        json={"title": "DB pool spike", "severity": "high", "primary_service": "payment-service"},
    )
    assert deny_inc.status_code == 403

    deny_users = await client.get("/api/v1/users", headers=eng_headers)
    assert deny_users.status_code == 403

    # Admin creates a new user and updates roles
    new_user = await client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "username": "oncall_jane",
            "email": "jane@opspilot.example.com",
            "password": "StrongPassword!99",
            "full_name": "Jane SRE",
            "roles": ["engineer"],
        },
    )
    assert new_user.status_code == 201
    created_uid = new_user.json()["id"]

    patched_roles = await client.patch(
        f"/api/v1/users/{created_uid}/roles",
        headers=admin_headers,
        json={"roles": ["engineer", "sre_approver"]},
    )
    assert patched_roles.status_code == 200
    assert patched_roles.json()["roles"] == ["engineer", "sre_approver"]

    # Engineer creates and updates an incident; viewer can read it
    created_inc = await client.post(
        "/api/v1/incidents",
        headers=eng_headers,
        json={
            "title": "PostgreSQL connection pool exhausted",
            "description": "payment-service returning 503 with pool timeout errors",
            "severity": "critical",
            "primary_service": "payment-service",
            "raw_payload": {"alert": "pg_pool_exhausted"},
        },
    )
    assert created_inc.status_code == 201
    inc_id = created_inc.json()["id"]

    listed = await client.get(
        "/api/v1/incidents?severity=critical&limit=10&offset=0",
        headers=viewer_headers,
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == inc_id

    updated = await client.patch(
        f"/api/v1/incidents/{inc_id}",
        headers=eng_headers,
        json={"status": "resolved"},
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "resolved"
    assert updated.json()["resolved_at"] is not None

    # Service topology & hash-chained audit verification
    topo = await client.get("/api/v1/services/topology", headers=viewer_headers)
    assert topo.status_code == 200
    assert len(topo.json()["services"]) == 8
    assert len(topo.json()["edges"]) == 10

    audit_verify = await client.get("/api/v1/audit/verify", headers=admin_headers)
    assert audit_verify.status_code == 200
    assert audit_verify.json()["valid"] is True
    assert audit_verify.json()["verified_events"] >= 4


async def test_rate_limiter_enforces_limit_with_429() -> None:
    limiter = RateLimiter(limit_per_minute=2, valkey_url=None)
    r1 = await limiter.check("ip:10.0.0.1")
    r2 = await limiter.check("ip:10.0.0.1")
    r3 = await limiter.check("ip:10.0.0.1")
    assert r1.allowed is True and r1.remaining == 1
    assert r2.allowed is True and r2.remaining == 0
    assert r3.allowed is False and r3.remaining == 0


def test_alembic_upgrade_and_downgrade_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify 0001_initial_schema upgrades cleanly to head and downgrades cleanly to base."""
    db_file = tmp_path / "alembic_test.db"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    get_settings.cache_clear()

    repo_root = Path(__file__).resolve().parents[2]
    alembic_cfg = AlembicConfig(str(repo_root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(repo_root / "backend/database/migrations"))

    command.upgrade(alembic_cfg, "head")
    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")

    assert db_file.exists()
    # Ensure settings cache reset
    get_settings.cache_clear()
    _ = Settings()
    _ = dispose_engine
