"""Shared pytest fixtures for OpsPilot AI unit and integration tests."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import Settings, get_settings
from backend.core.security import create_access_token, hash_password
from backend.database.models import User, UserRole
from backend.database.seed import seed_roles, seed_topology
from backend.database.session import Base, dispose_engine, get_engine, get_session_factory
from backend.main import create_app


@pytest.fixture()
async def test_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Create an isolated FastAPI app backed by a temporary SQLite database."""
    db_file = tmp_path / "test_opspilot.db"
    db_url = f"sqlite+aiosqlite:///{db_file}"

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("JWT_SECRET_KEY", "test-jwt-secret-key-with-at-least-32-chars-0001")
    monkeypatch.setenv("APPROVAL_HMAC_SECRET", "test-approval-hmac-secret-at-least-32-chars-0002")
    monkeypatch.setenv("RATE_LIMIT_REQUESTS_PER_MINUTE", "120")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")

    get_settings.cache_clear()
    await dispose_engine()

    settings = Settings()
    app = create_app(settings=settings)

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    yield app

    await dispose_engine()
    get_settings.cache_clear()


@pytest.fixture()
async def db_session(test_app) -> AsyncIterator[AsyncSession]:
    """Provide a database session bound to the isolated test DB."""
    factory = get_session_factory()
    async with factory() as session:
        yield session


@pytest.fixture()
async def seeded_users(db_session: AsyncSession) -> dict[str, dict[str, str]]:
    """Seed roles, topology, and one user per canonical RBAC role."""
    roles = await seed_roles(db_session)
    await seed_topology(db_session)

    users_spec = [
        ("admin_user", "admin@test.local", "AdminPass!1234", "admin"),
        ("sre_user", "sre@test.local", "SrePass!1234", "sre_approver"),
        ("eng_user", "eng@test.local", "EngPass!1234", "engineer"),
        ("viewer_user", "viewer@test.local", "ViewerPass!1234", "viewer"),
    ]
    out: dict[str, dict[str, str]] = {}
    for username, email, password, role_name in users_spec:
        u = User(
            username=username,
            email=email,
            full_name=f"Test {role_name}",
            password_hash=hash_password(password),
            is_active=True,
        )
        db_session.add(u)
        await db_session.flush()
        db_session.add(UserRole(user_id=u.id, role_id=roles[role_name].id))
        await db_session.flush()
        token = create_access_token(subject=u.id, username=u.username, roles=[role_name])
        out[role_name] = {
            "id": u.id,
            "username": username,
            "password": password,
            "token": token,
        }
    await db_session.commit()
    return out


@pytest.fixture()
async def client(test_app) -> AsyncIterator[AsyncClient]:
    """Provide an AsyncClient wired directly to the FastAPI ASGI app."""
    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
