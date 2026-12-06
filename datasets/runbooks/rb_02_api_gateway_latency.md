# Runbook: API Gateway Latency Spike and Upstream Timeout Cascade

## Service Scope
`api-gateway`, `auth-service`, `payment-service`, `inventory-service`

## Symptoms and Detection
- External p99 latency on `api-gateway` exceeds SLO threshold (150 ms -> > 2,500 ms).
- Ingress logs show `ERR_UPSTREAM_TIMEOUT` and `HTTP_504 Gateway Timeout` on `/v1/checkout` and `/v1/orders`.
- Distributed traces show `api-gateway` span waiting 3,000 ms on downstream `payment-service` or `auth-service` spans with repeated retry storms.

## Diagnostic Triage
1. Inspect trace waterfalls via `inspect_trace` to distinguish gateway-local saturation (TLS/worker exhaustion) from slow downstream dependency stalls.
2. Check `api_gateway_retry_rate`: aggressive client retries amplify downstream saturation 3x-5x.
3. Verify downstream service health for `auth-service`, `payment-service`, and `inventory-service`.

## Safe Remediation Procedure (Risk: MEDIUM)
1. **Prerequisite:** Identify the failing downstream dependency before adjusting gateway routing.
2. Execute `toggle_sim_circuit_breaker` on `api-gateway` for the degraded upstream route to halt retry amplification and return fast fallback responses.
3. Lower gateway upstream timeout from 10s to 2s and cap retries to 1 attempt with jitter.

## Rollback Plan
Disable circuit breaker override once downstream p99 latency remains below SLO for 3 consecutive minutes.

## Verification Criteria
- `api-gateway` p99 latency drops below 200 ms for unaffected routes.
- `HTTP_504` rate falls below 0.2%.
