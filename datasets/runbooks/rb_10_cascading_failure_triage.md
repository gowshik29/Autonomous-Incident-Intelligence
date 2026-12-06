# Runbook: Cascading Multi-Service Failure Triage and Blast-Radius Containment

## Service Scope
`platform`, `api-gateway`, `auth-service`, `payment-service`, `inventory-service`, `postgres-primary`, `valkey-cache`, `rabbitmq-broker`

## Symptoms and Detection
- Simultaneous P0/P1 alerts firing across 3 or more tiers (`api-gateway`, `payment-service`, `auth-service`, `inventory-service`).
- Error budgets burning across ingress routes while individual service dashboards show conflicting symptoms (timeouts, 503s, pool exhaustion, and queue growth).

## Triage Methodology (Root vs. Symptom Separation)
1. **Follow the Dependency Graph Downward:** Always traverse `get_service_dependencies` toward leaf datastores (`postgres-primary`, `valkey-cache`, `rabbitmq-broker`). Shared infrastructure failures masquerade as simultaneous application outages.
2. **Timestamp Ordering:** Identify the earliest anomalous metric inflection or `ERROR` log cluster—upstream symptoms lag downstream root causes by 5–45 seconds.
3. **Contain Retry Storms First:** Before restarting downstream datastores, engage `toggle_sim_circuit_breaker` at `api-gateway` so recovery is not immediately crushed by queued retries.

## Safe Containment Order
1. Stabilize ingress with circuit breaking (`MEDIUM` risk, requires approval).
2. Remediate the deepest failing dependency first (`postgres-primary` or `valkey-cache`, `HIGH` risk, requires approval + four-eyes).
3. Verify leaf recovery before lifting gateway circuit breakers and draining `rabbitmq-broker` backlogs.
