# Runbook: Authentication Service Token Validation Failures

## Service Scope
`auth-service`, `valkey-cache`, `api-gateway`, `postgres-primary`

## Symptoms and Detection
- Sudden surge of `HTTP_401 Unauthorized` across all authenticated routes through `api-gateway`.
- `auth-service` logs report `ERR_JWT_KID_NOT_FOUND`, `ERR_JWKS_SIGNATURE_INVALID`, or `ERR_VALKEY_SESSION_TIMEOUT`.
- Metrics show `auth_token_validation_failure_rate > 15%` while `auth_login_requests` remain normal.

## Root Cause Patterns
1. **Desynchronized Signing Key Rotation:** `auth-service` rotated JWT signing keys (`kid`) before `api-gateway` JWKS cache refreshed, rejecting newly minted tokens.
2. **Valkey Session Store Unreachable / Evicting Keys:** `valkey-cache` hit `maxmemory` and evicted active revocation/session entries (`ERR_VALKEY_OOM`).
3. **Clock Skew:** NTP drift > 60s causing `nbf`/`iat` token rejections.

## Safe Remediation Procedure (Risk: HIGH for key rotation, MEDIUM for cache flush)
1. Inspect `auth-service` logs to distinguish `ERR_JWT_KID_NOT_FOUND` from `ERR_VALKEY_SESSION_TIMEOUT`.
2. For key desync: execute approved `rotate_sim_auth_keys` in dual-key grace mode (accepting both previous and current `kid` for 30 minutes) and refresh `api-gateway` JWKS cache.
3. For Valkey memory pressure: execute approved `clear_sim_cache` on expired session prefixes only—never disable authentication!

## Security Guardrail (CRITICAL)
Disabling JWT verification or bypassing `auth-service` on `api-gateway` is strictly **PROHIBITED (CRITICAL)** under all outage conditions.

## Verification Criteria
- `HTTP_401` error ratio returns to baseline (< 1.0%).
- `api-gateway` JWKS cache version matches `auth-service` active `kid`.
