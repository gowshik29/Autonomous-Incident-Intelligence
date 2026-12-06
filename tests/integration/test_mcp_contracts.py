"""Contract tests for OpsPilot AI's 10-tool MCP server and governed MCPToolGateway."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models import Incident, LogEntry, MetricPoint, Service, TraceSpan
from backend.mcp.gateway import CallerContext, MCPToolError, MCPToolGateway
from backend.mcp.schemas import MCP_TOOL_POLICIES, classify_action_risk
from backend.mcp.server import create_mcp_server
from backend.retrieval.runtime import build_retriever


async def test_mcp_server_registers_exact_10_tools_and_no_shell_tools() -> None:
    server = create_mcp_server()
    tools = await server.list_tools()
    tool_names = {t.name for t in tools}

    assert tool_names == set(MCP_TOOL_POLICIES.keys())
    assert len(tool_names) == 10
    for forbidden in ("run_shell", "exec_command", "bash", "sql_query", "shell_exec"):
        assert forbidden not in tool_names


async def test_mcp_gateway_contracts_validation_and_guardrails(
    db_session: AsyncSession,
    seeded_users: dict[str, dict[str, str]],
) -> None:
    retriever = build_retriever(use_lightweight_test_models=True)
    gateway = MCPToolGateway(db_session, retriever=retriever)

    agent_caller = CallerContext(
        actor_id="langgraph-agent",
        roles=frozenset({"agent"}),
        is_agent=True,
    )
    viewer_caller = CallerContext(
        actor_id=seeded_users["viewer"]["id"],
        roles=frozenset({"viewer"}),
        is_agent=False,
    )

    # Seed telemetry on payment-service
    svc = (await db_session.execute(select(Service).where(Service.name == "payment-service"))).scalar_one()
    inc = Incident(title="Payment test", severity="high", primary_service="payment-service")
    db_session.add(inc)
    await db_session.flush()

    db_session.add(
        LogEntry(
            service_id=svc.id,
            incident_id=inc.id,
            level="ERROR",
            trace_id="trace_abc123",
            message="SQLSTATE 53300 Bearer secret_token_xyz failed",
        )
    )
    db_session.add(MetricPoint(service_id=svc.id, metric_name="error_rate_pct", value=14.2))
    db_session.add(
        TraceSpan(
            trace_id="trace_abc123",
            span_id="span-1",
            service_id=svc.id,
            operation="POST /v1/payments/authorize",
            duration_ms=4200.0,
            status_code="ERROR",
        )
    )
    await db_session.flush()

    # 1. Read-only tools succeed & redact secrets in log messages
    logs = await gateway.invoke("search_incident_logs", {"incident_id": inc.id}, agent_caller)
    assert logs["count"] == 1
    assert "secret_token_xyz" not in logs["logs"][0]["message"]

    health = await gateway.invoke("get_service_health", {"service_name": "payment-service"}, agent_caller)
    assert health["found"] is True

    metrics = await gateway.invoke(
        "query_metrics",
        {"service_name": "payment-service", "metric_name": "error_rate_pct"},
        agent_caller,
    )
    assert metrics["latest"]["error_rate_pct"] == pytest.approx(14.2)

    trace = await gateway.invoke("inspect_trace", {"trace_id": "trace_abc123"}, agent_caller)
    assert len(trace["failing_spans"]) == 1

    deps = await gateway.invoke("get_service_dependencies", {"service_name": "payment-service"}, agent_caller)
    assert "api-gateway" in deps["upstream_callers"]
    assert "postgres-primary" in deps["downstream_dependencies"]

    # 2. Disallowed metric name & extra unvalidated arguments are rejected
    with pytest.raises(MCPToolError) as exc_metric:
        await gateway.invoke(
            "query_metrics",
            {"service_name": "payment-service", "metric_name": "raw_promql; DROP TABLE"},
            agent_caller,
        )
    assert exc_metric.value.code == "DISALLOWED_METRIC"

    with pytest.raises(MCPToolError) as exc_extra:
        await gateway.invoke(
            "get_service_health",
            {"service_name": "payment-service", "unexpected_param": "evil"},
            agent_caller,
        )
    assert exc_extra.value.code == "VALIDATION_ERROR"

    # 3. Unknown / shell tool rejected
    with pytest.raises(MCPToolError) as exc_shell:
        await gateway.invoke("shell_exec", {"cmd": "whoami"}, agent_caller)
    assert exc_shell.value.code == "UNKNOWN_TOOL"

    # 4. Viewer cannot invoke create_remediation_plan (RBAC denial)
    with pytest.raises(MCPToolError) as exc_rbac:
        await gateway.invoke(
            "create_remediation_plan",
            {
                "incident_id": inc.id,
                "steps": [
                    {
                        "order": 1,
                        "action_type": "restart_sim_service",
                        "target_service": "payment-service",
                        "expected_outcome": "restore workers",
                    }
                ],
            },
            viewer_caller,
        )
    assert exc_rbac.value.code == "FORBIDDEN"

    # 5. Agent cannot directly invoke state-changing execute_safe_simulation (anti-chaining)
    with pytest.raises(MCPToolError) as exc_chain:
        await gateway.invoke(
            "execute_safe_simulation",
            {
                "approval_id": "appr-1234",
                "approval_token": "x" * 32,
                "action_type": "restart_sim_service",
                "arguments": {"service": "payment-service"},
                "idempotency_key": "idem-12345678",
            },
            CallerContext(actor_id="rogue-agent", roles=frozenset({"sre_approver"}), is_agent=True),
        )
    assert exc_chain.value.code == "UNAUTHORIZED_TOOL_CHAINING"

    # 6. CRITICAL action cannot be approved via request_human_approval
    plan = await gateway.invoke(
        "create_remediation_plan",
        {
            "incident_id": inc.id,
            "steps": [
                {
                    "order": 1,
                    "action_type": "drop_database",
                    "target_service": "postgres-primary",
                    "expected_outcome": "bad",
                }
            ],
        },
        agent_caller,
    )
    assert plan["max_risk_level"] == "CRITICAL"
    assert plan["status"] == "blocked_critical"

    with pytest.raises(MCPToolError) as exc_crit:
        await gateway.invoke(
            "request_human_approval",
            {
                "plan_id": plan["plan_id"],
                "incident_id": inc.id,
                "action_type": "drop_database",
                "arguments": {},
            },
            agent_caller,
        )
    assert exc_crit.value.code == "CRITICAL_ACTION_PROHIBITED"
    assert classify_action_risk("unknown_arbitrary_action").risk_level == "CRITICAL"
