"""Lightweight parameterized simulated enterprise microservice.

Runs in Docker Compose as 5 distinct isolated services (api-gateway, auth-service,
payment-service, inventory-service, notification-service), exposing realistic
health probes, Prometheus /metrics, fault injection hooks, and safe remediation/rollback.
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, HTTPException, Response, status
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, generate_latest
from pydantic import BaseModel, Field


@dataclass
class SimServiceState:
    service_name: str
    active_fault: str | None = None
    error_rate_pct: float = 0.2
    latency_ms: float = 25.0
    memory_pct: float = 34.0
    circuit_breaker_open: bool = False
    version: str = "v2.4.1"
    previous_snapshot: dict[str, Any] = field(default_factory=dict)


class FaultInjectRequest(BaseModel):
    fault_type: str = Field(min_length=2, max_length=64)
    error_rate_pct: float = Field(default=25.0, ge=0.0, le=100.0)
    latency_ms: float = Field(default=1800.0, ge=0.0, le=15000.0)
    memory_pct: float = Field(default=48.0, ge=0.0, le=100.0)


class RemediateRequest(BaseModel):
    action_type: str = Field(min_length=2, max_length=128)
    parameters: dict[str, Any] = Field(default_factory=dict)


def create_simulated_service_app(service_name: str | None = None) -> FastAPI:
    name = service_name or os.getenv("SIM_SERVICE_NAME", "payment-service")
    state = SimServiceState(service_name=name)

    registry = CollectorRegistry()
    req_counter = Counter(
        "sim_service_requests_total",
        "Total simulated service requests",
        ["service", "status"],
        registry=registry,
    )
    err_gauge = Gauge(
        "sim_service_error_rate_pct",
        "Current simulated error rate percent",
        ["service"],
        registry=registry,
    )
    lat_gauge = Gauge(
        "sim_service_latency_p99_ms",
        "Current simulated p99 latency ms",
        ["service"],
        registry=registry,
    )
    mem_gauge = Gauge(
        "sim_service_memory_utilization_pct",
        "Current simulated memory utilization percent",
        ["service"],
        registry=registry,
    )

    def _sync_gauges() -> None:
        err_gauge.labels(service=name).set(state.error_rate_pct)
        lat_gauge.labels(service=name).set(state.latency_ms)
        mem_gauge.labels(service=name).set(state.memory_pct)

    _sync_gauges()

    app = FastAPI(title=f"OpsPilot Simulator — {name}", version="0.1.0")
    app.state.sim_state = state

    @app.get("/health")
    async def health() -> dict[str, Any]:
        healthy = state.active_fault is None and state.error_rate_pct < 5.0
        return {
            "service": state.service_name,
            "status": "healthy" if healthy else "degraded",
            "active_fault": state.active_fault,
            "version": state.version,
            "circuit_breaker_open": state.circuit_breaker_open,
            "metrics": {
                "error_rate_pct": state.error_rate_pct,
                "latency_p99_ms": state.latency_ms,
                "memory_utilization_pct": state.memory_pct,
            },
        }

    @app.get("/work")
    async def do_work() -> dict[str, Any]:
        if state.latency_ms > 50:
            await asyncio.sleep(min(state.latency_ms / 10000.0, 0.25))
        if state.active_fault is not None:
            req_counter.labels(service=name, status="503").inc()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Simulated fault active on {name}: {state.active_fault}",
            )
        req_counter.labels(service=name, status="200").inc()
        return {"service": name, "ok": True, "version": state.version}

    @app.post("/sim/fault")
    async def inject_fault(payload: FaultInjectRequest) -> dict[str, Any]:
        state.previous_snapshot = {
            "active_fault": state.active_fault,
            "error_rate_pct": state.error_rate_pct,
            "latency_ms": state.latency_ms,
            "memory_pct": state.memory_pct,
            "version": state.version,
        }
        state.active_fault = payload.fault_type
        state.error_rate_pct = payload.error_rate_pct
        state.latency_ms = payload.latency_ms
        state.memory_pct = payload.memory_pct
        _sync_gauges()
        return {"service": name, "fault_injected": payload.fault_type}

    @app.post("/sim/remediate")
    async def apply_safe_remediation(payload: RemediateRequest) -> dict[str, Any]:
        allowlisted = {
            "restart_sim_service",
            "clear_sim_cache",
            "toggle_sim_circuit_breaker",
            "drain_sim_dlq",
            "reset_sim_network_policy",
            "scale_db_connection_pool",
            "rotate_sim_auth_keys",
            "rollback_sim_deployment",
            "reroute_gateway_traffic",
        }
        if payload.action_type not in allowlisted:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Action '{payload.action_type}' is not allowlisted on simulated service.",
            )
        state.previous_snapshot = {
            "active_fault": state.active_fault,
            "error_rate_pct": state.error_rate_pct,
            "latency_ms": state.latency_ms,
            "memory_pct": state.memory_pct,
            "version": state.version,
            "circuit_breaker_open": state.circuit_breaker_open,
        }
        if payload.action_type == "toggle_sim_circuit_breaker":
            state.circuit_breaker_open = not state.circuit_breaker_open
        if payload.action_type == "rollback_sim_deployment":
            state.version = str(payload.parameters.get("version") or "v2.4.0")

        state.active_fault = None
        state.error_rate_pct = 0.2
        state.latency_ms = 28.0
        state.memory_pct = 36.0
        _sync_gauges()
        return {
            "service": name,
            "remediated": True,
            "action_type": payload.action_type,
            "status": "healthy",
        }

    @app.post("/sim/rollback")
    async def rollback_state() -> dict[str, Any]:
        if not state.previous_snapshot:
            return {"service": name, "rolled_back": False, "reason": "no_snapshot"}
        snap = state.previous_snapshot
        state.active_fault = snap.get("active_fault")
        state.error_rate_pct = float(snap.get("error_rate_pct", 0.2))
        state.latency_ms = float(snap.get("latency_ms", 25.0))
        state.memory_pct = float(snap.get("memory_pct", 34.0))
        state.version = str(snap.get("version", state.version))
        state.circuit_breaker_open = bool(snap.get("circuit_breaker_open", False))
        _sync_gauges()
        return {"service": name, "rolled_back": True, "active_fault": state.active_fault}

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(content=generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_simulated_service_app()
