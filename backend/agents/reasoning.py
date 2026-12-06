"""LLM-assisted reasoning agents (E: Root Cause Analysis, F: Remediation Planning,
I: Final Reporting) paired with deterministic citation verification and safe fallbacks.
"""

from __future__ import annotations

import json
from typing import Any

from backend.agents.schemas import (
    ConfirmedFact,
    FinalIncidentReport,
    PlannedRemediationStep,
    RemediationPlanDraft,
    RootCauseAnalysisOutput,
    RootCauseHypothesis,
)
from backend.core.llm import LLMError, LocalLLMClient
from backend.core.logging import get_logger
from backend.mcp.schemas import classify_action_risk

logger = get_logger("opspilot.agents.reasoning")

_CATEGORY_TO_ACTION: dict[str, tuple[str, str, str]] = {
    "database_pool_exhaustion": (
        "scale_db_connection_pool",
        "Expand PgBouncer/PostgreSQL connection pool and clear orphaned idle-in-transaction sessions.",
        "Revert connection pool to baseline max_pool_size=20 if DB memory exceeds 90%.",
    ),
    "api_latency": (
        "toggle_sim_circuit_breaker",
        "Enable circuit breaker on degraded upstream route to halt retry amplification.",
        "Disable circuit breaker override after downstream p99 remains below SLO for 3 minutes.",
    ),
    "payment_service_failure": (
        "rollback_sim_deployment",
        "Roll back payment-service to last known-good version to clear ledger deadlock regression.",
        "Pause checkout writes and enter maintenance mode if schema mismatch appears.",
    ),
    "authentication_failure": (
        "rotate_sim_auth_keys",
        "Rotate JWT signing keys in dual-key grace mode and refresh api-gateway JWKS cache.",
        "Keep previous kid active in dual-key mode until all valid sessions expire.",
    ),
    "message_queue_backlog": (
        "drain_sim_dlq",
        "Quarantine poison-pill messages into DLQ and resume notification-service consumers.",
        "Pause DLQ replay if downstream webhook error rate exceeds 5%.",
    ),
    "memory_exhaustion": (
        "restart_sim_service",
        "Gracefully restart OOM-looping service container and clear unbounded in-process caches.",
        "Escalate to rollback_sim_deployment if RSS exceeds 80% within 5 minutes of restart.",
    ),
    "cache_saturation": (
        "clear_sim_cache",
        "Evict expired session prefixes in valkey-cache and enforce allkeys-lru eviction.",
        "Monitor postgres-primary read load and throttle cache warmups if CPU > 80%.",
    ),
    "dependency_failure": (
        "restart_sim_service",
        "Restart degraded downstream inventory-service workers to restore reservation endpoints.",
        "Enable circuit breaker backorder fallback on payment-service if errors persist.",
    ),
    "network_timeout": (
        "reset_sim_network_policy",
        "Clear injected network latency/packet-loss policy and restore inter-service connectivity.",
        "Engage api-gateway traffic rerouting if packet loss persists.",
    ),
}


# ---------------------------------------------------------------------------
# Deterministic Citation Verifier (Anti-Hallucination Guardrail)
# ---------------------------------------------------------------------------


def verify_rca_citations(
    rca: RootCauseAnalysisOutput,
    *,
    valid_evidence_ids: set[str],
) -> tuple[RootCauseAnalysisOutput, list[str]]:
    """Verify every cited evidence ID exists in actual MCP tool outputs.

    Strips fabricated IDs and returns (sanitized_rca, list_of_invalid_ids).
    """
    invalid_ids: list[str] = []
    clean_facts: list[ConfirmedFact] = []
    for fact in rca.confirmed_facts:
        kept = [eid for eid in fact.evidence_ids if eid in valid_evidence_ids]
        bad = [eid for eid in fact.evidence_ids if eid not in valid_evidence_ids]
        invalid_ids.extend(bad)
        if kept:
            clean_facts.append(
                ConfirmedFact(
                    statement=fact.statement,
                    evidence_ids=kept,
                    source_type=fact.source_type,
                )
            )

    clean_causes: list[RootCauseHypothesis] = []
    for hyp in rca.probable_causes:
        kept = [eid for eid in hyp.supporting_evidence_ids if eid in valid_evidence_ids]
        bad = [eid for eid in hyp.supporting_evidence_ids if eid not in valid_evidence_ids]
        invalid_ids.extend(bad)
        clean_causes.append(
            RootCauseHypothesis(
                rank=hyp.rank,
                root_cause=hyp.root_cause,
                affected_service=hyp.affected_service,
                confidence=hyp.confidence if kept else min(hyp.confidence, 0.35),
                supporting_evidence_ids=kept,
                reasoning=hyp.reasoning,
            )
        )

    sanitized = RootCauseAnalysisOutput(
        confirmed_facts=clean_facts,
        probable_causes=clean_causes,
        missing_evidence=list(rca.missing_evidence),
        abstained=rca.abstained,
        abstention_reason=rca.abstention_reason,
    )
    return sanitized, sorted(set(invalid_ids))


