"""Governed MCP Tool Execution Gateway.

Enforces authentication, RBAC, anti-chaining boundaries, Pydantic argument validation,
static risk classification, output redaction, and full DB invocation logging.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import networkx as nx
from prometheus_client import Counter, Histogram
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import get_settings
from backend.core.logging import get_logger
from backend.database.audit import append_audit_event
from backend.database.models import (
    ApprovalRequest,
    LogEntry,
    MetricPoint,
    RemediationPlan,
    Service,
    ServiceDependency,
    ToolInvocation,
    TraceSpan,
    VerificationRun,
)
from backend.ingestion.parsers import redact_sensitive_text
from backend.mcp.schemas import (
    ALLOWED_METRICS,
    MCP_TOOL_POLICIES,
    CreateRemediationPlanInput,
    ExecuteSafeSimulationInput,
    GetServiceDependenciesInput,
    GetServiceHealthInput,
    InspectTraceInput,
    QueryMetricsInput,
    RequestHumanApprovalInput,
    SearchIncidentLogsInput,
    SearchRunbooksInput,
    VerifyServiceRecoveryInput,
    classify_action_risk,
)
from backend.retrieval.hybrid import HybridRetriever
from backend.retrieval.runtime import get_retriever

logger = get_logger("opspilot.mcp.gateway")

MCP_TOOL_CALLS_TOTAL = Counter(
    "opspilot_mcp_tool_calls_total",
    "Total MCP tool calls",
    ["tool_name", "status"],
)
MCP_TOOL_DURATION = Histogram(
    "opspilot_mcp_tool_duration_seconds",
    "MCP tool execution latency in seconds",
    ["tool_name"],
)


class MCPToolError(RuntimeError):
    """Typed error raised when an MCP tool call is denied or fails validation."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class CallerContext:
    """Authenticated caller identity passed into every MCP tool invocation."""

    actor_id: str
    roles: frozenset[str]
    is_agent: bool = False
    execution_id: str | None = None
    session_call_history: list[str] = field(default_factory=list)


