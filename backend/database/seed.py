"""Idempotent database seeder for RBAC roles, baseline enterprise service topology,
and an optional bootstrap administrator account supplied via environment variables.
"""

from __future__ import annotations

import asyncio
import os

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.logging import configure_logging, get_logger
from backend.core.security import hash_password
from backend.database.models import Role, Service, ServiceDependency, User, UserRole
from backend.database.session import Base, dispose_engine, get_engine, get_session_factory

logger = get_logger("opspilot.seed")

DEFAULT_ROLES: dict[str, dict[str, object]] = {
    "viewer": {
        "description": "Read-only visibility into incidents, RCAs, graphs, and audit trail.",
        "permissions": {"read": True, "investigate": False, "approve": False, "admin": False},
    },
    "engineer": {
        "description": "Can submit incidents, run investigations, and draft remediation plans.",
        "permissions": {"read": True, "investigate": True, "approve": False, "admin": False},
    },
    "sre_approver": {
        "description": "Can review and approve/reject MEDIUM and HIGH risk remediation requests.",
        "permissions": {"read": True, "investigate": True, "approve": True, "admin": False},
    },
    "admin": {
        "description": "Full platform configuration, RBAC administration, and fault simulation.",
        "permissions": {"read": True, "investigate": True, "approve": True, "admin": True},
    },
}

BASELINE_SERVICES: list[dict[str, object]] = [
    {
        "name": "api-gateway",
        "tier": "edge",
        "description": "Ingress API gateway routing external client traffic.",
        "service_metadata": {"port": 8080, "slo_p99_ms": 150, "owner": "platform-edge"},
    },
    {
        "name": "auth-service",
        "tier": "core",
        "description": "JWT issuance, token introspection, and session validation.",
        "service_metadata": {"port": 8081, "slo_p99_ms": 80, "owner": "identity-sec"},
    },
    {
        "name": "payment-service",
        "tier": "core",
        "description": "Transaction processing and ledger persistence.",
        "service_metadata": {"port": 8082, "slo_p99_ms": 250, "owner": "payments"},
    },
    {
        "name": "inventory-service",
        "tier": "core",
        "description": "Real-time SKU reservation and stock level tracking.",
        "service_metadata": {"port": 8083, "slo_p99_ms": 120, "owner": "fulfillment"},
    },
    {
        "name": "notification-service",
        "tier": "async",
        "description": "Asynchronous email/webhook worker consuming RabbitMQ events.",
        "service_metadata": {"port": 8084, "slo_p99_ms": 500, "owner": "messaging"},
    },
    {
        "name": "postgres-primary",
        "tier": "datastore",
        "description": "Primary PostgreSQL transactional database.",
        "service_metadata": {"port": 5432, "max_connections": 100, "owner": "data-infra"},
    },
    {
        "name": "valkey-cache",
        "tier": "datastore",
        "description": "Valkey in-memory session & rate-limit store.",
        "service_metadata": {"port": 6379, "owner": "data-infra"},
    },
    {
        "name": "rabbitmq-broker",
        "tier": "messaging",
        "description": "AMQP message queue decoupling payment and notification workflows.",
        "service_metadata": {"port": 5672, "owner": "messaging"},
    },
]

BASELINE_DEPENDENCIES: list[tuple[str, str, str, str]] = [
    ("api-gateway", "auth-service", "http", "critical"),
    ("api-gateway", "payment-service", "http", "critical"),
    ("api-gateway", "inventory-service", "http", "high"),
    ("auth-service", "valkey-cache", "tcp", "critical"),
    ("auth-service", "postgres-primary", "sql", "high"),
    ("payment-service", "postgres-primary", "sql", "critical"),
    ("payment-service", "inventory-service", "http", "high"),
    ("payment-service", "rabbitmq-broker", "amqp", "high"),
    ("inventory-service", "postgres-primary", "sql", "critical"),
    ("notification-service", "rabbitmq-broker", "amqp", "critical"),
]


async def seed_roles(session: AsyncSession) -> dict[str, Role]:
    """Ensure all canonical RBAC roles exist."""
    role_map: dict[str, Role] = {}
    for name, cfg in DEFAULT_ROLES.items():
        existing = (await session.execute(select(Role).where(Role.name == name))).scalar_one_or_none()
        if existing is None:
            existing = Role(
                name=name,
                description=str(cfg["description"]),
                permissions=dict(cfg["permissions"]),  # type: ignore[arg-type]
            )
            session.add(existing)
            await session.flush()
        role_map[name] = existing
    return role_map


async def seed_topology(session: AsyncSession) -> dict[str, Service]:
    """Ensure baseline simulated microservices and dependency edges exist."""
    svc_map: dict[str, Service] = {}
    for item in BASELINE_SERVICES:
        name = str(item["name"])
        existing = (await session.execute(select(Service).where(Service.name == name))).scalar_one_or_none()
        if existing is None:
            existing = Service(
                name=name,
                tier=str(item["tier"]),
                description=str(item["description"]),
                service_metadata=dict(item["service_metadata"]),  # type: ignore[arg-type]
            )
            session.add(existing)
            await session.flush()
        svc_map[name] = existing

    for src, tgt, dep_type, criticality in BASELINE_DEPENDENCIES:
        src_id = svc_map[src].id
        tgt_id = svc_map[tgt].id
        existing_dep = (
            await session.execute(
                select(ServiceDependency).where(
                    ServiceDependency.source_service_id == src_id,
                    ServiceDependency.target_service_id == tgt_id,
                    ServiceDependency.dependency_type == dep_type,
                )
            )
        ).scalar_one_or_none()
        if existing_dep is None:
            session.add(
                ServiceDependency(
                    source_service_id=src_id,
                    target_service_id=tgt_id,
                    dependency_type=dep_type,
                    criticality=criticality,
                )
            )
    await session.flush()
    return svc_map


async def seed_bootstrap_admin(session: AsyncSession, roles: dict[str, Role]) -> User | None:
    """Optionally create a bootstrap admin when SEED_ADMIN_PASSWORD is provided via env."""
    username = os.getenv("SEED_ADMIN_USERNAME", "admin")
    email = os.getenv("SEED_ADMIN_EMAIL", "admin@opspilot.local")
    password = os.getenv("SEED_ADMIN_PASSWORD", "")

    if not password or password.startswith("replace_"):
        logger.info("bootstrap_admin_skipped_no_env_password")
        return None

    existing = (await session.execute(select(User).where(User.username == username))).scalar_one_or_none()
    if existing is not None:
        return existing

    admin = User(
        username=username,
        email=email,
        full_name="Bootstrap Administrator",
        password_hash=hash_password(password),
        is_active=True,
    )
    session.add(admin)
    await session.flush()
    session.add(UserRole(user_id=admin.id, role_id=roles["admin"].id))
    await session.flush()
    logger.info("bootstrap_admin_created", username=username)
    return admin


async def run_seed() -> None:
    configure_logging()
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = get_session_factory()
    async with factory() as session:
        roles = await seed_roles(session)
        services = await seed_topology(session)
        await seed_bootstrap_admin(session, roles)
        await session.commit()
        logger.info("seed_completed", role_count=len(roles), service_count=len(services))

    await dispose_engine()


if __name__ == "__main__":
    asyncio.run(run_seed())
