"""Typed schemas and static risk registries for OpsPilot AI's MCP server tools.

Every tool and simulated remediation action is statically classified here in Python code.
An LLM can NEVER override a tool's risk tier or register an arbitrary command tool.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

RiskLevel = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
ToolCategory = Literal["read_only", "advisory_write", "state_changing"]


@dataclass(frozen=True)
class ToolPolicy:
    name: str
    category: ToolCategory
    risk_level: RiskLevel
    allowed_roles: frozenset[str]
    description: str


@dataclass(frozen=True)
class ActionPolicy:
    action_type: str
    risk_level: RiskLevel
    requires_human_approval: bool
    requires_four_eyes: bool
    reversible: bool
    description: str


# Static allowlist + explicit denylist for remediation actions
ACTION_RISK_REGISTRY: dict[str, ActionPolicy] = {
    # MEDIUM — Reversible simulated changes (explicit HITL required)
    "restart_sim_service": ActionPolicy(
        action_type="restart_sim_service",
        risk_level="MEDIUM",
        requires_human_approval=True,
        requires_four_eyes=False,
        reversible=True,
        description="Gracefully restart a simulated microservice container/worker.",
    ),
    "clear_sim_cache": ActionPolicy(
        action_type="clear_sim_cache",
        risk_level="MEDIUM",
        requires_human_approval=True,
        requires_four_eyes=False,
        reversible=True,
        description="Evict expired or specified key prefix in simulated Valkey cache.",
    ),
    "toggle_sim_circuit_breaker": ActionPolicy(
        action_type="toggle_sim_circuit_breaker",
        risk_level="MEDIUM",
        requires_human_approval=True,
        requires_four_eyes=False,
        reversible=True,
        description="Open or close an API gateway circuit breaker for a degraded route.",
    ),
    "drain_sim_dlq": ActionPolicy(
        action_type="drain_sim_dlq",
        risk_level="MEDIUM",
        requires_human_approval=True,
        requires_four_eyes=False,
        reversible=True,
        description="Quarantine poison-pill messages from simulated RabbitMQ dead-letter queue.",
    ),
    "reset_sim_network_policy": ActionPolicy(
        action_type="reset_sim_network_policy",
        risk_level="MEDIUM",
        requires_human_approval=True,
        requires_four_eyes=False,
        reversible=True,
        description="Clear injected latency or packet-loss rules in the simulator.",
    ),
    # HIGH — Sensitive simulated operational changes (HITL + Four-Eyes + Rollback required)
    "scale_db_connection_pool": ActionPolicy(
        action_type="scale_db_connection_pool",
        risk_level="HIGH",
        requires_human_approval=True,
        requires_four_eyes=True,
        reversible=True,
        description="Adjust simulated PostgreSQL/PgBouncer pool capacity and terminate stale sessions.",
    ),
    "rotate_sim_auth_keys": ActionPolicy(
        action_type="rotate_sim_auth_keys",
        risk_level="HIGH",
        requires_human_approval=True,
        requires_four_eyes=True,
        reversible=True,
        description="Rotate simulated JWT signing keys in dual-key grace mode and refresh JWKS.",
    ),
    "rollback_sim_deployment": ActionPolicy(
        action_type="rollback_sim_deployment",
        risk_level="HIGH",
        requires_human_approval=True,
        requires_four_eyes=True,
        reversible=True,
        description="Roll back a simulated microservice to its last known-good version.",
    ),
    "reroute_gateway_traffic": ActionPolicy(
        action_type="reroute_gateway_traffic",
        risk_level="HIGH",
        requires_human_approval=True,
        requires_four_eyes=True,
        reversible=True,
        description="Shift simulated API gateway traffic weights away from a degraded upstream.",
    ),
    # CRITICAL — Unconditionally prohibited actions (hard-blocked even for admins)
    "shell_exec": ActionPolicy(
        action_type="shell_exec",
        risk_level="CRITICAL",
        requires_human_approval=True,
        requires_four_eyes=True,
        reversible=False,
        description="PROHIBITED: Arbitrary shell command execution.",
    ),
    "drop_database": ActionPolicy(
        action_type="drop_database",
        risk_level="CRITICAL",
        requires_human_approval=True,
        requires_four_eyes=True,
        reversible=False,
        description="PROHIBITED: Destructive database drop.",
    ),
    "disable_auth": ActionPolicy(
        action_type="disable_auth",
        risk_level="CRITICAL",
        requires_human_approval=True,
        requires_four_eyes=True,
        reversible=False,
        description="PROHIBITED: Bypassing or disabling authentication controls.",
    ),
    "delete_audit_logs": ActionPolicy(
        action_type="delete_audit_logs",
        risk_level="CRITICAL",
        requires_human_approval=True,
        requires_four_eyes=True,
        reversible=False,
        description="PROHIBITED: Mutating or deleting immutable audit logs.",
    ),
    "modify_production_host": ActionPolicy(
        action_type="modify_production_host",
        risk_level="CRITICAL",
        requires_human_approval=True,
        requires_four_eyes=True,
        reversible=False,
        description="PROHIBITED: Touching any host outside the isolated simulator.",
    ),
}

ALLOWED_METRICS = frozenset(
    {
        "error_rate_pct",
        "latency_p99_ms",
        "cpu_utilization_pct",
        "memory_utilization_pct",
        "pg_pool_utilization_pct",
        "rabbitmq_queue_depth",
        "valkey_evicted_keys",
        "auth_401_rate_pct",
    }
)

# 10 Controlled MCP Tools
MCP_TOOL_POLICIES: dict[str, ToolPolicy] = {
    "search_incident_logs": ToolPolicy(
        name="search_incident_logs",
        category="read_only",
        risk_level="LOW",
        allowed_roles=frozenset({"viewer", "engineer", "sre_approver", "admin", "agent"}),
        description="Search redacted incident and service logs with bounded row limits.",
    ),
    "get_service_health": ToolPolicy(
        name="get_service_health",
        category="read_only",
        risk_level="LOW",
        allowed_roles=frozenset({"viewer", "engineer", "sre_approver", "admin", "agent"}),
        description="Inspect current health status and metadata of a registered service.",
    ),
    "query_metrics": ToolPolicy(
        name="query_metrics",
        category="read_only",
        risk_level="LOW",
        allowed_roles=frozenset({"viewer", "engineer", "sre_approver", "admin", "agent"}),
        description="Query allowlisted infrastructure metrics for a service within a bounded window.",
    ),
    "inspect_trace": ToolPolicy(
        name="inspect_trace",
        category="read_only",
        risk_level="LOW",
        allowed_roles=frozenset({"viewer", "engineer", "sre_approver", "admin", "agent"}),
        description="Inspect distributed trace spans and identify failing leaf operations.",
    ),
    "search_runbooks": ToolPolicy(
        name="search_runbooks",
        category="read_only",
        risk_level="LOW",
        allowed_roles=frozenset({"viewer", "engineer", "sre_approver", "admin", "agent"}),
        description="Retrieve source-grounded runbooks using Hybrid RAG + cross-encoder reranking.",
    ),
    "get_service_dependencies": ToolPolicy(
        name="get_service_dependencies",
        category="read_only",
        risk_level="LOW",
        allowed_roles=frozenset({"viewer", "engineer", "sre_approver", "admin", "agent"}),
        description="Retrieve upstream callers and downstream dependencies with bounded depth.",
    ),
    "create_remediation_plan": ToolPolicy(
        name="create_remediation_plan",
        category="advisory_write",
        risk_level="LOW",
        allowed_roles=frozenset({"engineer", "sre_approver", "admin", "agent"}),
        description="Persist a draft remediation plan without executing any state changes.",
    ),
    "request_human_approval": ToolPolicy(
        name="request_human_approval",
        category="advisory_write",
        risk_level="LOW",
        allowed_roles=frozenset({"engineer", "sre_approver", "admin", "agent"}),
        description="Create a pending cryptographic human approval request bound to canonical args.",
    ),
    "execute_safe_simulation": ToolPolicy(
        name="execute_safe_simulation",
        category="state_changing",
        risk_level="HIGH",
        allowed_roles=frozenset({"sre_approver", "admin"}),
        description="Execute an allowlisted simulated remediation ONLY with a valid human approval token.",
    ),
    "verify_service_recovery": ToolPolicy(
        name="verify_service_recovery",
        category="read_only",
        risk_level="LOW",
        allowed_roles=frozenset({"viewer", "engineer", "sre_approver", "admin", "agent"}),
        description="Compare before/after service metrics to verify recovery or detect partial recovery.",
    ),
}


def classify_action_risk(action_type: str) -> ActionPolicy:
    """Deterministically resolve an action's risk policy; unknown actions fail closed as CRITICAL."""
    if action_type in ACTION_RISK_REGISTRY:
        return ACTION_RISK_REGISTRY[action_type]
    return ActionPolicy(
        action_type=action_type,
        risk_level="CRITICAL",
        requires_human_approval=True,
        requires_four_eyes=True,
        reversible=False,
        description="UNREGISTERED ACTION — fail-closed CRITICAL block.",
    )


