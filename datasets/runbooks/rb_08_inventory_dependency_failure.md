# Runbook: Inventory Service Dependency Failure and Reservation Timeouts

## Service Scope
`inventory-service`, `payment-service`, `api-gateway`, `postgres-primary`

## Symptoms and Detection
- `inventory-service` returns `HTTP_503` or `ERR_INVENTORY_LOCK_TIMEOUT` on `/v1/inventory/reserve`.
- Upstream `payment-service` fails checkout transactions with `ERR_DOWNSTREAM_INVENTORY_UNAVAILABLE` even though `payment-service` itself has healthy CPU and DB connections.
- Distributed traces show `api-gateway -> payment-service -> inventory-service` failing at the leaf `inventory-service` span.

## Root Cause Distinction
Do NOT misdiagnose this as a `payment-service` bug merely because `api-gateway` alerts fired on `/v1/checkout`. Check trace span status codes to verify whether `payment-service` is a victim of `inventory-service` unavailability.

## Safe Remediation Procedure (Risk: MEDIUM)
1. Confirm `inventory-service` health endpoint (`/health`) and recent error logs.
2. Execute approved `restart_sim_service` for `inventory-service` if workers are deadlocked, or `toggle_sim_circuit_breaker` on `payment-service -> inventory-service` with asynchronous backorder fallback.
3. If `inventory-service` fails due to `postgres-primary` table locks, follow `rb_01_postgres_pool_exhaustion.md` instead.

## Verification Criteria
- `/v1/inventory/reserve` p99 latency < 120 ms and error rate < 0.5%.
- `payment-service` downstream error rate returns to 0%.
