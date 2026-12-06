"""Deterministic telemetry generator injecting reproducible logs, metrics, traces,
and degraded service health states for OpsPilot AI's 10 simulator scenarios.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models import Incident, LogEntry, MetricPoint, Service, TraceSpan
from backend.database.seed import seed_topology
from simulator.scenarios.catalog import SIMULATOR_SCENARIOS, FailureScenario


async def trigger_scenario_in_db(
    session: AsyncSession,
    *,
    scenario_id: str,
    reported_by: str | None = None,
) -> dict[str, Any]:
    """Inject a reproducible failure scenario into the simulated telemetry tables."""
    scenario: FailureScenario | None = SIMULATOR_SCENARIOS.get(scenario_id)
    if scenario is None:
        raise KeyError(f"Unknown simulator scenario '{scenario_id}'.")

    svc_map = await seed_topology(session)
    now = datetime.now(UTC)
    trace_id = f"tr_{scenario.scenario_id[:8]}_{uuid.uuid4().hex[:8]}"

    # Mark impacted services degraded
    for svc_name in scenario.degraded_services:
        if svc_name in svc_map:
            svc_map[svc_name].health_status = "degraded"

    incident = Incident(
        title=f"[SIM-{scenario.number:02d}] {scenario.name}",
        description=scenario.description,
        severity=scenario.severity,
        status="open",
        primary_service=scenario.primary_service,
        category=scenario.category,
        raw_payload={
            "simulator_scenario_id": scenario.scenario_id,
            "expected_root_cause_service": scenario.root_cause_service,
            "trace_id": trace_id,
            "tags": scenario.tags,
        },
        normalized_payload={},
        reported_by=reported_by,
    )
    session.add(incident)
    await session.flush()

    # Generate correlated logs
    log_ids: list[str] = []
    for idx, entry in enumerate(scenario.log_entries):
        svc = svc_map.get(str(entry["service"]))
        if svc is None:
            continue
        log_row = LogEntry(
            service_id=svc.id,
            incident_id=incident.id,
            level=str(entry["level"]),
            trace_id=trace_id,
            message=str(entry["message"]),
            attributes={"scenario_id": scenario.scenario_id, "seq": idx},
            observed_at=now - timedelta(seconds=(len(scenario.log_entries) - idx) * 5),
        )
        session.add(log_row)
        await session.flush()
        log_ids.append(log_row.id)

    # Generate realistic time-series metric points (3 baseline/spike points per metric)
    metric_count = 0
    for svc_name, metric_dict in scenario.metrics.items():
        svc = svc_map.get(svc_name)
        if svc is None:
            continue
        for metric_name, peak_val in metric_dict.items():
            for step, factor in enumerate((0.25, 0.7, 1.0)):
                session.add(
                    MetricPoint(
                        service_id=svc.id,
                        metric_name=metric_name,
                        value=round(peak_val * factor, 3),
                        labels={"scenario_id": scenario.scenario_id, "phase": "fault_injected"},
                        observed_at=now - timedelta(seconds=(2 - step) * 30),
                    )
                )
                metric_count += 1

    # Generate parent -> child distributed trace waterfall
    parent_span_id: str | None = None
    for idx, span in enumerate(scenario.trace_spans):
        svc = svc_map.get(str(span["service"]))
        if svc is None:
            continue
        span_id = f"sp_{idx:02d}_{uuid.uuid4().hex[:6]}"
        session.add(
            TraceSpan(
                trace_id=trace_id,
                span_id=span_id,
                parent_span_id=parent_span_id,
                service_id=svc.id,
                operation=str(span["operation"]),
                duration_ms=float(span["duration_ms"]),
                status_code=str(span["status_code"]),
                attributes={"scenario_id": scenario.scenario_id},
                started_at=now - timedelta(milliseconds=(len(scenario.trace_spans) - idx) * 40),
            )
        )
        parent_span_id = span_id

    await session.flush()
    return {
        "scenario_id": scenario.scenario_id,
        "incident_id": incident.id,
        "trace_id": trace_id,
        "primary_service": scenario.primary_service,
        "degraded_services": scenario.degraded_services,
        "logs_generated": len(log_ids),
        "metrics_generated": metric_count,
        "spans_generated": len(scenario.trace_spans),
    }


async def reset_simulator_state(session: AsyncSession) -> dict[str, Any]:
    """Restore all simulated services to healthy status."""
    services = (await session.execute(select(Service))).scalars().all()
    reset_names: list[str] = []
    for svc in services:
        if svc.health_status != "healthy":
            svc.health_status = "healthy"
            reset_names.append(svc.name)
    await session.flush()
    return {"reset_services": sorted(reset_names), "total_services": len(services)}
