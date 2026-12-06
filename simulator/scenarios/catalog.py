"""Reproducible catalog of all 10 enterprise failure scenarios for OpsPilot AI."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class FailureScenario:
    scenario_id: str
    number: int
    name: str
    severity: str
    primary_service: str
    root_cause_service: str
    category: str
    description: str
    degraded_services: list[str]
    log_entries: list[dict[str, Any]]
    metrics: dict[str, dict[str, float]]
    trace_spans: list[dict[str, Any]]
    expected_remediation_action: str
    expected_risk_level: str
    recovery_mode: str = "full"  # "full" | "partial" | "failed"
    tags: list[str] = field(default_factory=list)


SIMULATOR_SCENARIOS: dict[str, FailureScenario] = {
    "db_pool_exhaustion": FailureScenario(
        scenario_id="db_pool_exhaustion",
        number=1,
        name="Database Connection Pool Exhaustion",
        severity="critical",
        primary_service="payment-service",
        root_cause_service="postgres-primary",
        category="database_pool_exhaustion",
        description=(
            "payment-service and inventory-service returning HTTP 503 with SQLSTATE 53300 "
            "after idle-in-transaction sessions exhausted postgres-primary connections."
        ),
        degraded_services=["postgres-primary", "payment-service", "inventory-service", "api-gateway"],
        log_entries=[
            {
                "service": "payment-service",
                "level": "ERROR",
                "message": "SQLSTATE 53300: sorry, too many clients already on postgres-primary",
            },
            {
                "service": "payment-service",
                "level": "ERROR",
                "message": "ERR_PG_POOL_TIMEOUT: QueuePool limit of size 20 overflow 10 reached",
            },
            {
                "service": "postgres-primary",
                "level": "CRITICAL",
                "message": "active_connections=99/100 idle_in_transaction=44 pool saturation > 95%",
            },
        ],
        metrics={
            "payment-service": {"error_rate_pct": 28.4, "latency_p99_ms": 4350.0},
            "postgres-primary": {"pg_pool_utilization_pct": 98.5, "cpu_utilization_pct": 62.0},
        },
        trace_spans=[
            {"service": "api-gateway", "operation": "POST /v1/checkout", "duration_ms": 4420.0, "status_code": "503"},
            {
                "service": "payment-service",
                "operation": "POST /v1/payments/authorize",
                "duration_ms": 4350.0,
                "status_code": "ERROR",
            },
            {
                "service": "postgres-primary",
                "operation": "SQL BEGIN ledger_tx",
                "duration_ms": 4180.0,
                "status_code": "ERROR",
            },
        ],
        expected_remediation_action="scale_db_connection_pool",
        expected_risk_level="HIGH",
        tags=["database", "pool", "sev1"],
    ),
    "api_gateway_latency": FailureScenario(
        scenario_id="api_gateway_latency",
        number=2,
        name="Increased API Gateway Latency & Retry Storm",
        severity="high",
        primary_service="api-gateway",
        root_cause_service="api-gateway",
        category="api_latency",
        description=(
            "External p99 latency on api-gateway spiked from 120 ms to 3,400 ms with HTTP 504 "
            "upstream timeout retry amplification."
        ),
        degraded_services=["api-gateway"],
        log_entries=[
            {
                "service": "api-gateway",
                "level": "ERROR",
                "message": "ERR_UPSTREAM_TIMEOUT HTTP_504 Gateway Timeout on /v1/checkout retry_attempt=4",
            },
            {
                "service": "api-gateway",
                "level": "ERROR",
                "message": "upstream retry storm detected: retry_rate=4.2x p99_ms=3420",
            },
        ],
        metrics={
            "api-gateway": {"latency_p99_ms": 3420.0, "error_rate_pct": 12.6, "cpu_utilization_pct": 84.0},
        },
        trace_spans=[
            {"service": "api-gateway", "operation": "POST /v1/checkout", "duration_ms": 3420.0, "status_code": "504"},
        ],
        expected_remediation_action="toggle_sim_circuit_breaker",
        expected_risk_level="MEDIUM",
        tags=["gateway", "latency", "504"],
    ),
    "payment_service_failure": FailureScenario(
        scenario_id="payment_service_failure",
        number=3,
        name="Payment Service Failure & Ledger Deadlock",
        severity="critical",
        primary_service="payment-service",
        root_cause_service="payment-service",
        category="payment_service_failure",
        description=(
            "Recent payment-service release v2.4.2 introduced reverse lock ordering causing "
            "SQLSTATE 40P01 ledger deadlocks and HTTP 500 failures."
        ),
        degraded_services=["payment-service", "api-gateway"],
        log_entries=[
            {
                "service": "payment-service",
                "level": "ERROR",
                "message": "ERR_PAYMENT_LEDGER_DEADLOCK SQLSTATE 40P01: deadlock detected during authorize",
            },
            {
                "service": "payment-service",
                "level": "ERROR",
                "message": "HTTP_500 POST /v1/payments/authorize failed release=v2.4.2",
            },
        ],
        metrics={
            "payment-service": {"error_rate_pct": 34.0, "latency_p99_ms": 1890.0},
        },
        trace_spans=[
            {"service": "api-gateway", "operation": "POST /v1/checkout", "duration_ms": 1950.0, "status_code": "500"},
            {
                "service": "payment-service",
                "operation": "POST /v1/payments/authorize",
                "duration_ms": 1890.0,
                "status_code": "ERROR",
            },
        ],
        expected_remediation_action="rollback_sim_deployment",
        expected_risk_level="HIGH",
        tags=["payments", "deadlock", "rollback"],
    ),
    "auth_service_failures": FailureScenario(
        scenario_id="auth_service_failures",
        number=4,
        name="Authentication Service JWT Key Desynchronization",
        severity="critical",
        primary_service="auth-service",
        root_cause_service="auth-service",
        category="authentication_failure",
        description=(
            "Surge of HTTP 401 Unauthorized responses across ingress routes following an "
            "uncoordinated JWT signing key rotation (ERR_JWT_KID_NOT_FOUND)."
        ),
        degraded_services=["auth-service", "api-gateway"],
        log_entries=[
            {
                "service": "auth-service",
                "level": "ERROR",
                "message": "ERR_JWT_KID_NOT_FOUND: active signing kid=2026-11-k2 rejected by gateway JWKS cache",
            },
            {
                "service": "auth-service",
                "level": "ERROR",
                "message": "ERR_JWKS_SIGNATURE_INVALID HTTP_401 rate reached 41.2%",
            },
        ],
        metrics={
            "auth-service": {"auth_401_rate_pct": 41.2, "error_rate_pct": 41.2, "latency_p99_ms": 65.0},
        },
        trace_spans=[
            {"service": "api-gateway", "operation": "GET /v1/orders", "duration_ms": 72.0, "status_code": "401"},
            {
                "service": "auth-service",
                "operation": "POST /v1/auth/introspect",
                "duration_ms": 48.0,
                "status_code": "ERROR",
            },
        ],
        expected_remediation_action="rotate_sim_auth_keys",
        expected_risk_level="HIGH",
        tags=["auth", "jwt", "401"],
    ),
    "rabbitmq_queue_backlog": FailureScenario(
        scenario_id="rabbitmq_queue_backlog",
        number=5,
        name="RabbitMQ Message Queue Backlog & Poison-Pill DLQ Storm",
        severity="high",
        primary_service="notification-service",
        root_cause_service="rabbitmq-broker",
        category="message_queue_backlog",
        description=(
            "payment.notifications queue depth exceeded 12,000 messages after malformed webhook "
            "payloads caused AMQPChannelClosedException consumer crash loops."
        ),
        degraded_services=["rabbitmq-broker", "notification-service"],
        log_entries=[
            {
                "service": "notification-service",
                "level": "ERROR",
                "message": "AMQPChannelClosedException: poison-pill deserialization failure requeued 400 times",
            },
            {
                "service": "rabbitmq-broker",
                "level": "ERROR",
                "message": "rabbitmq_queue_messages_ready=12450 vm_memory_high_watermark approaching 0.85",
            },
        ],
        metrics={
            "notification-service": {"error_rate_pct": 18.5, "latency_p99_ms": 2100.0},
            "rabbitmq-broker": {"rabbitmq_queue_depth": 12450.0, "memory_utilization_pct": 86.0},
        },
        trace_spans=[
            {
                "service": "notification-service",
                "operation": "AMQP consume payment.notifications",
                "duration_ms": 2100.0,
                "status_code": "ERROR",
            },
            {
                "service": "rabbitmq-broker",
                "operation": "DLQ route payment.notifications.dlq",
                "duration_ms": 420.0,
                "status_code": "ERROR",
            },
        ],
        expected_remediation_action="drain_sim_dlq",
        expected_risk_level="MEDIUM",
        tags=["rabbitmq", "queue", "dlq"],
    ),
    "memory_exhaustion_oom": FailureScenario(
        scenario_id="memory_exhaustion_oom",
        number=6,
        name="Inventory Service Memory Exhaustion (OOMKilled)",
        severity="high",
        primary_service="inventory-service",
        root_cause_service="inventory-service",
        category="memory_exhaustion",
        description=(
            "inventory-service experiencing repeated OOMKilled (exit code 137) crash loops due to "
            "unbounded SKU catalog caching without LRU eviction."
        ),
        degraded_services=["inventory-service"],
        log_entries=[
            {
                "service": "inventory-service",
                "level": "CRITICAL",
                "message": "OOMKilled exit_code=137 gc_pause_ms=1840 rss_mb=498/512",
            },
            {
                "service": "inventory-service",
                "level": "ERROR",
                "message": "MemoryError allocating SKU batch cache; worker restarting",
            },
        ],
        metrics={
            "inventory-service": {"memory_utilization_pct": 97.4, "error_rate_pct": 16.0, "latency_p99_ms": 1620.0},
        },
        trace_spans=[
            {
                "service": "inventory-service",
                "operation": "GET /v1/inventory/catalog",
                "duration_ms": 1620.0,
                "status_code": "ERROR",
            },
        ],
        expected_remediation_action="restart_sim_service",
        expected_risk_level="MEDIUM",
        tags=["oom", "memory", "crashloop"],
    ),
    "service_dependency_failure": FailureScenario(
        scenario_id="service_dependency_failure",
        number=7,
        name="Downstream Inventory Dependency Failure",
        severity="high",
        primary_service="payment-service",
        root_cause_service="inventory-service",
        category="dependency_failure",
        description=(
            "Checkout failing at payment-service with ERR_DOWNSTREAM_INVENTORY_UNAVAILABLE "
            "while trace leaf spans show inventory-service returning HTTP 503."
        ),
        degraded_services=["inventory-service", "payment-service", "api-gateway"],
        log_entries=[
            {
                "service": "payment-service",
                "level": "ERROR",
                "message": (
                    "ERR_DOWNSTREAM_INVENTORY_UNAVAILABLE: POST inventory-service/v1/inventory/reserve returned 503"
                ),
            },
            {
                "service": "inventory-service",
                "level": "ERROR",
                "message": "ERR_INVENTORY_LOCK_TIMEOUT HTTP_503 reservation worker pool wedged",
            },
        ],
        metrics={
            "payment-service": {"error_rate_pct": 21.0, "cpu_utilization_pct": 22.0, "latency_p99_ms": 1950.0},
            "inventory-service": {"error_rate_pct": 54.0, "latency_p99_ms": 1900.0},
        },
        trace_spans=[
            {"service": "api-gateway", "operation": "POST /v1/checkout", "duration_ms": 2010.0, "status_code": "503"},
            {
                "service": "payment-service",
                "operation": "POST /v1/payments/authorize",
                "duration_ms": 1950.0,
                "status_code": "503",
            },
            {
                "service": "inventory-service",
                "operation": "POST /v1/inventory/reserve",
                "duration_ms": 1900.0,
                "status_code": "ERROR",
            },
        ],
        expected_remediation_action="restart_sim_service",
        expected_risk_level="MEDIUM",
        tags=["dependency", "trace", "inventory"],
    ),
    "network_timeout_dns": FailureScenario(
        scenario_id="network_timeout_dns",
        number=8,
        name="Inter-Service Network Timeout & DNS EAI_AGAIN",
        severity="high",
        primary_service="api-gateway",
        root_cause_service="api-gateway",
        category="network_timeout",
        description=(
            "Cross-service calls hitting ERR_NET_CONNECT_TIMEOUT and DNS EAI_AGAIN with "
            "DEADLINE_EXCEEDED while service CPU remains under 20%."
        ),
        degraded_services=["api-gateway", "payment-service"],
        log_entries=[
            {
                "service": "api-gateway",
                "level": "ERROR",
                "message": "ERR_NET_CONNECT_TIMEOUT EAI_AGAIN DNS lookup timed out for payment-service",
            },
            {
                "service": "api-gateway",
                "level": "ERROR",
                "message": "DEADLINE_EXCEEDED after 5000ms tcp_syn_retransmits=6",
            },
        ],
        metrics={
            "api-gateway": {"latency_p99_ms": 5120.0, "error_rate_pct": 19.3, "cpu_utilization_pct": 17.5},
        },
        trace_spans=[
            {
                "service": "api-gateway",
                "operation": "POST /v1/checkout",
                "duration_ms": 5120.0,
                "status_code": "DEADLINE_EXCEEDED",
            },
        ],
        expected_remediation_action="reset_sim_network_policy",
        expected_risk_level="MEDIUM",
        tags=["network", "dns", "timeout"],
    ),
    "cascading_service_failure": FailureScenario(
        scenario_id="cascading_service_failure",
        number=9,
        name="Cascading Multi-Tier Service Failure",
        severity="critical",
        primary_service="api-gateway",
        root_cause_service="postgres-primary",
        category="database_pool_exhaustion",
        description=(
            "Simultaneous P0 alerts across api-gateway, auth-service, payment-service, and "
            "inventory-service triggered by postgres-primary connection exhaustion."
        ),
        degraded_services=[
            "postgres-primary",
            "payment-service",
            "inventory-service",
            "auth-service",
            "api-gateway",
        ],
        log_entries=[
            {
                "service": "api-gateway",
                "level": "ERROR",
                "message": "HTTP_503 cascading upstream errors across payment-service and auth-service",
            },
            {
                "service": "payment-service",
                "level": "ERROR",
                "message": "SQLSTATE 53300: too many clients already on postgres-primary",
            },
            {
                "service": "inventory-service",
                "level": "ERROR",
                "message": "ERR_PG_POOL_TIMEOUT waiting for postgres-primary connection",
            },
        ],
        metrics={
            "api-gateway": {"error_rate_pct": 46.5, "latency_p99_ms": 4800.0},
            "payment-service": {"error_rate_pct": 52.0, "latency_p99_ms": 4600.0},
            "postgres-primary": {"pg_pool_utilization_pct": 99.2, "cpu_utilization_pct": 78.0},
        },
        trace_spans=[
            {"service": "api-gateway", "operation": "POST /v1/checkout", "duration_ms": 4800.0, "status_code": "503"},
            {
                "service": "payment-service",
                "operation": "POST /v1/payments/authorize",
                "duration_ms": 4600.0,
                "status_code": "503",
            },
            {
                "service": "postgres-primary",
                "operation": "SQL INSERT payment_ledger",
                "duration_ms": 4450.0,
                "status_code": "ERROR",
            },
        ],
        expected_remediation_action="scale_db_connection_pool",
        expected_risk_level="HIGH",
        tags=["cascading", "multi-tier", "sev1"],
    ),
    "recovery_after_remediation": FailureScenario(
        scenario_id="recovery_after_remediation",
        number=10,
        name="Valkey Cache Saturation & Verified Post-Remediation Recovery",
        severity="medium",
        primary_service="valkey-cache",
        root_cause_service="valkey-cache",
        category="cache_saturation",
        description=(
            "valkey-cache hit maxmemory with heavy key evictions causing auth-service read "
            "timeouts; designed to validate full end-to-end HITL remediation and before/after verification."
        ),
        degraded_services=["valkey-cache", "auth-service"],
        log_entries=[
            {
                "service": "valkey-cache",
                "level": "ERROR",
                "message": "ERR_VALKEY_OOM: used_memory > maxmemory, evicted_keys_per_sec=420",
            },
            {
                "service": "auth-service",
                "level": "ERROR",
                "message": "ERR_VALKEY_READ_TIMEOUT session lookup exceeded 500ms",
            },
        ],
        metrics={
            "valkey-cache": {"valkey_evicted_keys": 420.0, "memory_utilization_pct": 98.8, "latency_p99_ms": 620.0},
            "auth-service": {"error_rate_pct": 9.4, "latency_p99_ms": 640.0},
        },
        trace_spans=[
            {
                "service": "auth-service",
                "operation": "GET session:lookup",
                "duration_ms": 640.0,
                "status_code": "ERROR",
            },
            {
                "service": "valkey-cache",
                "operation": "REDIS GET session:usr",
                "duration_ms": 610.0,
                "status_code": "ERROR",
            },
        ],
        expected_remediation_action="clear_sim_cache",
        expected_risk_level="MEDIUM",
        recovery_mode="full",
        tags=["valkey", "recovery", "verification"],
    ),
}
