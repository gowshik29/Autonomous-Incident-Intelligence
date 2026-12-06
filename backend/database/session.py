"""Async SQLAlchemy 2.0 database engine and session lifecycle management.

Supports PostgreSQL 16 (asyncpg) as the primary datastore and SQLite (aiosqlite)
as a lightweight local development / unit-test mode.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import StaticPool

from backend.core.config import Settings, get_settings


class Base(DeclarativeBase):
    """Declarative base for all OpsPilot AI ORM models."""


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def build_engine(settings: Settings | None = None) -> AsyncEngine:
    """Create a configured AsyncEngine for PostgreSQL or SQLite."""
    cfg = settings or get_settings()
    if cfg.is_sqlite:
        connect_args = {"check_same_thread": False}
        kwargs: dict[str, object] = {
            "echo": cfg.DB_ECHO,
            "connect_args": connect_args,
        }
        if ":memory:" in cfg.DATABASE_URL:
            kwargs["poolclass"] = StaticPool
        engine = create_async_engine(cfg.DATABASE_URL, **kwargs)

        @event.listens_for(engine.sync_engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        return engine

    return create_async_engine(
        cfg.DATABASE_URL,
        echo=cfg.DB_ECHO,
        pool_pre_ping=True,
        pool_size=cfg.DB_POOL_SIZE,
        max_overflow=cfg.DB_MAX_OVERFLOW,
    )


def get_engine() -> AsyncEngine:
    """Return the singleton AsyncEngine, lazily initialized from settings."""
    global _engine, _session_factory
    if _engine is None:
        _engine = build_engine()
        _session_factory = async_sessionmaker(
            bind=_engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the singleton async_sessionmaker."""
    if _session_factory is None:
        get_engine()
    assert _session_factory is not None
    return _session_factory


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding a scoped AsyncSession."""
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def check_db_health() -> bool:
    """Run a lightweight connectivity check against the active database."""
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


async def dispose_engine() -> None:
    """Dispose the active engine cleanly during shutdown or test teardown."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None