# ---------------------------------------------------------------------------
# Agent E: Root Cause Analysis Agent (Local LLM + Deterministic Fallback)
# ---------------------------------------------------------------------------


def _deterministic_rca(
    *,
    intake: dict[str, Any],
    log_intel: dict[str, Any],
    knowledge: dict[str, Any],
    dependency: dict[str, Any],
) -> RootCauseAnalysisOutput:
    """Evidence-grounded deterministic RCA used when offline, in demo mode, or on LLM timeout."""
    facts: list[ConfirmedFact] = []
    missing: list[str] = []

    sample_logs = log_intel.get("sample_logs") or []
    error_logs = [lg for lg in sample_logs if str(lg.get("level", "")).upper() in ("ERROR", "CRITICAL")]
    if error_logs:
        facts.append(
            ConfirmedFact(
                statement=(
                    f"Observed {log_intel['error_count']} error log(s) for "
                    f"{intake['primary_service']}; top pattern: "
                    f"{(log_intel.get('top_patterns') or [{}])[0].get('template', 'N/A')}"
                ),
                evidence_ids=[str(lg["log_id"]) for lg in error_logs[:3]],
                source_type="log",
            )
        )
    else:
        missing.append("No ERROR or CRITICAL logs found for the incident or primary service.")

    latest_metrics: dict[str, Any] = log_intel.get("latest_metrics") or {}
    if latest_metrics:
        metric_summary = ", ".join(f"{k}={v}" for k, v in sorted(latest_metrics.items()))
        facts.append(
            ConfirmedFact(
                statement=f"Latest observed metrics on {intake['primary_service']}: {metric_summary}.",
                evidence_ids=[f"metric:{intake['primary_service']}:{k}" for k in sorted(latest_metrics)],
                source_type="metric",
            )
        )
    else:
        missing.append("No recent time-series metric points recorded for the primary service.")

    trace_summary = log_intel.get("trace_summary") or {}
    failing_spans = trace_summary.get("failing_spans") or []
    if failing_spans:
        leaf = failing_spans[-1]
        facts.append(
            ConfirmedFact(
                statement=(
                    f"Distributed trace {trace_summary['trace_id']} failed at "
                    f"{leaf['service']}::{leaf['operation']} ({leaf['status_code']}, {leaf['duration_ms']} ms)."
                ),
                evidence_ids=[f"trace:{trace_summary['trace_id']}"],
                source_type="trace",
            )
        )

    passages = knowledge.get("passages") or []
    if passages:
        facts.append(
            ConfirmedFact(
                statement=(
                    f"Matched operational runbook '{passages[0]['title']}' (section: {passages[0]['section']})."
                ),
                evidence_ids=[str(passages[0]["chunk_id"])],
                source_type="runbook",
            )
        )
    else:
        missing.append("No matching runbook retrieved from the knowledge base.")

    # Abstain honestly when zero telemetry evidence (no error logs, no metrics, no failing traces)
    has_telemetry = bool(error_logs or latest_metrics or failing_spans)
    if not has_telemetry:
        return RootCauseAnalysisOutput(
            confirmed_facts=facts,
            probable_causes=[],
            missing_evidence=missing + ["Insufficient telemetry to confirm an active failure or isolate a root cause."],
            abstained=True,
            abstention_reason="Abstained due to missing logs, metrics, and failing trace evidence.",
        )

    # Identify likely root service (prefer leaf failing trace service if present)
    root_service = str(failing_spans[-1]["service"]) if failing_spans else str(intake["primary_service"])
    all_supporting_ids = [eid for f in facts for eid in f.evidence_ids]
    confidence = min(0.92, 0.55 + 0.12 * len(facts))

    causes = [
        RootCauseHypothesis(
            rank=1,
            root_cause=(
                f"{intake['category'].replace('_', ' ').title()} affecting {root_service} "
                f"(blast radius: {dependency.get('blast_radius_count', 1)} service(s))."
            ),
            affected_service=root_service,
            confidence=round(confidence, 2),
            supporting_evidence_ids=all_supporting_ids[:6],
            reasoning=(
                f"Correlated {len(facts)} confirmed evidence source(s). {dependency.get('propagation_explanation', '')}"
            ),
        )
    ]
    return RootCauseAnalysisOutput(
        confirmed_facts=facts,
        probable_causes=causes,
        missing_evidence=missing,
        abstained=False,
    )


