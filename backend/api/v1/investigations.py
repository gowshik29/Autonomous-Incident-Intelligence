"""Investigation orchestration, agent timeline, and MCP tool catalog API endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.llm import LocalLLMClient
from backend.core.security import get_current_user, require_roles
from backend.database.audit import append_audit_event
from backend.database.models import AgentExecution, Incident, ToolInvocation, User
from backend.database.session import get_db_session
from backend.mcp.schemas import MCP_TOOL_POLICIES
from backend.orchestration.graph import IncidentOrchestrator
from backend.retrieval.runtime import get_retriever

router = APIRouter(tags=["investigations-and-mcp"])


class InvestigateRequest(BaseModel):
    use_llm: bool = False


class AgentExecutionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    incident_id: str
    agent_name: str
    status: str
    model_name: str | None
    latency_ms: int | None
    prompt_tokens: int | None
    completion_tokens: int | None
    output_summary: dict[str, Any]
    started_at: datetime
    finished_at: datetime | None


class ToolInvocationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    execution_id: str | None
    tool_name: str
    risk_level: str
    arguments: dict[str, Any]
    result_summary: dict[str, Any]
    authorized: bool
    latency_ms: int | None
    invoked_at: datetime


@router.post("/incidents/{incident_id}/investigate")
async def investigate_incident(
    incident_id: str,
    payload: InvestigateRequest | None = None,
    session: AsyncSession = Depends(get_db_session),
    user: User = Depends(require_roles(["engineer", "sre_approver", "admin"])),
) -> dict[str, Any]:
    """Run the 9-agent LangGraph investigation pipeline for an incident."""
    incident = await session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Incident not found.")

    use_llm = bool(payload.use_llm) if payload else False
    llm_client = LocalLLMClient() if use_llm else None

    orchestrator = IncidentOrchestrator(
        session,
        retriever=get_retriever(),
        llm_client=llm_client,
    )
    state = await orchestrator.investigate_incident(
        incident,
        use_llm=use_llm,
        actor_id=user.id,
    )

    await append_audit_event(
        session,
        event_type="INCIDENT_INVESTIGATED",
        actor_id=user.id,
        actor_role=",".join(user.role_names),
        resource_type="incident",
        resource_id=incident.id,
        outcome="allowed",
        details={
            "governance_decision": (state.get("governance") or {}).get("decision"),
            "reasoning_mode": state.get("reasoning_mode"),
            "abstained": (state.get("rca_output") or {}).get("abstained"),
        },
    )
    await session.commit()

    return {
        "incident_id": incident.id,
        "status": incident.status,
        "intake": state.get("intake"),
        "log_intelligence": state.get("log_intelligence"),
        "dependency_analysis": state.get("dependency_analysis"),
        "rca": state.get("rca_output"),
        "plan_draft": state.get("plan_draft"),
        "governance": state.get("governance"),
        "final_report": state.get("final_report"),
        "timeline": state.get("timeline"),
    }


@router.get("/incidents/{incident_id}/executions")
async def get_incident_executions(
    incident_id: str,
    session: AsyncSession = Depends(get_db_session),
    _user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Return agent execution timeline and recorded MCP tool calls for an incident."""
    execs = (
        (
            await session.execute(
                select(AgentExecution)
                .where(AgentExecution.incident_id == incident_id)
                .order_by(AgentExecution.started_at.asc())
            )
        )
        .scalars()
        .all()
    )
    exec_ids = [e.id for e in execs]
    tools: list[ToolInvocation] = []
    if exec_ids:
        tools = list(
            (
                await session.execute(
                    select(ToolInvocation)
                    .where(ToolInvocation.execution_id.in_(exec_ids))
                    .order_by(ToolInvocation.invoked_at.asc())
                )
            )
            .scalars()
            .all()
        )
    return {
        "incident_id": incident_id,
        "agent_executions": [AgentExecutionResponse.model_validate(e).model_dump() for e in execs],
        "tool_invocations": [ToolInvocationResponse.model_validate(t).model_dump() for t in tools],
    }


@router.get("/mcp/tools")
async def list_mcp_tools(
    category: str | None = Query(default=None),
    _user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """Return all controlled MCP server tool definitions and risk classifications."""
    out: list[dict[str, Any]] = []
    for policy in MCP_TOOL_POLICIES.values():
        if category and policy.category != category:
            continue
        out.append(
            {
                "name": policy.name,
                "category": policy.category,
                "risk_level": policy.risk_level,
                "allowed_roles": sorted(policy.allowed_roles),
                "description": policy.description,
            }
        )
    return out
