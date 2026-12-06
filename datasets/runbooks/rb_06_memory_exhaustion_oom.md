# Runbook: Container Memory Exhaustion and OOMKilled Crash Loops

## Service Scope
`inventory-service`, `payment-service`, `notification-service`, `valkey-cache`

## Symptoms and Detection
- Container restart counter climbs rapidly with exit code `137` and kernel event `OOMKilled`.
- Prometheus `container_memory_working_set_bytes / container_spec_memory_limit_bytes > 0.95` showing classic sawtooth memory leak pattern.
- Application logs emit `MemoryError` or GC pause warnings (`gc_pause_ms > 1200`) immediately prior to abrupt termination.
- Dependent callers (`api-gateway`, `payment-service`) observe `ERR_CONN_RESET` and transient `HTTP_502`.

## Root Cause Patterns
1. Unbounded in-process cache growth (e.g., SKU catalog cache without TTL/LRU eviction in `inventory-service`).
2. Large unstreamed payload buffering during batch report generation.
3. Memory leak introduced by a recent deployment.

## Safe Remediation Procedure (Risk: MEDIUM / HIGH)
1. Capture heap/RSS trend metrics before restarting so forensic evidence is preserved.
2. For immediate mitigation: execute approved `restart_sim_service` with clean cache reset (`clear_sim_cache`) to restore healthy memory headroom.
3. If memory climbs > 80% again within 5 minutes of restart, request `HIGH`-risk approval for `rollback_sim_deployment` to the prior stable image tag.

## Verification Criteria
- Zero container restarts over 10 minutes.
- Memory utilization stabilizes below 65% of container limit without monotonic upward slope.
