"""OpenTelemetry tracing helper and Prometheus SRE/Agentic observability metrics."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from prometheus_client import Counter, Histogram

tracer = trace.get_tracer("opspilot.ai", "0.6.0")

INCIDENT_RESOLUTION_DURATION = Histogram(
    "opspilot_incident_resolution_duration_seconds",
    "End-to-end incident investigation/resolution latency in seconds",
    ["outcome"],
)
APPROVAL_EVENTS_TOTAL = Counter(
    "opspilot_approval_events_total",
    "Total human-in-the-loop approval lifecycle events",
    ["event_type", "risk_level"],
)
SIMULATOR_SCENARIOS_TRIGGERED = Counter(
    "opspilot_simulator_scenarios_triggered_total",
    "Total simulated failure scenarios triggered",
    ["scenario_id"],
)


@contextmanager
def trace_span(name: str, attributes: dict[str, Any] | None = None) -> Iterator[Any]:
    """Create an OpenTelemetry span safely across local and test environments."""
    with tracer.start_as_current_span(name) as span:
        if attributes:
            for key, val in attributes.items():
                span.set_attribute(key, str(val))
        yield span
