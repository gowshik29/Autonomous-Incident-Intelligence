# Runbook: Payment Service Failure and Ledger Deadlock

## Service Scope
`payment-service`, `postgres-primary`, `inventory-service`, `rabbitmq-broker`

## Symptoms and Detection
- `payment-service` returns `HTTP_500` or `HTTP_502` on `/v1/payments/authorize`.
- Logs report `ERR_PAYMENT_LEDGER_DEADLOCK`, `SQLSTATE 40P01: deadlock detected`, or `ERR_PAYMENT_PROVIDER_CIRCUIT_OPEN`.
- Checkout conversion drops sharply while `api-gateway` logs 5xx errors on `/v1/checkout`.

## Root Cause Patterns
1. **Bad Deployment Rollout:** Recent release introduced unindexed ledger lock ordering or incompatible JSON schema with `inventory-service`.
2. **Downstream PostgreSQL Lock Contention:** Concurrent settlement jobs colliding with real-time authorization rows.
3. **External Processor Timeout:** Simulated card acquirer latency exceeding 5s causing worker starvation.

## Safe Remediation Procedure (Risk: HIGH for rollback, MEDIUM for restart)
1. Check deployment history metadata on `payment-service` for changes within the last 60 minutes.
2. If failure correlates with a recent release, request human approval for `rollback_sim_deployment` targeting the last known-good version.
3. If failure is caused by wedged workers after a transient deadlock, request approval for `restart_sim_service` on `payment-service` with graceful drain.

## Rollback Plan
If rolling back introduces schema incompatibility, pause checkout writes and route `payment-service` to maintenance mode while SREs inspect migration state.

## Verification Criteria
- `/v1/payments/authorize` success rate > 99.5%.
- Zero `SQLSTATE 40P01` errors over a 2-minute observation window.
