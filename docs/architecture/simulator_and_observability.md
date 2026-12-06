# OpsPilot AI — Simulated Enterprise Environment & Observability

## Isolated Microservices Sandbox
All simulated services run inside the isolated `opspilot-sim` Docker network with strict resource limits (`128M` per service):
- `sim-api-gateway` (`:8080`)
- `sim-auth-service` (`:8081`)
- `sim-payment-service` (`:8082`)
- `sim-inventory-service` (`:8083`)
- `sim-notification-service` (`:8084`)
- Supporting infrastructure: `postgres:16-alpine`, `valkey:8.1-alpine`, `rabbitmq:3.13-management-alpine`, `qdrant:v1.12.5`.

## 10 Reproducible Failure Scenarios (`simulator/scenarios/catalog.py`)
1. `db_pool_exhaustion` — PostgreSQL connection exhaustion (`SQLSTATE 53300`)
2. `api_gateway_latency` — API gateway latency spike & retry storm (`HTTP_504`)
3. `payment_service_failure` — Payment ledger deadlock (`SQLSTATE 40P01`, bad release)
4. `auth_service_failures` — JWT signing key desync (`ERR_JWT_KID_NOT_FOUND`, `HTTP_401`)
5. `rabbitmq_queue_backlog` — Queue depth > 12k & poison-pill DLQ loop
6. `memory_exhaustion_oom` — `OOMKilled` exit code 137 crash loop on `inventory-service`
7. `service_dependency_failure` — Downstream `inventory-service` 503 cascading into `payment-service`
8. `network_timeout_dns` — `ERR_NET_CONNECT_TIMEOUT` / DNS `EAI_AGAIN` with low service CPU
9. `cascading_service_failure` — Multi-tier P0 cascade originating from `postgres-primary`
10. `recovery_after_remediation` — Valkey OOM eviction storm with end-to-end HITL remediation and before/after verification

## Open-Source Observability Stack
- **OpenTelemetry (`opentelemetry-api`, Apache 2.0):** Span instrumentation across API, orchestration, and simulator triggers.
- **Prometheus (`prom/prometheus:v3.2.1`, Apache 2.0):** Scrapes `/metrics` on `backend:8000` and all 5 simulated microservices every 10s.
- **Grafana OSS (`grafana/grafana-oss:11.5.2`, AGPLv3):** Auto-provisions Prometheus datasource and `OpsPilot AI — Agentic SRE & Simulated Infrastructure Overview` dashboard at `http://localhost:3001`.
