# Runbook: PostgreSQL Primary Connection Pool Exhaustion

## Service Scope
`postgres-primary`, `payment-service`, `inventory-service`, `auth-service`

## Symptoms and Detection
- Elevated `HTTP_503` responses from `payment-service` and `inventory-service`.
- Application logs contain `SQLSTATE 53300: sorry, too many clients already` or `ERR_PG_POOL_TIMEOUT: QueuePool limit of size 20 overflow 10 reached`.
- Prometheus metric `pg_stat_activity_count / pg_settings_max_connections > 0.92` sustained for > 60 seconds.
- Active idle-in-transaction sessions spiking while query latency p99 exceeds 4,000 ms.

## Root Cause Verification
1. Inspect `pg_stat_activity` counts grouped by `application_name` and `state`.
2. Check if long-running `idle in transaction` queries from `payment-service` are holding connections open due to leaked transactions or upstream gateway timeouts.
3. Verify `valkey-cache` health to rule out cache-miss stampede multiplying DB read concurrency.

## Safe Remediation Procedure (Risk: HIGH)
1. **Prerequisite:** Confirm `postgres-primary` CPU utilization is < 85% and available RAM > 20% before increasing connection limits.
2. Execute controlled simulator action `scale_db_connection_pool` to expand `payment-service` PgBouncer pool or terminate orphaned `idle in transaction` sessions older than 120 seconds.
3. Enable connection pool shedding on non-critical batch jobs.
4. **Never** run `DROP DATABASE` or restart `postgres-primary` without failover verification.

## Rollback Plan
If `postgres-primary` memory exceeds 90% after pool expansion, immediately revert pool size to baseline (`max_pool_size=20`) via `rollback_pool_config` and enable read-only degradation mode on `inventory-service`.

## Verification Criteria
- `pg_pool_utilization < 0.70` within 120 seconds.
- `payment-service` error rate drops below 0.5% and p99 latency returns below 250 ms.