async def run_root_cause_analysis(
    *,
    intake: dict[str, Any],
    log_intel: dict[str, Any],
    knowledge: dict[str, Any],
    dependency: dict[str, Any],
    llm_client: LocalLLMClient | None = None,
    use_llm: bool = False,
    retry_feedback: str | None = None,
) -> tuple[RootCauseAnalysisOutput, str, dict[str, Any]]:
    """Produce structured RCA using local LLM when enabled, with deterministic fallback."""
    if use_llm and llm_client is not None:
        valid_ids = _collect_valid_evidence_ids(intake, log_intel, knowledge)
        context_blob = {
            "incident": intake,
            "log_intelligence": {
                "total_logs": log_intel.get("total_logs"),
                "error_count": log_intel.get("error_count"),
                "top_patterns": log_intel.get("top_patterns"),
                "sample_logs": log_intel.get("sample_logs", [])[:5],
                "latest_metrics": log_intel.get("latest_metrics"),
                "trace_summary": log_intel.get("trace_summary"),
            },
            "runbooks": [
                {
                    "chunk_id": p["chunk_id"],
                    "title": p["title"],
                    "section": p["section"],
                    "content": p["content"][:500],
                }
                for p in (knowledge.get("passages") or [])[:3]
            ],
            "dependency_analysis": dependency,
            "allowed_evidence_ids": sorted(valid_ids),
        }
        system_prompt = (
            "You are OpsPilot AI's Root Cause Analysis Agent. "
            "Strictly distinguish Confirmed Facts from Probable Causes and Missing Evidence. "
            "You may ONLY cite evidence IDs present in `allowed_evidence_ids`. "
            "Never fabricate logs, metrics, or citations. If telemetry is missing, set abstained=true."
        )
        user_prompt = json.dumps(context_blob, separators=(",", ":"))
        if retry_feedback:
            user_prompt += f"\n\nCORRECTION REQUIRED: {retry_feedback}"

        try:
            rca, telemetry = await llm_client.generate_structured(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                response_schema=RootCauseAnalysisOutput,
                temperature=0.0,
            )
            return (
                rca,
                "llm",
                {
                    "model_name": telemetry.model_name,
                    "latency_ms": telemetry.latency_ms,
                    "prompt_tokens": telemetry.prompt_tokens,
                    "completion_tokens": telemetry.completion_tokens,
                },
            )
        except LLMError as exc:
            logger.warning("rca_llm_failed_using_deterministic_fallback", reason=str(exc))

    fallback = _deterministic_rca(
        intake=intake,
        log_intel=log_intel,
        knowledge=knowledge,
        dependency=dependency,
    )
    return fallback, "deterministic_fallback", {"model_name": None, "latency_ms": 0}


def _collect_valid_evidence_ids(
    intake: dict[str, Any],
    log_intel: dict[str, Any],
    knowledge: dict[str, Any],
) -> set[str]:
    valid: set[str] = set(log_intel.get("evidence_log_ids") or [])
    valid.update(knowledge.get("chunk_ids") or [])
    primary = str(intake.get("primary_service") or "")
    for metric_name in (log_intel.get("latest_metrics") or {}).keys():
        valid.add(f"metric:{primary}:{metric_name}")
    for tid in log_intel.get("trace_ids") or []:
        valid.add(f"trace:{tid}")
    return valid


# ---------------------------------------------------------------------------
# Agent F: Remediation Planning Agent (Grounded + Static Risk Classification)
# ---------------------------------------------------------------------------


