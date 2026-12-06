# OpsPilot AI — Database Schema & Persistence Architecture

## Overview
OpsPilot AI uses **PostgreSQL 16** (via SQLAlchemy 2.0 `asyncpg`) as its primary relational datastore, with a portable **SQLite (`aiosqlite`)** development and CI test mode. All schema changes are managed deterministically via **Alembic** (`backend/database/migrations/`).

## Domain Tables (18 Normalized Entities)
1. **Identity & RBAC:** `users`, `roles`, `user_roles` — salted bcrypt passwords, DB-verified roles (`viewer`, `engineer`, `sre_approver`, `admin`).
2. **Infrastructure Topology:** `services`, `service_dependencies` — directed service dependency graph with protocol (`http`, `sql`, `tcp`, `amqp`) and criticality metadata.
3. **Incidents & Telemetry:** `incidents`, `logs`, `metrics`, `traces` — raw + normalized incident payloads, verified RCA JSON reports, indexed telemetry time-series.
4. **Knowledge & Hybrid RAG:** `documents`, `document_chunks` — SHA-256 content deduplication (`content_hash` unique constraint), version tracking (`version`, `is_active`), and Qdrant point mapping (`qdrant_point_id`).
5. **Agentic Execution & MCP:** `agent_executions`, `tool_invocations` — latency, model version, token accounting, tool risk tier, and authorization verdicts.
6. **Remediation, HITL Approvals & Verification:** `remediation_plans`, `approval_requests`, `verification_runs` — canonical argument SHA-256 binding, single-use `nonce`, `idempotency_key`, HMAC-SHA256 signatures, TTL expiration, and before/after recovery deltas.
7. **Governance & Quality:** `audit_events` (SHA-256 hash-chained `prev_hash` -> `event_hash` append-only trail), `evaluation_runs` (persisted benchmark & evaluation metrics).

## Migration Verification
```bash
make migrate   # alembic upgrade head
make seed      # idempotent roles, 8 services, 10 edges
```
