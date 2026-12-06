# Enterprise Microservices Architecture & SLO Reference

## Topology Overview
OpsPilot AI monitors an 8-component simulated e-commerce platform structured in four tiers:
- **Edge Tier:** `api-gateway` (port 8080, p99 SLO 150 ms) handles external TLS termination, rate limiting, and routing to `auth-service`, `payment-service`, and `inventory-service`.
- **Core Application Tier:** `auth-service` (port 8081, p99 SLO 80 ms) validates JWTs using `valkey-cache` and `postgres-primary`; `payment-service` (port 8082, p99 SLO 250 ms) coordinates ledger writes on `postgres-primary`, stock holds on `inventory-service`, and async receipts on `rabbitmq-broker`; `inventory-service` (port 8083, p99 SLO 120 ms) owns SKU locks on `postgres-primary`.
- **Async Worker Tier:** `notification-service` (port 8084, p99 SLO 500 ms) consumes `payment.notifications` from `rabbitmq-broker` and dispatches webhooks.
- **Data & Messaging Tier:** `postgres-primary` (max 100 connections), `valkey-cache` (96 MB LRU cache), and `rabbitmq-broker` (AMQP 0-9-1 with DLQ).

## Failure Propagation Map
- A `postgres-primary` connection pool outage directly impacts `payment-service`, `inventory-service`, and `auth-service`, cascading to `api-gateway` HTTP 503/504 responses.
- A `valkey-cache` eviction storm degrades `auth-service` latency and triggers authentication failures across every authenticated `api-gateway` endpoint.
- A `rabbitmq-broker` consumer stall isolates to `notification-service` initially, but if `vm_memory_high_watermark` trips, publisher confirms block `payment-service`.
