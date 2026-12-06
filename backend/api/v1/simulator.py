"""Incident simulator control endpoints for triggering and resetting all 10 failure scenarios."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.security import get_current_user, require_roles
from backend.database.audit import append_audit_event
from backend.database.models import Incident, User
from backend.database.session import get_db_session
from backend.observability.telemetry import SIMULATOR_SCENARIOS_TRIGGERED, trace_span
from backend.orchestration.graph import IncidentOrchestrator
from backend.retrieval.runtime import get_retriever
from simulator.generators.telemetry import reset_simulator_state, trigger_scenario_in_db
from simulator.scenarios.catalog import SIMULATOR_SCENARIOS

router = APIRouter(prefix="/simulator", tags=["simulator"])


class TriggerScenarioRequest(BaseModel):
    auto_investigate: bool = False
    use_llm: bool = False


@router.get("/scenarios")
async def list_scenarios(
    _user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    """List all 10 reproducible enterprise failure scenarios."""
    return [
        {
            "scenario_id": sc.scenario_id,
            "number": sc.number,
            "name": sc.name,
            "severity": sc.severity,
            "primary_service": sc.primary_service,
            "root_cause_service": sc.root_cause_service,
            "category": sc.category,
            "description": sc.description,
            "degraded_services": sc.degraded_services,
            "expected_remediation_action": sc.expected_remediation_action,
            "expected_risk_level": sc.expected_risk_level,
            "tags": sc.tags,
        }
        for sc in sorted(SIMULATOR_SCENARIOS.values(), key=lambda s: s.number)
    ]


@router.post("/scenarios/{scenario_id}/trigger", status_code=status.HTTP_201_CREATED)
async def trigger_scenario(
    scenario_id: str,
    payload: TriggerScenarioRequest | None = None,
    session: AsyncSession = Depends(get_db_session),
    user: User = Depends(require_roles(["engineer", "sre_approver", "admin"])),
) -> dict[str, Any]:
    """Trigger a reproducible failure scenario in the isolated simulated environment."""
    if scenario_id not in SIMULATOR_SCENARIOS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Simulator scenario '{scenario_id}' not found.",
        )

    with trace_span("simulator.trigger_scenario", {"scenario_id": scenario_id}):
        injected = await trigger_scenario_in_db(
            session,
            scenario_id=scenario_id,
            reported_by=user.id,
        )
        SIMULATOR_SCENARIOS_TRIGGERED.labels(scenario_id=scenario_id).inc()

        investigation_summary: dict[str, Any] | None = None
        if payload and payload.auto_investigate:
            incident = await session.get(Incident, injected["incident_id"])
            if incident is not None:
                orch = IncidentOrchestrator(session, retriever=get_retriever())
                state = await orch.investigate_incident(
                    incident,
                    use_llm=payload.use_llm,
                    actor_id=user.id,
                )
                investigation_summary = {
                    "status": incident.status,
                    "governance_decision": (state.get("governance") or {}).get("decision"),
                    "approval_requests": (state.get("governance") or {}).get("approval_requests"),
                    "root_cause": (state.get("final_report") or {}).get("root_cause_summary"),
                }

        await append_audit_event(
            session,
            event_type="SIMULATOR_SCENARIO_TRIGGERED",
            actor_id=user.id,
            actor_role=",".join(user.role_names),
            resource_type="incident",
            resource_id=injected["incident_id"],
            outcome="triggered",
            details={"scenario_id": scenario_id, "degraded_services": injected["degraded_services"]},
        )
        await session.commit()

    return {
        **injected,
        "simulated_environment": True,
        "investigation": investigation_summary,
    }


@router.post("/reset")
async def reset_simulator(
    session: AsyncSession = Depends(get_db_session),
    user: User = Depends(require_roles(["sre_approver", "admin"])),
) -> dict[str, Any]:
    """Reset all simulated services back to healthy state."""
    result = await reset_simulator_state(session)
    await append_audit_event(
        session,
        event_type="SIMULATOR_RESET",
        actor_id=user.id,
        actor_role=",".join(user.role_names),
        resource_type="simulator",
        resource_id="all_services",
        outcome="reset",
        details=result,
    )
    await session.commit()
    return result
