# Runbook: Inter-Service Network Partition, Packet Loss, and DNS Timeout

## Service Scope
`api-gateway`, `payment-service`, `inventory-service`, `auth-service`, `notification-service`

## Symptoms and Detection
- Multiple unrelated services emit `ERR_NET_CONNECT_TIMEOUT`, `EAI_AGAIN` (DNS resolution timeout), or TCP SYN retransmissions.
- Traces show long gaps between parent span send timestamp and child span receive timestamp with `DEADLINE_EXCEEDED`.
- Service CPU and memory remain low (< 25%) while request latency spikes above 5,000 ms.

## Diagnostic Checks
1. Compare local service CPU/memory vs network latency: healthy CPU + high client-side connect timeout strongly points to network/DNS impairment rather than application saturation.
2. Check if packet loss or artificial network delay fault is active in the simulator environment.
3. Rule out TLS handshake expiration (`ERR_TLS_CERT_EXPIRED`).

## Safe Remediation Procedure (Risk: MEDIUM / HIGH)
1. Execute approved `reroute_gateway_traffic` or `toggle_sim_circuit_breaker` to shed failing network paths and prevent connection pile-up.
2. Execute approved `reset_sim_network_policy` (simulator action) to clear injected latency/packet-loss rules.

## Verification Criteria
- Inter-service TCP connect latency returns below 5 ms.
- `DEADLINE_EXCEEDED` and `EAI_AGAIN` log counts drop to zero.
