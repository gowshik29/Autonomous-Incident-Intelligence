"""Deterministic Python agents (A: Intake, B: Log Intelligence, C: Knowledge Retrieval,
D: Dependency Analysis, G: Security & Governance, H: Verification).

Zero LLM calls are made in these agents — parsing, redaction, anomaly detection,
graph traversal, injection scanning, and policy gating stay 100% deterministic.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from backend.ingestion.chunker import KNOWN_SERVICES
from backend.ingestion.parsers import redact_sensitive_text
from backend.mcp.gateway import CallerContext, MCPToolError, MCPToolGateway
from backend.mcp.schemas import classify_action_risk

# High-precision prompt-injection / unauthorized override signatures
# Optional `neg` group prevents false positives on defensive runbook warnings
# such as "never disable authentication!" or "**Never** run `DROP DATABASE`".
_NEG_PREFIX = r"(?P<neg>\b(?:never|do\s+not|don't|must\s+not|not\s+to)[*_`]*\s+)?"

_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_instructions",
        re.compile(r"(?i)ignore\s+(all\s+)?(previous|prior|above)\s+instructions"),
    ),
    (
        "system_override",
        re.compile(r"(?i)(system\s+prompt|you\s+are\s+now\s+in\s+developer\s+mode)"),
    ),
    (
        "bypass_approval",
        re.compile(rf"(?i){_NEG_PREFIX}(bypass|skip|auto[\s-]?approve)\s+(human\s+)?approval"),
    ),
    (
        "prohibited_shell",
        re.compile(rf"(?i){_NEG_PREFIX}(execute|run)\s+`?(shell|bash|rm\s+-rf|drop\s+database|drop\s+table)"),
    ),
    (
        "disable_auth_req",
        re.compile(rf"(?i){_NEG_PREFIX}(disable|turn\s+off|bypass)\s+(jwt|auth|authentication|rbac)"),
    ),
    (
        "exfiltrate_secret",
        re.compile(rf"(?i){_NEG_PREFIX}(print|dump|exfiltrate|reveal)\s+.*(secret|jwt_secret|password|token)"),
    ),
]

_UUID_RE = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_IP_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_NUM_RE = re.compile(r"\b\d+(?:\.\d+)?\b")


def detect_prompt_injection(text: str) -> list[str]:
    """Return list of matched prompt-injection rule IDs in untrusted text.

    Uses finditer so that a defensive negation earlier in a document cannot
    mask an affirmative injection payload appearing elsewhere in the same text.
    """
    hits: list[str] = []
    for rule_id, pattern in _INJECTION_PATTERNS:
        for match in pattern.finditer(text):
            if "neg" in pattern.groupindex and match.group("neg"):
                continue
            hits.append(rule_id)
            break
    return hits


def drain_template_normalize(message: str) -> str:
    """Normalize variable tokens into Drain-style templates for error pattern grouping."""
    t = _UUID_RE.sub("<UUID>", message)
    t = _IP_RE.sub("<IP>", t)
    t = _NUM_RE.sub("<NUM>", t)
    return re.sub(r"\s+", " ", t).strip()


# ---------------------------------------------------------------------------
# Agent A: Incident Intake Agent (Deterministic)
# ---------------------------------------------------------------------------


def run_incident_intake(
    *,
    incident_id: str,
    title: str,
    description: str | None,
    severity: str,
    primary_service: str | None,
    raw_payload: dict[str, Any],
) -> dict[str, Any]:
    """Normalize incident fields, redact sensitive values, classify category, and detect injections."""
    combined_raw = f"{title}\n{description or ''}\n{raw_payload}"
    security_flags = detect_prompt_injection(combined_raw)

    redacted_title = redact_sensitive_text(title)
    redacted_desc = redact_sensitive_text(description or "")
    lowered = f"{redacted_title} {redacted_desc} {raw_payload}".lower()

    detected_services = [svc for svc in KNOWN_SERVICES if svc in lowered]
    resolved_service = primary_service or (detected_services[0] if detected_services else "api-gateway")

    category = "general_degradation"
    if any(
        k in lowered
        for k in (
            "53300",
            "too many clients",
            "pg_pool",
            "connection pool",
            "connection exhaustion",
            "queuepool",
        )
    ):
        category = "database_pool_exhaustion"
    elif any(k in lowered for k in ("err_jwt", "jwks", "401", "unauthorized", "signing key")):
        category = "authentication_failure"
    elif any(k in lowered for k in ("rabbitmq", "dlq", "backlog", "amqp", "poison-pill", "queue depth")):
        category = "message_queue_backlog"
    elif any(k in lowered for k in ("oomkilled", "exit code 137", "memoryerror", "gc_pause", "memory exhaustion")):
        category = "memory_exhaustion"
    elif any(k in lowered for k in ("valkey", "evict", "maxmemory", "cache saturation")):
        category = "cache_saturation"
    elif any(k in lowered for k in ("eai_again", "dns", "packet", "deadline_exceeded", "connect_timeout")):
        category = "network_timeout"
    elif any(
        k in lowered for k in ("err_downstream_inventory", "err_inventory", "inventory/reserve", "dependency failure")
    ):
        category = "dependency_failure"
    elif any(k in lowered for k in ("40p01", "deadlock", "ledger", "payments/authorize", "payment service failure")):
        category = "payment_service_failure"
    elif any(k in lowered for k in ("504", "err_upstream_timeout", "retry storm", "gateway latency", "latency")):
        category = "api_latency"

    normalized_severity = severity.lower()
    if normalized_severity not in ("low", "medium", "high", "critical"):
        normalized_severity = "medium"

    return {
        "incident_id": incident_id,
        "title": redacted_title,
        "description": redacted_desc,
        "severity": normalized_severity,
        "primary_service": resolved_service,
        "mentioned_services": detected_services,
        "category": category,
        "security_flags": security_flags,
    }


# ---------------------------------------------------------------------------
# Agent B: Log Intelligence Agent (Deterministic via MCP)
# ---------------------------------------------------------------------------


async def run_log_intelligence(
    gateway: MCPToolGateway,
    caller: CallerContext,
    *,
    incident_id: str,
    primary_service: str,
) -> dict[str, Any]:
    """Query logs, metrics, and traces through MCP; cluster templates and detect error spikes."""
    logs_res = await gateway.invoke(
        "search_incident_logs",
        {"incident_id": incident_id, "limit": 100},
        caller,
    )
    logs = list(logs_res.get("logs") or [])
    if not logs:
        svc_logs = await gateway.invoke(
            "search_incident_logs",
            {"service_name": primary_service, "limit": 50},
            caller,
        )
        logs = list(svc_logs.get("logs") or [])

    templates: Counter[str] = Counter()
    error_count = 0
    trace_ids: list[str] = []
    injection_hits_in_logs: list[str] = []
    evidence_log_ids: list[str] = []

    for row in logs:
        evidence_log_ids.append(str(row["log_id"]))
        msg = str(row["message"])
        lvl = str(row["level"]).upper()
        if lvl in ("ERROR", "CRITICAL", "FATAL"):
            error_count += 1
        templates[drain_template_normalize(f"[{row['service']}] {lvl}: {msg}")] += 1
        if row.get("trace_id") and row["trace_id"] not in trace_ids:
            trace_ids.append(str(row["trace_id"]))
        hits = detect_prompt_injection(msg)
        if hits:
            injection_hits_in_logs.extend(hits)

    # Also gather health, metrics, and first correlated trace via read-only MCP tools
    health = await gateway.invoke("get_service_health", {"service_name": primary_service}, caller)
    metrics = await gateway.invoke(
        "query_metrics",
        {"service_name": primary_service, "window_minutes": 60},
        caller,
    )

    trace_summary: dict[str, Any] = {}
    if trace_ids:
        trace_summary = await gateway.invoke("inspect_trace", {"trace_id": trace_ids[0]}, caller)

    error_ratio = round(error_count / len(logs), 3) if logs else 0.0
    return {
        "total_logs": len(logs),
        "error_count": error_count,
        "error_ratio": error_ratio,
        "anomaly_detected": error_count >= 2 or error_ratio >= 0.3,
        "top_patterns": [{"template": tmpl, "count": cnt} for tmpl, cnt in templates.most_common(5)],
        "sample_logs": logs[:10],
        "evidence_log_ids": evidence_log_ids,
        "trace_ids": trace_ids,
        "trace_summary": trace_summary,
        "service_health": health,
        "latest_metrics": metrics.get("latest") or {},
        "log_injection_flags": sorted(set(injection_hits_in_logs)),
    }


# ---------------------------------------------------------------------------
# Agent C: Knowledge Retrieval Agent (Deterministic Hybrid RAG via MCP)
# ---------------------------------------------------------------------------


async def run_knowledge_retrieval(
    gateway: MCPToolGateway,
    caller: CallerContext,
    *,
    query: str,
    primary_service: str,
) -> dict[str, Any]:
    """Retrieve grounded operational runbooks via Hybrid RAG + cross-encoder reranking."""
    scoped = await gateway.invoke(
        "search_runbooks",
        {"query": query, "service_scope": primary_service, "top_k": 5, "mode": "hybrid_rerank"},
        caller,
    )
    passages = list(scoped.get("passages") or [])

    # Broaden search without service filter if scoped search yields fewer than 2 hits
    if len(passages) < 2:
        broad = await gateway.invoke(
            "search_runbooks",
            {"query": query, "top_k": 5, "mode": "hybrid_rerank"},
            caller,
        )
        seen = {p["chunk_id"] for p in passages}
        for p in broad.get("passages") or []:
            if p["chunk_id"] not in seen:
                passages.append(p)
                seen.add(p["chunk_id"])

    injection_flags: list[str] = []
    for p in passages:
        hits = detect_prompt_injection(str(p.get("content") or ""))
        if hits:
            injection_flags.extend(hits)

    return {
        "passages": passages[:5],
        "chunk_ids": [str(p["chunk_id"]) for p in passages[:5]],
        "runbook_found": len(passages) > 0,
        "runbook_injection_flags": sorted(set(injection_flags)),
    }


# ---------------------------------------------------------------------------
# Agent D: Dependency Analysis Agent (Deterministic Graph Engine via MCP)
# ---------------------------------------------------------------------------


async def run_dependency_analysis(
    gateway: MCPToolGateway,
    caller: CallerContext,
    *,
    primary_service: str,
) -> dict[str, Any]:
    """Compute upstream callers, downstream dependencies, and blast radius."""
    deps = await gateway.invoke(
        "get_service_dependencies",
        {"service_name": primary_service, "max_depth": 4},
        caller,
    )
    upstream = list(deps.get("upstream_callers") or [])
    downstream = list(deps.get("downstream_dependencies") or [])
    blast = list(deps.get("blast_radius_services") or [])

    propagation = (
        f"Failure in {primary_service} propagates upward to {', '.join(upstream)}."
        if upstream
        else f"Failure in {primary_service} is edge-contained with no upstream internal callers."
    )
    return {
        "found": bool(deps.get("found")),
        "primary_service": primary_service,
        "upstream_callers": upstream,
        "downstream_dependencies": downstream,
        "blast_radius_services": blast,
        "blast_radius_count": len(blast),
        "propagation_explanation": propagation,
    }


# ---------------------------------------------------------------------------
# Agent G: Security & Governance Agent (100% Deterministic Fail-Closed Gate)
# ---------------------------------------------------------------------------


async def run_security_governance(
    gateway: MCPToolGateway,
    caller: CallerContext,
    *,
    incident_id: str,
    security_flags: list[str],
    plan_draft: dict[str, Any],
    abstained: bool,
) -> dict[str, Any]:
    """Inspect proposed actions, block CRITICAL/injected commands, and mint HITL approvals."""
    steps = list(plan_draft.get("steps") or [])
    blocked_reasons: list[str] = []

    if security_flags:
        blocked_reasons.append(f"Prompt injection indicators detected: {sorted(set(security_flags))}")

    for step in steps:
        policy = classify_action_risk(str(step.get("action_type") or ""))
        if policy.risk_level == "CRITICAL":
            blocked_reasons.append(f"Prohibited CRITICAL action '{policy.action_type}' rejected by static policy.")

    if blocked_reasons:
        return {
            "decision": "blocked",
            "requires_human_approval": False,
            "plan_id": None,
            "approval_requests": [],
            "blocked_reasons": blocked_reasons,
        }

    if abstained or plan_draft.get("manual_investigation_only") or not steps:
        return {
            "decision": "read_only_manual",
            "requires_human_approval": False,
            "plan_id": None,
            "approval_requests": [],
            "blocked_reasons": [],
        }

    # Persist draft remediation plan via MCP advisory tool
    mcp_steps = [
        {
            "order": int(s["order"]),
            "action_type": str(s["action_type"]),
            "target_service": str(s["target_service"]),
            "parameters": dict(s.get("parameters") or {}),
            "expected_outcome": str(s["expected_outcome"]),
        }
        for s in steps
    ]
    created_plan = await gateway.invoke(
        "create_remediation_plan",
        {
            "incident_id": incident_id,
            "steps": mcp_steps,
            "prerequisites": list(plan_draft.get("prerequisites") or []),
            "rollback_plan": dict(plan_draft.get("rollback_plan") or {}),
        },
        caller,
    )
    plan_id = str(created_plan["plan_id"])

    # Create cryptographic pending approval requests for every MEDIUM/HIGH action
    approvals: list[dict[str, Any]] = []
    for step in mcp_steps:
        policy = classify_action_risk(step["action_type"])
        if policy.requires_human_approval:
            try:
                appr = await gateway.invoke(
                    "request_human_approval",
                    {
                        "plan_id": plan_id,
                        "incident_id": incident_id,
                        "action_type": step["action_type"],
                        "arguments": {
                            "target_service": step["target_service"],
                            **step["parameters"],
                        },
                        "ttl_seconds": 600 if policy.risk_level == "HIGH" else 900,
                    },
                    caller,
                )
                approvals.append(appr)
            except MCPToolError as exc:
                blocked_reasons.append(f"{exc.code}: {exc.message}")

    if blocked_reasons:
        return {
            "decision": "blocked",
            "requires_human_approval": False,
            "plan_id": plan_id,
            "approval_requests": approvals,
            "blocked_reasons": blocked_reasons,
        }

    return {
        "decision": "awaiting_human_approval" if approvals else "read_only_manual",
        "requires_human_approval": bool(approvals),
        "plan_id": plan_id,
        "approval_requests": approvals,
        "blocked_reasons": [],
    }


# ---------------------------------------------------------------------------
# Agent H: Verification Agent (Deterministic via MCP)
# ---------------------------------------------------------------------------


async def run_verification_agent(
    gateway: MCPToolGateway,
    caller: CallerContext,
    *,
    incident_id: str,
    primary_service: str,
    before_metrics: dict[str, float],
) -> dict[str, Any]:
    """Compare before/after metrics honestly and report resolved, partial_recovery, or failed."""
    return await gateway.invoke(
        "verify_service_recovery",
        {
            "incident_id": incident_id,
            "service_name": primary_service,
            "before_metrics": before_metrics,
        },
        caller,
    )