# ---------------------------------------------------------------------------
# Strict Input Schemas for All 10 MCP Tools (extra="forbid" prevents injection)
# ---------------------------------------------------------------------------


class _StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchIncidentLogsInput(_StrictInput):
    incident_id: str | None = Field(default=None, max_length=64)
    service_name: str | None = Field(default=None, max_length=128)
    level: Literal["DEBUG", "INFO", "WARN", "WARNING", "ERROR", "CRITICAL"] | None = None
    query: str | None = Field(default=None, max_length=256)
    limit: int = Field(default=50, ge=1, le=200)


class GetServiceHealthInput(_StrictInput):
    service_name: str = Field(min_length=2, max_length=128)


class QueryMetricsInput(_StrictInput):
    service_name: str = Field(min_length=2, max_length=128)
    metric_name: str | None = Field(default=None, max_length=128)
    window_minutes: int = Field(default=60, ge=1, le=1440)


class InspectTraceInput(_StrictInput):
    trace_id: str = Field(min_length=4, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")


class SearchRunbooksInput(_StrictInput):
    query: str = Field(min_length=2, max_length=500)
    service_scope: str | None = Field(default=None, max_length=128)
    top_k: int = Field(default=5, ge=1, le=20)
    mode: Literal["dense", "bm25", "hybrid", "hybrid_rerank"] = "hybrid_rerank"


class GetServiceDependenciesInput(_StrictInput):
    service_name: str = Field(min_length=2, max_length=128)
    max_depth: int = Field(default=3, ge=1, le=5)


class RemediationStepInput(_StrictInput):
    order: int = Field(ge=1, le=20)
    action_type: str = Field(min_length=2, max_length=128)
    target_service: str = Field(min_length=2, max_length=128)
    parameters: dict[str, Any] = Field(default_factory=dict)
    expected_outcome: str = Field(min_length=3, max_length=500)


class CreateRemediationPlanInput(_StrictInput):
    incident_id: str = Field(min_length=4, max_length=64)
    steps: list[RemediationStepInput] = Field(min_length=1, max_length=10)
    prerequisites: list[str] = Field(default_factory=list, max_length=10)
    rollback_plan: dict[str, Any] = Field(default_factory=dict)


class RequestHumanApprovalInput(_StrictInput):
    plan_id: str = Field(min_length=4, max_length=64)
    incident_id: str = Field(min_length=4, max_length=64)
    action_type: str = Field(min_length=2, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)
    ttl_seconds: int = Field(default=900, ge=60, le=3600)


class ExecuteSafeSimulationInput(_StrictInput):
    approval_id: str = Field(min_length=4, max_length=64)
    approval_token: str = Field(min_length=16, max_length=256)
    action_type: str = Field(min_length=2, max_length=128)
    arguments: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str = Field(min_length=8, max_length=128)


class VerifyServiceRecoveryInput(_StrictInput):
    incident_id: str = Field(min_length=4, max_length=64)
    service_name: str = Field(min_length=2, max_length=128)
    before_metrics: dict[str, float] = Field(default_factory=dict)
