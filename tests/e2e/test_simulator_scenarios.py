"""End-to-end tests for all 10 simulated enterprise failure scenarios,
honest partial/failed recovery verification, and standalone simulated microservices.
"""

from __future__ import annotations

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database.models import Incident, MetricPoint, Service
from backend.mcp.gateway import CallerContext, MCPToolGateway
from backend.retrieval.runtime import build_retriever, set_retriever
from simulator.scenarios.catalog import SIMULATOR_SCENARIOS
from simulator.services.microservice import create_simulated_service_app


async def test_all_10_simulator_scenarios_trigger_and_investigate_cleanly(
    client: AsyncClient,
    seeded_users: dict[str, dict[str, str]],
) -> None:
    set_retriever(build_retriever(use_lightweight_test_models=True))
    eng_headers = {"Authorization": f"Bearer {seeded_users['engineer']['token']}"}
    sre_headers = {"Authorization": f"Bearer {seeded_users['sre_approver']['token']}"}

    # Verify all 10 scenarios are listed
    listed = await client.get("/api/v1/simulator/scenarios", headers=eng_headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 10

    for sc_id, sc in SIMULATOR_SCENARIOS.items():
        trig = await client.post(
            f"/api/v1/simulator/scenarios/{sc_id}/trigger",
            headers=eng_headers,
            json={"auto_investigate": True, "use_llm": False},
        )
        assert trig.status_code == 201, f"Failed triggering {sc_id}: {trig.text}"
        body = trig.json()
        assert body["simulated_environment"] is True
        assert body["logs_generated"] >= 2
        assert body["metrics_generated"] >= 3
        assert body["spans_generated"] >= 1
        assert body["investigation"]["governance_decision"] == "awaiting_human_approval"
        approvals = body["investigation"]["approval_requests"]
        assert len(approvals) == 1
        assert approvals[0]["action_type"] == sc.expected_remediation_action
        assert approvals[0]["risk_level"] == sc.expected_risk_level

    # Reset simulator restores all services to healthy
    reset = await client.post("/api/v1/simulator/reset", headers=sre_headers)
    assert reset.status_code == 200
    assert len(reset.json()["reset_services"]) >= 1
    set_retriever(None)


async def test_end_to_end_scenario_10_trigger_approve_execute_verify(
    client: AsyncClient,
    seeded_users: dict[str, dict[str, str]],
) -> None:
    set_retriever(build_retriever(use_lightweight_test_models=True))
    eng_headers = {"Authorization": f"Bearer {seeded_users['engineer']['token']}"}
    sre_headers = {"Authorization": f"Bearer {seeded_users['sre_approver']['token']}"}

    trig = await client.post(
        "/api/v1/simulator/scenarios/recovery_after_remediation/trigger",
        headers=eng_headers,
        json={"auto_investigate": True, "use_llm": False},
    )
    assert trig.status_code == 201
    appr_meta = trig.json()["investigation"]["approval_requests"][0]
    appr_id = appr_meta["approval_id"]

    # Fetch canonical args from approval queue
    appr_detail = (await client.get(f"/api/v1/approvals/{appr_id}", headers=sre_headers)).json()

    # Human SRE approves
    granted = await client.post(
        f"/api/v1/approvals/{appr_id}/approve",
        headers=sre_headers,
        json={"reason": "Verified Valkey OOM eviction storm in simulator"},
    )
    assert granted.status_code == 200
    token = granted.json()["approval_token"]

    # Execute approved safe simulation -> auto-verifies recovery
    executed = await client.post(
        f"/api/v1/approvals/{appr_id}/execute",
        headers=sre_headers,
        json={
            "approval_token": token,
            "action_type": appr_detail["action_type"],
            "arguments": appr_detail["canonical_args"],
            "idempotency_key": appr_detail["idempotency_key"],
        },
    )
    assert executed.status_code == 200
    assert executed.json()["verification"]["verdict"] == "resolved"
    assert executed.json()["verification"]["recovery_score"] == 1.0
    set_retriever(None)


async def test_verification_agent_reports_partial_and_failed_recovery_honestly(
    db_session: AsyncSession,
    seeded_users: dict[str, dict[str, str]],
) -> None:
    svc = (await db_session.execute(select(Service).where(Service.name == "inventory-service"))).scalar_one()
    inc = Incident(title="Recovery honesty test", severity="high", primary_service="inventory-service")
    db_session.add(inc)
    await db_session.flush()

    gateway = MCPToolGateway(db_session, retriever=build_retriever(use_lightweight_test_models=True))
    caller = CallerContext(actor_id=seeded_users["sre_approver"]["id"], roles=frozenset({"sre_approver"}))

    # Case 1: Partial recovery (error rate improved, latency stayed high)
    db_session.add(MetricPoint(service_id=svc.id, metric_name="error_rate_pct", value=2.0))
    db_session.add(MetricPoint(service_id=svc.id, metric_name="latency_p99_ms", value=1900.0))
    await db_session.flush()

    partial = await gateway.invoke(
        "verify_service_recovery",
        {
            "incident_id": inc.id,
            "service_name": "inventory-service",
            "before_metrics": {"error_rate_pct": 25.0, "latency_p99_ms": 2000.0},
        },
        caller,
    )
    assert partial["verdict"] == "partial_recovery"
    assert 0.0 < partial["recovery_score"] < 1.0

    # Case 2: Regression (error rate got worse after action -> must report 'failed')
    db_session.add(MetricPoint(service_id=svc.id, metric_name="error_rate_pct", value=45.0))
    await db_session.flush()

    failed = await gateway.invoke(
        "verify_service_recovery",
        {
            "incident_id": inc.id,
            "service_name": "inventory-service",
            "before_metrics": {"error_rate_pct": 25.0},
        },
        caller,
    )
    assert failed["verdict"] == "failed"
    assert failed["recovery_score"] == 0.0


async def test_simulated_microservice_fault_metrics_remediation_and_rollback() -> None:
    sim_app = create_simulated_service_app("payment-service")
    transport = ASGITransport(app=sim_app)
    async with AsyncClient(transport=transport, base_url="http://sim-payment") as ac:
        h1 = await ac.get("/health")
        assert h1.status_code == 200 and h1.json()["status"] == "healthy"

        # Inject fault
        inj = await ac.post(
            "/sim/fault",
            json={"fault_type": "ledger_deadlock", "error_rate_pct": 33.0, "latency_ms": 200.0},
        )
        assert inj.status_code == 200
        assert (await ac.get("/health")).json()["status"] == "degraded"
        assert (await ac.get("/work")).status_code == 503

        # Prometheus metrics expose live simulated gauges
        m = await ac.get("/metrics")
        assert m.status_code == 200
        assert "sim_service_error_rate_pct" in m.text

        # Non-allowlisted action blocked (403)
        denied = await ac.post("/sim/remediate", json={"action_type": "shell_exec"})
        assert denied.status_code == 403

        # Allowlisted remediation recovers service
        rem = await ac.post(
            "/sim/remediate",
            json={"action_type": "rollback_sim_deployment", "parameters": {"version": "v2.4.0"}},
        )
        assert rem.status_code == 200
        assert (await ac.get("/health")).json()["status"] == "healthy"
        assert (await ac.get("/work")).status_code == 200

        # Rollback restores previous state snapshot
        rb = await ac.post("/sim/rollback")
        assert rb.status_code == 200 and rb.json()["rolled_back"] is True
        assert (await ac.get("/health")).json()["status"] == "degraded"