def run_remediation_planning(
    *,
    intake: dict[str, Any],
    rca: RootCauseAnalysisOutput,
    knowledge: dict[str, Any],
) -> RemediationPlanDraft:
    """Draft step-by-step remediation grounded in retrieved runbooks and static risk registry."""
    if rca.abstained or not rca.probable_causes:
        return RemediationPlanDraft(
            summary="No automated remediation proposed; manual diagnostic evidence gathering required.",
            steps=[],
            prerequisites=["Collect missing service logs, traces, and metrics before taking action."],
            rollback_plan={},
            manual_investigation_only=True,
        )

    top_cause = rca.probable_causes[0]
    category = str(intake.get("category") or "general_degradation")
    passages = knowledge.get("passages") or []
    runbook_id = str(passages[0]["chunk_id"]) if passages else None

    if category not in _CATEGORY_TO_ACTION:
        return RemediationPlanDraft(
            summary=f"Manual SRE review required for unmapped failure category '{category}'.",
            steps=[],
            prerequisites=["Review confirmed facts and runbook citations manually."],
            rollback_plan={},
            manual_investigation_only=True,
        )

    action_type, expected_outcome, rollback_desc = _CATEGORY_TO_ACTION[category]
    policy = classify_action_risk(action_type)

    step = PlannedRemediationStep(
        order=1,
        action_type=action_type,
        target_service=top_cause.affected_service,
        parameters={"service": top_cause.affected_service, "reason": category},
        expected_outcome=expected_outcome,
        runbook_citation_id=runbook_id,
    )
    return RemediationPlanDraft(
        summary=(
            f"Proposed {policy.risk_level}-risk simulated remediation '{action_type}' "
            f"for {top_cause.affected_service} (human approval required)."
        ),
        steps=[step],
        prerequisites=[
            f"Verify current health of {top_cause.affected_service} and blast-radius services.",
            "Confirm explicit SRE human approval before executing simulated change.",
        ],
        rollback_plan={
            "strategy": rollback_desc,
            "target_service": top_cause.affected_service,
            "reversible": policy.reversible,
        },
        manual_investigation_only=False,
    )


# ---------------------------------------------------------------------------
# Agent I: Final Reporting Agent (Executive Summary + Technical Report)
# ---------------------------------------------------------------------------


def run_final_reporting(
    *,
    incident_id: str,
    intake: dict[str, Any],
    rca: RootCauseAnalysisOutput,
    dependency: dict[str, Any],
    plan_draft: dict[str, Any],
    governance: dict[str, Any],
    verification: dict[str, Any] | None,
    reasoning_mode: str,
) -> FinalIncidentReport:
    """Compile a structured executive summary and technical investigation report."""
    top_cause = rca.probable_causes[0] if rca.probable_causes else None
    confidence = top_cause.confidence if top_cause else 0.0
    root_summary = (
        top_cause.root_cause
        if top_cause
        else (rca.abstention_reason or "Root cause could not be established from available evidence.")
    )
    gov_status = str(governance.get("decision") or "unknown")
    ver_verdict = str(verification["verdict"]) if verification else None

    citations = sorted(
        {eid for fact in rca.confirmed_facts for eid in fact.evidence_ids}
        | {eid for hyp in rca.probable_causes for eid in hyp.supporting_evidence_ids}
    )

    exec_summary = (
        f"Incident '{intake['title']}' ({intake['severity'].upper()}) impacting "
        f"{intake['primary_service']}. "
        f"{'ABSTAINED: ' if rca.abstained else 'Primary diagnosis: '}{root_summary} "
        f"(confidence={confidence:.2f}). Governance outcome: {gov_status}."
    )

    facts_md = (
        "\n".join(
            f"- **{f.source_type.upper()}**: {f.statement} *(citations: {', '.join(f.evidence_ids)})*"
            for f in rca.confirmed_facts
        )
        or "- None confirmed."
    )

    missing_md = "\n".join(f"- {m}" for m in rca.missing_evidence) or "- None identified."
    blocked_md = "\n".join(f"- {r}" for r in (governance.get("blocked_reasons") or []))

    tech_md = (
        f"# Technical Incident Investigation Report\n\n"
        f"- **Incident ID:** `{incident_id}`\n"
        f"- **Primary Service:** `{intake['primary_service']}`\n"
        f"- **Blast Radius:** {', '.join(dependency.get('blast_radius_services') or [intake['primary_service']])}\n"
        f"- **Reasoning Mode:** `{reasoning_mode}`\n"
        f"- **Governance Status:** `{gov_status}`\n"
        f"- **Verification Verdict:** `{ver_verdict or 'pending_remediation'}`\n\n"
        f"## Confirmed Facts\n{facts_md}\n\n"
        f"## Ranked Root Cause\n- {root_summary} (confidence: {confidence:.2f})\n\n"
        f"## Missing Evidence\n{missing_md}\n\n"
        f"## Remediation Summary\n- {plan_draft.get('summary', 'None')}\n"
    )
    if blocked_md:
        tech_md += f"\n## Security Blocks\n{blocked_md}\n"

    return FinalIncidentReport(
        incident_id=incident_id,
        executive_summary=exec_summary,
        technical_report_markdown=tech_md,
        root_cause_summary=root_summary,
        confidence=confidence,
        abstained=rca.abstained,
        governance_status=gov_status,
        verification_verdict=ver_verdict,
        evidence_citations=citations,
        reasoning_mode=reasoning_mode,
    )
