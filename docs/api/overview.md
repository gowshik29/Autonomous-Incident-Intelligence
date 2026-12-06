# OpsPilot AI — REST API v1 Reference Overview

Interactive OpenAPI 3.1 documentation is automatically served at `/docs` (Swagger UI) and `/redoc`.

## System & Observability Endpoints
- `GET /health` — Liveness probe returning version and `demo_mode` flag.
- `GET /ready` — Readiness probe verifying live database connectivity.
- `GET /metrics` — Prometheus metrics scrape endpoint (`opspilot_http_requests_total`, `opspilot_llm_calls_total`, `opspilot_retrieval_duration_seconds`).

## Authentication & RBAC (`/api/v1`)
- `POST /api/v1/auth/token` — OAuth2 password grant issuing access + refresh JWT pair.
- `POST /api/v1/auth/refresh` — Exchanges a valid refresh token for a new token pair.
- `GET /api/v1/auth/me` — Returns active authenticated user profile and DB-verified roles.
- `POST /api/v1/users` — Admin-only user creation with role assignment.
- `GET /api/v1/users` — Admin-only paginated user list.
- `PATCH /api/v1/users/{user_id}/roles` — Admin-only RBAC role updates (audit-logged).

## Incidents, Topology & Audit (`/api/v1`)
- `GET /api/v1/incidents` — Paginated incident listing with `status`, `severity`, `service` filters.
- `POST /api/v1/incidents` — Create incident (`engineer`, `sre_approver`, `admin`).
- `GET /api/v1/incidents/{incident_id}` — Fetch single incident details & RCA report.
- `PATCH /api/v1/incidents/{incident_id}` — Update incident classification/status.
- `GET /api/v1/services` & `GET /api/v1/services/topology` — Service registry and directed dependency graph.
- `GET /api/v1/audit` & `GET /api/v1/audit/verify` — Hash-chained audit log listing and cryptographic integrity verification.

## Knowledge Ingestion, Hybrid RAG & Models (`/api/v1`)
- `POST /api/v1/documents/ingest` — Ingest Markdown, PDF, JSON, CSV, or logs with SHA-256 deduplication and version tracking.
- `GET /api/v1/documents` — Paginated document catalog with `service_scope` and `active_only` filters.
- `POST /api/v1/retrieval/search` — Hybrid RAG query supporting `dense`, `bm25`, `hybrid`, and `hybrid_rerank` modes, metadata filters, and context-window token budgeting.
- `GET /api/v1/llm/models` — List license-audited open-weight local LLM profiles.