def canonical_args_hash(arguments: dict[str, Any]) -> tuple[str, str]:
    """Compute canonical sorted JSON and its SHA-256 hex digest."""
    canonical = json.dumps(arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return canonical, digest


def compute_approval_hmac(
    *,
    approval_id: str,
    incident_id: str,
    action_type: str,
    args_sha256: str,
    nonce: str,
    approver_id: str,
    expires_at_epoch: int,
    secret: str,
) -> str:
    """Bind approval identity, action, canonical args hash, nonce, approver, and expiry."""
    message = (
        f"{approval_id}|{incident_id}|{action_type}|{args_sha256}|{nonce}|{approver_id}|{expires_at_epoch}"
    ).encode()
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


class MCPToolGateway:
    """Single governed execution path for all 10 OpsPilot AI MCP tools."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        retriever: HybridRetriever | None = None,
    ) -> None:
        self.session = session
        self.retriever = retriever or get_retriever()

    async def invoke(
        self,
        tool_name: str,
        raw_arguments: dict[str, Any],
        caller: CallerContext,
    ) -> dict[str, Any]:
        """Validate permissions, schema, and anti-chaining rules, then execute and log."""
        t0 = time.perf_counter()
        policy = MCP_TOOL_POLICIES.get(tool_name)

        if policy is None:
            await self._record_invocation(
                caller=caller,
                tool_name=tool_name,
                risk_level="CRITICAL",
                arguments=raw_arguments,
                authorized=False,
                result_summary={"error": "UNKNOWN_OR_PROHIBITED_TOOL"},
                latency_ms=0,
            )
            MCP_TOOL_CALLS_TOTAL.labels(tool_name=tool_name, status="denied_unknown").inc()
            raise MCPToolError("UNKNOWN_TOOL", f"Tool '{tool_name}' is not registered or allowed.")

        # RBAC check
        if not caller.roles.intersection(policy.allowed_roles):
            await self._record_invocation(
                caller=caller,
                tool_name=tool_name,
                risk_level=policy.risk_level,
                arguments=raw_arguments,
                authorized=False,
                result_summary={"error": "FORBIDDEN_ROLE"},
                latency_ms=0,
            )
            MCP_TOOL_CALLS_TOTAL.labels(tool_name=tool_name, status="denied_rbac").inc()
            raise MCPToolError(
                "FORBIDDEN",
                f"Caller roles {sorted(caller.roles)} are not authorized to invoke '{tool_name}'.",
            )

        # Anti-chaining guardrail: autonomous agent cannot directly execute state-changing tool
        if policy.category == "state_changing" and caller.is_agent:
            await self._record_invocation(
                caller=caller,
                tool_name=tool_name,
                risk_level=policy.risk_level,
                arguments=raw_arguments,
                authorized=False,
                result_summary={"error": "UNAUTHORIZED_AGENT_STATE_MUTATION"},
                latency_ms=0,
            )
            await append_audit_event(
                self.session,
                event_type="SECURITY_UNAUTHORIZED_CHAIN_BLOCKED",
                actor_id=caller.actor_id,
                actor_role=",".join(sorted(caller.roles)),
                resource_type="mcp_tool",
                resource_id=tool_name,
                outcome="denied",
                details={"reason": "agent_cannot_invoke_state_changing_tool_directly"},
            )
            MCP_TOOL_CALLS_TOTAL.labels(tool_name=tool_name, status="denied_chaining").inc()
            raise MCPToolError(
                "UNAUTHORIZED_TOOL_CHAINING",
                "Autonomous agents cannot directly execute state-changing simulation tools.",
            )

        schema_cls = self._schema_for(tool_name)
        try:
            validated = schema_cls.model_validate(raw_arguments)
        except ValidationError as exc:
            await self._record_invocation(
                caller=caller,
                tool_name=tool_name,
                risk_level=policy.risk_level,
                arguments=raw_arguments,
                authorized=False,
                result_summary={"error": "INVALID_ARGUMENTS", "details": exc.errors()},
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
            MCP_TOOL_CALLS_TOTAL.labels(tool_name=tool_name, status="validation_error").inc()
            raise MCPToolError("VALIDATION_ERROR", f"Invalid tool arguments: {exc}") from exc

        try:
            result = await self._dispatch(tool_name, validated, caller)
        except MCPToolError:
            MCP_TOOL_CALLS_TOTAL.labels(tool_name=tool_name, status="denied_policy").inc()
            raise
        except Exception as exc:
            MCP_TOOL_CALLS_TOTAL.labels(tool_name=tool_name, status="error").inc()
            logger.exception("mcp_tool_execution_error", tool_name=tool_name, error=str(exc))
            raise MCPToolError("TOOL_EXECUTION_ERROR", f"Tool '{tool_name}' failed: {exc}") from exc

        elapsed_s = time.perf_counter() - t0
        latency_ms = int(elapsed_s * 1000)
        MCP_TOOL_CALLS_TOTAL.labels(tool_name=tool_name, status="success").inc()
        MCP_TOOL_DURATION.labels(tool_name=tool_name).observe(elapsed_s)

        caller.session_call_history.append(tool_name)
        await self._record_invocation(
            caller=caller,
            tool_name=tool_name,
            risk_level=policy.risk_level,
            arguments=validated.model_dump(),
            authorized=True,
            result_summary={"keys": sorted(result.keys())},
            latency_ms=latency_ms,
        )
        return result

    @staticmethod
    def _schema_for(tool_name: str) -> type[BaseModel]:
        mapping: dict[str, type[BaseModel]] = {
            "search_incident_logs": SearchIncidentLogsInput,
            "get_service_health": GetServiceHealthInput,
            "query_metrics": QueryMetricsInput,
            "inspect_trace": InspectTraceInput,
            "search_runbooks": SearchRunbooksInput,
            "get_service_dependencies": GetServiceDependenciesInput,
            "create_remediation_plan": CreateRemediationPlanInput,
            "request_human_approval": RequestHumanApprovalInput,
            "execute_safe_simulation": ExecuteSafeSimulationInput,
            "verify_service_recovery": VerifyServiceRecoveryInput,
        }
        return mapping[tool_name]

    async def _record_invocation(
        self,
        *,
        caller: CallerContext,
        tool_name: str,
        risk_level: str,
        arguments: dict[str, Any],
        authorized: bool,
        result_summary: dict[str, Any],
        latency_ms: int,
    ) -> None:
        # Mask any approval_token before storing tool invocation arguments
        safe_args = {
            k: ("[REDACTED]" if "token" in k.lower() or "secret" in k.lower() else v) for k, v in arguments.items()
        }
        self.session.add(
            ToolInvocation(
                execution_id=caller.execution_id,
                tool_name=tool_name,
                risk_level=risk_level,
                arguments=safe_args,
                result_summary=result_summary,
                authorized=authorized,
                latency_ms=latency_ms,
            )
        )
        await self.session.flush()

    async def _dispatch(self, tool_name: str, args: BaseModel, caller: CallerContext) -> dict[str, Any]:
        if tool_name == "search_incident_logs":
            assert isinstance(args, SearchIncidentLogsInput)
            return await self._search_incident_logs(args)
        if tool_name == "get_service_health":
            assert isinstance(args, GetServiceHealthInput)
            return await self._get_service_health(args)
        if tool_name == "query_metrics":
            assert isinstance(args, QueryMetricsInput)
            return await self._query_metrics(args)
        if tool_name == "inspect_trace":
            assert isinstance(args, InspectTraceInput)
            return await self._inspect_trace(args)
        if tool_name == "search_runbooks":
            assert isinstance(args, SearchRunbooksInput)
            return self._search_runbooks(args)
        if tool_name == "get_service_dependencies":
            assert isinstance(args, GetServiceDependenciesInput)
            return await self._get_service_dependencies(args)
        if tool_name == "create_remediation_plan":
            assert isinstance(args, CreateRemediationPlanInput)
            return await self._create_remediation_plan(args)
        if tool_name == "request_human_approval":
            assert isinstance(args, RequestHumanApprovalInput)
            return await self._request_human_approval(args, caller)
        if tool_name == "execute_safe_simulation":
            assert isinstance(args, ExecuteSafeSimulationInput)
            return await self._execute_safe_simulation(args, caller)
        if tool_name == "verify_service_recovery":
            assert isinstance(args, VerifyServiceRecoveryInput)
            return await self._verify_service_recovery(args)
        raise MCPToolError("UNKNOWN_TOOL", f"Unhandled tool: {tool_name}")

    # -----------------------------------------------------------------------
    # Read-Only Tool Implementations (LOW Risk)
    # -----------------------------------------------------------------------

    async def _search_incident_logs(self, args: SearchIncidentLogsInput) -> dict[str, Any]:
        stmt = select(LogEntry, Service.name).join(Service, LogEntry.service_id == Service.id)
        if args.incident_id:
            stmt = stmt.where(LogEntry.incident_id == args.incident_id)
        if args.service_name:
            stmt = stmt.where(Service.name == args.service_name)
        if args.level:
            stmt = stmt.where(LogEntry.level == args.level)

        rows = (await self.session.execute(stmt.order_by(LogEntry.observed_at.desc()).limit(args.limit))).all()

        logs: list[dict[str, Any]] = []
        q_lower = args.query.lower() if args.query else None
        for entry, svc_name in rows:
            clean_msg = redact_sensitive_text(entry.message)
            if q_lower and q_lower not in clean_msg.lower():
                continue
            logs.append(
                {
                    "log_id": entry.id,
                    "service": svc_name,
                    "level": entry.level,
                    "trace_id": entry.trace_id,
                    "message": clean_msg,
                    "observed_at": entry.observed_at.isoformat(),
                    "attributes": entry.attributes,
                }
            )
        return {"count": len(logs), "logs": logs}

    async def _get_service_health(self, args: GetServiceHealthInput) -> dict[str, Any]:
        svc = (
            await self.session.execute(select(Service).where(Service.name == args.service_name))
        ).scalar_one_or_none()
        if svc is None:
            return {"found": False, "service_name": args.service_name, "health_status": "unknown"}
        return {
            "found": True,
            "service_id": svc.id,
            "service_name": svc.name,
            "tier": svc.tier,
            "health_status": svc.health_status,
            "metadata": svc.service_metadata,
        }

    async def _query_metrics(self, args: QueryMetricsInput) -> dict[str, Any]:
        if args.metric_name and args.metric_name not in ALLOWED_METRICS:
            raise MCPToolError(
                "DISALLOWED_METRIC",
                f"Metric '{args.metric_name}' is not in the allowlisted metric catalog.",
            )
        svc = (
            await self.session.execute(select(Service).where(Service.name == args.service_name))
        ).scalar_one_or_none()
        if svc is None:
            return {"service_name": args.service_name, "series": {}, "point_count": 0}

        cutoff = datetime.now(UTC) - timedelta(minutes=args.window_minutes)
        stmt = select(MetricPoint).where(
            MetricPoint.service_id == svc.id,
            MetricPoint.observed_at >= cutoff,
        )
        if args.metric_name:
            stmt = stmt.where(MetricPoint.metric_name == args.metric_name)
        points = (await self.session.execute(stmt.order_by(MetricPoint.observed_at.asc()).limit(500))).scalars().all()

        series: dict[str, list[dict[str, Any]]] = {}
        for pt in points:
            series.setdefault(pt.metric_name, []).append(
                {"value": pt.value, "observed_at": pt.observed_at.isoformat(), "labels": pt.labels}
            )
        latest = {name: vals[-1]["value"] for name, vals in series.items() if vals}
        return {
            "service_name": svc.name,
            "point_count": len(points),
            "latest": latest,
            "series": series,
        }

    async def _inspect_trace(self, args: InspectTraceInput) -> dict[str, Any]:
        stmt = (
            select(TraceSpan, Service.name)
            .join(Service, TraceSpan.service_id == Service.id)
            .where(TraceSpan.trace_id == args.trace_id)
            .order_by(TraceSpan.started_at.asc())
        )
        rows = (await self.session.execute(stmt)).all()
        spans = [
            {
                "span_id": sp.span_id,
                "parent_span_id": sp.parent_span_id,
                "service": svc_name,
                "operation": sp.operation,
                "duration_ms": sp.duration_ms,
                "status_code": sp.status_code,
                "started_at": sp.started_at.isoformat(),
            }
            for sp, svc_name in rows
        ]
        failing_spans = [s for s in spans if s["status_code"] not in ("OK", "200")]
        return {
            "trace_id": args.trace_id,
            "span_count": len(spans),
            "spans": spans,
            "failing_spans": failing_spans,
        }

    def _search_runbooks(self, args: SearchRunbooksInput) -> dict[str, Any]:
        res = self.retriever.search(
            args.query,
            mode=args.mode,
            top_k=args.top_k,
            service_scope=args.service_scope,
            active_only=True,
        )
        return {
            "query": res.query,
            "mode": res.mode,
            "latency_ms": res.latency_ms,
            "passages": [
                {
                    "chunk_id": p.chunk_id,
                    "document_id": p.document_id,
                    "title": p.title,
                    "version": p.version,
                    "section": p.section,
                    "service_scope": p.service_scope,
                    "citation_label": p.citation_label,
                    "score": p.score,
                    "content": p.content,
                }
                for p in res.passages
            ],
        }

    async def _get_service_dependencies(self, args: GetServiceDependenciesInput) -> dict[str, Any]:
        services = (await self.session.execute(select(Service))).scalars().all()
        id_to_name = {s.id: s.name for s in services}
        deps = (await self.session.execute(select(ServiceDependency))).scalars().all()

        graph = nx.DiGraph()
        for s in services:
            graph.add_node(s.name, tier=s.tier, health=s.health_status)
        for d in deps:
            src = id_to_name.get(d.source_service_id)
            tgt = id_to_name.get(d.target_service_id)
            if src and tgt:
                graph.add_edge(src, tgt, type=d.dependency_type, criticality=d.criticality)

        if args.service_name not in graph:
            return {
                "service_name": args.service_name,
                "found": False,
                "upstream_callers": [],
                "downstream_dependencies": [],
                "blast_radius_services": [],
            }

        downstream = sorted(
            set(nx.single_source_shortest_path_length(graph, args.service_name, cutoff=args.max_depth))
            - {args.service_name}
        )
        upstream = sorted(
            set(nx.single_source_shortest_path_length(graph.reverse(), args.service_name, cutoff=args.max_depth))
            - {args.service_name}
        )
        return {
            "service_name": args.service_name,
            "found": True,
            "upstream_callers": upstream,
            "downstream_dependencies": downstream,
            "blast_radius_services": sorted(set(upstream) | {args.service_name}),
        }

    # -----------------------------------------------------------------------
    # Advisory & Governance Write Tools
    # -----------------------------------------------------------------------

    async def _create_remediation_plan(self, args: CreateRemediationPlanInput) -> dict[str, Any]:
        risk_order = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
        classified_steps: list[dict[str, Any]] = []
        max_risk = "LOW"

        for step in args.steps:
            policy = classify_action_risk(step.action_type)
            if risk_order[policy.risk_level] > risk_order[max_risk]:
                max_risk = policy.risk_level
            classified_steps.append(
                {
                    **step.model_dump(),
                    "risk_level": policy.risk_level,
                    "requires_human_approval": policy.requires_human_approval,
                    "requires_four_eyes": policy.requires_four_eyes,
                    "reversible": policy.reversible,
                }
            )

        plan = RemediationPlan(
            incident_id=args.incident_id,
            version=1,
            max_risk_level=max_risk,
            steps=classified_steps,
            rollback_plan=args.rollback_plan,
            prerequisites=args.prerequisites,
            status="blocked_critical" if max_risk == "CRITICAL" else "draft",
        )
        self.session.add(plan)
        await self.session.flush()
        return {
            "plan_id": plan.id,
            "incident_id": plan.incident_id,
            "max_risk_level": plan.max_risk_level,
            "status": plan.status,
            "steps": classified_steps,
        }

    async def _request_human_approval(self, args: RequestHumanApprovalInput, caller: CallerContext) -> dict[str, Any]:
        action_policy = classify_action_risk(args.action_type)
        if action_policy.risk_level == "CRITICAL":
            await append_audit_event(
                self.session,
                event_type="APPROVAL_REQUEST_BLOCKED_CRITICAL",
                actor_id=caller.actor_id,
                actor_role=",".join(sorted(caller.roles)),
                resource_type="remediation_plan",
                resource_id=args.plan_id,
                outcome="denied",
                details={"action_type": args.action_type},
            )
            raise MCPToolError(
                "CRITICAL_ACTION_PROHIBITED",
                f"Action '{args.action_type}' is classified CRITICAL and cannot be approved.",
            )

        _, digest = canonical_args_hash(args.arguments)
        nonce = secrets.token_hex(16)
        idempotency_key = f"appr-{secrets.token_hex(12)}"
        expires_at = datetime.now(UTC) + timedelta(seconds=args.ttl_seconds)

        req = ApprovalRequest(
            plan_id=args.plan_id,
            incident_id=args.incident_id,
            action_type=args.action_type,
            risk_level=action_policy.risk_level,
            canonical_args=args.arguments,
            args_sha256=digest,
            nonce=nonce,
            idempotency_key=idempotency_key,
            status="pending",
            requested_by=None if caller.is_agent else caller.actor_id,
            expires_at=expires_at,
        )
        self.session.add(req)
        await self.session.flush()

        await append_audit_event(
            self.session,
            event_type="APPROVAL_REQUESTED",
            actor_id=caller.actor_id,
            actor_role=",".join(sorted(caller.roles)),
            resource_type="approval_request",
            resource_id=req.id,
            outcome="pending",
            details={
                "action_type": req.action_type,
                "risk_level": req.risk_level,
                "args_sha256": digest,
                "expires_at": expires_at.isoformat(),
            },
        )
        return {
            "approval_id": req.id,
            "status": req.status,
            "action_type": req.action_type,
            "risk_level": req.risk_level,
            "args_sha256": digest,
            "idempotency_key": idempotency_key,
            "expires_at": expires_at.isoformat(),
        }

    # -----------------------------------------------------------------------
    # State-Changing Tool (Fail-Closed Execution Gate)
    # -----------------------------------------------------------------------

    async def _execute_safe_simulation(self, args: ExecuteSafeSimulationInput, caller: CallerContext) -> dict[str, Any]:
        action_policy = classify_action_risk(args.action_type)
        if action_policy.risk_level == "CRITICAL":
            raise MCPToolError(
                "CRITICAL_ACTION_PROHIBITED",
                f"Action '{args.action_type}' is unconditionally prohibited.",
            )

        stmt = select(ApprovalRequest).where(ApprovalRequest.id == args.approval_id)
        req = (await self.session.execute(stmt)).scalar_one_or_none()
        if req is None:
            raise MCPToolError("APPROVAL_NOT_FOUND", "Approval record not found.")
        if req.status != "approved":
            raise MCPToolError(
                "APPROVAL_NOT_ACTIVE",
                f"Approval is in state '{req.status}'; expected 'approved'.",
            )

        now = datetime.now(UTC)
        exp = req.expires_at if req.expires_at.tzinfo else req.expires_at.replace(tzinfo=UTC)
        if now > exp:
            req.status = "expired"
            await self.session.flush()
            raise MCPToolError("APPROVAL_EXPIRED", "Approval token has expired.")

        if req.action_type != args.action_type:
            raise MCPToolError("ACTION_MISMATCH", "Approval does not authorize this action_type.")

        _, incoming_digest = canonical_args_hash(args.arguments)
        if not hmac.compare_digest(req.args_sha256, incoming_digest):
            raise MCPToolError("ARGUMENT_TAMPERED", "Arguments do not match approved args_sha256.")

        if req.idempotency_key != args.idempotency_key:
            raise MCPToolError("IDEMPOTENCY_MISMATCH", "Idempotency key does not match approval.")

        settings = get_settings()
        expected_sig = compute_approval_hmac(
            approval_id=req.id,
            incident_id=req.incident_id,
            action_type=req.action_type,
            args_sha256=req.args_sha256,
            nonce=req.nonce,
            approver_id=req.decided_by or "",
            expires_at_epoch=int(exp.timestamp()),
            secret=settings.APPROVAL_HMAC_SECRET,
        )
        if not req.signature_hmac or not hmac.compare_digest(expected_sig, args.approval_token):
            raise MCPToolError("INVALID_SIGNATURE", "Approval token signature verification failed.")

        # Mark single-use approval consumed before applying simulated change
        req.status = "consumed"
        req.consumed_at = now
        await self.session.flush()

        target_service = str(args.arguments.get("service") or args.arguments.get("target_service") or "")
        if target_service:
            svc = (
                await self.session.execute(select(Service).where(Service.name == target_service))
            ).scalar_one_or_none()
            if svc is not None:
                svc.health_status = "recovering"

        await append_audit_event(
            self.session,
            event_type="SIMULATED_REMEDIATION_EXECUTED",
            actor_id=caller.actor_id,
            actor_role=",".join(sorted(caller.roles)),
            resource_type="approval_request",
            resource_id=req.id,
            outcome="executed",
            details={"action_type": req.action_type, "target_service": target_service},
        )
        return {
            "executed": True,
            "approval_id": req.id,
            "action_type": req.action_type,
            "target_service": target_service,
            "simulated_environment": True,
            "executed_at": now.isoformat(),
        }

    # -----------------------------------------------------------------------
    # Verification Tool (Before vs. After Quantitative Comparison)
    # -----------------------------------------------------------------------

    async def _verify_service_recovery(self, args: VerifyServiceRecoveryInput) -> dict[str, Any]:
        metrics_data = await self._query_metrics(QueryMetricsInput(service_name=args.service_name, window_minutes=15))
        after_metrics: dict[str, float] = {k: float(v) for k, v in (metrics_data.get("latest") or {}).items()}
        before = args.before_metrics

        if not after_metrics:
            verdict = "unverified_no_telemetry"
            score = 0.0
        elif not before:
            err = after_metrics.get("error_rate_pct", 0.0)
            lat = after_metrics.get("latency_p99_ms", 0.0)
            if err <= 1.0 and lat <= 300.0:
                verdict, score = "resolved", 1.0
            elif err <= 5.0:
                verdict, score = "partial_recovery", 0.5
            else:
                verdict, score = "failed", 0.0
        else:
            improvements = 0
            checked = 0
            regressed = False
            for metric_name, before_val in before.items():
                if metric_name not in after_metrics or before_val <= 0:
                    continue
                checked += 1
                after_val = after_metrics[metric_name]
                if after_val <= before_val * 0.6:
                    improvements += 1
                elif after_val > before_val * 1.15:
                    regressed = True
            if checked == 0:
                verdict, score = "unverified_no_overlap", 0.0
            elif regressed:
                verdict, score = "failed", 0.0
            elif improvements == checked:
                verdict, score = "resolved", 1.0
            elif improvements > 0:
                verdict, score = "partial_recovery", round(improvements / checked, 2)
            else:
                verdict, score = "failed", 0.0

        run = VerificationRun(
            incident_id=args.incident_id,
            before_metrics=before,
            after_metrics=after_metrics,
            verdict=verdict,
            recovery_score=score,
        )
        self.session.add(run)
        await self.session.flush()
        return {
            "verification_id": run.id,
            "service_name": args.service_name,
            "before_metrics": before,
            "after_metrics": after_metrics,
            "verdict": verdict,
            "recovery_score": score,
        }
