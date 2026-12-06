"""Genuine Model Context Protocol (MCP) Server built with the official MCP Python SDK (MIT).

Exposes all 10 controlled OpsPilot AI tools over MCP stdio or streamable-http transports,
delegating every invocation through MCPToolGateway so RBAC, schema validation,
anti-chaining, and audit logging are enforced identically across transports.
"""

from __future__ import annotations

from typing import Any

from mcp.server import MCPServer

from backend.database.session import get_session_factory
from backend.mcp.gateway import CallerContext, MCPToolGateway
from backend.mcp.schemas import MCP_TOOL_POLICIES


def create_mcp_server(*, default_caller: CallerContext | None = None) -> MCPServer:
    """Build and configure the OpsPilot AI MCPServer with all 10 typed tools."""
    server = MCPServer("opspilot-ai-mcp")
    caller = default_caller or CallerContext(
        actor_id="mcp-agent-client",
        roles=frozenset({"agent"}),
        is_agent=True,
    )

    async def _run(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        factory = get_session_factory()
        async with factory() as session:
            gateway = MCPToolGateway(session)
            result = await gateway.invoke(tool_name, arguments, caller)
            await session.commit()
            return result

    @server.tool(
        name="search_incident_logs",
        description=MCP_TOOL_POLICIES["search_incident_logs"].description,
    )
    async def search_incident_logs(
        incident_id: str | None = None,
        service_name: str | None = None,
        level: str | None = None,
        query: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"limit": limit}
        if incident_id is not None:
            payload["incident_id"] = incident_id
        if service_name is not None:
            payload["service_name"] = service_name
        if level is not None:
            payload["level"] = level
        if query is not None:
            payload["query"] = query
        return await _run("search_incident_logs", payload)

    @server.tool(
        name="get_service_health",
        description=MCP_TOOL_POLICIES["get_service_health"].description,
    )
    async def get_service_health(service_name: str) -> dict[str, Any]:
        return await _run("get_service_health", {"service_name": service_name})

    @server.tool(
        name="query_metrics",
        description=MCP_TOOL_POLICIES["query_metrics"].description,
    )
    async def query_metrics(
        service_name: str,
        metric_name: str | None = None,
        window_minutes: int = 60,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "service_name": service_name,
            "window_minutes": window_minutes,
        }
        if metric_name is not None:
            payload["metric_name"] = metric_name
        return await _run("query_metrics", payload)

    @server.tool(
        name="inspect_trace",
        description=MCP_TOOL_POLICIES["inspect_trace"].description,
    )
    async def inspect_trace(trace_id: str) -> dict[str, Any]:
        return await _run("inspect_trace", {"trace_id": trace_id})

    @server.tool(
        name="search_runbooks",
        description=MCP_TOOL_POLICIES["search_runbooks"].description,
    )
    async def search_runbooks(
        query: str,
        service_scope: str | None = None,
        top_k: int = 5,
        mode: str = "hybrid_rerank",
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"query": query, "top_k": top_k, "mode": mode}
        if service_scope is not None:
            payload["service_scope"] = service_scope
        return await _run("search_runbooks", payload)

    @server.tool(
        name="get_service_dependencies",
        description=MCP_TOOL_POLICIES["get_service_dependencies"].description,
    )
    async def get_service_dependencies(service_name: str, max_depth: int = 3) -> dict[str, Any]:
        return await _run(
            "get_service_dependencies",
            {"service_name": service_name, "max_depth": max_depth},
        )

    @server.tool(
        name="create_remediation_plan",
        description=MCP_TOOL_POLICIES["create_remediation_plan"].description,
    )
    async def create_remediation_plan(
        incident_id: str,
        steps: list[dict[str, Any]],
        prerequisites: list[str] | None = None,
        rollback_plan: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return await _run(
            "create_remediation_plan",
            {
                "incident_id": incident_id,
                "steps": steps,
                "prerequisites": prerequisites or [],
                "rollback_plan": rollback_plan or {},
            },
        )

    @server.tool(
        name="request_human_approval",
        description=MCP_TOOL_POLICIES["request_human_approval"].description,
    )
    async def request_human_approval(
        plan_id: str,
        incident_id: str,
        action_type: str,
        arguments: dict[str, Any],
        ttl_seconds: int = 900,
    ) -> dict[str, Any]:
        return await _run(
            "request_human_approval",
            {
                "plan_id": plan_id,
                "incident_id": incident_id,
                "action_type": action_type,
                "arguments": arguments,
                "ttl_seconds": ttl_seconds,
            },
        )

    @server.tool(
        name="execute_safe_simulation",
        description=MCP_TOOL_POLICIES["execute_safe_simulation"].description,
    )
    async def execute_safe_simulation(
        approval_id: str,
        approval_token: str,
        action_type: str,
        arguments: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]:
        return await _run(
            "execute_safe_simulation",
            {
                "approval_id": approval_id,
                "approval_token": approval_token,
                "action_type": action_type,
                "arguments": arguments,
                "idempotency_key": idempotency_key,
            },
        )

    @server.tool(
        name="verify_service_recovery",
        description=MCP_TOOL_POLICIES["verify_service_recovery"].description,
    )
    async def verify_service_recovery(
        incident_id: str,
        service_name: str,
        before_metrics: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        return await _run(
            "verify_service_recovery",
            {
                "incident_id": incident_id,
                "service_name": service_name,
                "before_metrics": before_metrics or {},
            },
        )

    return server


mcp_server = create_mcp_server()


if __name__ == "__main__":
    mcp_server.run(transport="stdio")
