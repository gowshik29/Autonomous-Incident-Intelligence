# Runbook: Valkey Cache Saturation, Evictions, and Session Store Latency

## Service Scope
`valkey-cache`, `auth-service`, `api-gateway`

## Symptoms and Detection
- `valkey_evicted_keys_total` spiking rapidly alongside `valkey_used_memory / valkey_maxmemory > 0.98`.
- `auth-service` logs `ERR_VALKEY_OOM: OOM command not allowed when used memory > 'maxmemory'` or `ERR_VALKEY_READ_TIMEOUT`.
- Cache hit ratio plunges below 40%, causing downstream read amplification against `postgres-primary`.

## Diagnostic Verification
1. Inspect `valkey_memory_fragmentation_ratio` and keyspace TTL distributions.
2. Identify hot keys or missing TTLs on session/rate-limit namespaces (`opspilot:rl:*`, `session:*`).
3. Confirm whether `postgres-primary` CPU/connections are rising secondary to cache misses.

## Safe Remediation Procedure (Risk: MEDIUM)
1. Execute approved `clear_sim_cache` targeting expired or non-critical cache prefixes (never flush active rate-limit locks blindly unless coordinated).
2. Verify eviction policy is set to `allkeys-lru` rather than `noeviction` for ephemeral caches.
3. Restart `valkey-cache` only if memory fragmentation exceeds 2.5x and traffic shedding is enabled.

## Verification Criteria
- `valkey_used_memory_ratio < 0.75`.
- Cache hit ratio recovers above 85% and `auth-service` p99 latency drops under 80 ms.
