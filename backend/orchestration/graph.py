"""Stateful LangGraph multi-agent orchestration for OpsPilot AI.

Orchestrates all 9 specialized agents with:
- Deterministic vs. LLM boundary enforcement
- Conditional edges (injection reject, bounded 1-retry citation audit, HITL pause)
- Durable checkpointing keyed by thread_id = incident_id
- Hard recursion_limit=12 preventing uncontrolled loops
- Full DB execution timeline persistence into agent_executions
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any, Literal

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from backend.agents.deterministic import (
    run_dependency_analysis,
    run_incident_intake,
    run_knowledge_retrieval,
    run_log_intelligence,
    run_security_governance,
    run_verification_agent,
)
from backend.agents.reasoning import (
    _collect_valid_evidence_ids,
    run_final_reporting,
    run_remediation_planning,
    run_root_cause_analysis,
    verify_rca_citations,
)
from backend.agents.schemas import RootCauseAnalysisOutput
from backend.core.llm import LocalLLMClient
from backend.core.logging import get_logger
from backend.database.models import AgentExecution, Incident
from backend.mcp.gateway import CallerContext, MCPToolGateway
from backend.orchestration.state import IncidentInvestigationState
from backend.retrieval.hybrid import HybridRetriever

logger = get_logger("opspilot.orchestration")


class IncidentOrchestrator:
    """Compiles and runs OpsPilot AI's bounded LangGraph StateGraph per incident."""

    def __init__(
        self,
        session: AsyncSession,
        *,
        retriever: HybridRetriever | None = None,
        llm_client: LocalLLMClient | None = None,
        checkpointer: MemorySaver | None = None,
    ) -> None:
        self.session = session
        self.gateway = MCPToolGateway(session, retriever=retriever)
        self.llm_client = llm_client
        self.checkpointer = checkpointer or MemorySaver()

    async def _log_step(
        self,
        *,
        incident_id: str,
        agent_name: str,
        started_at: datetime,
        latency_ms: int,
        status: str,
        output_summary: dict[str, Any],
        model_name: str | None = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
    ) -> str:
        row = AgentExecution(
            incident_id=incident_id,
            thread_id=incident_id,
            agent_name=agent_name,
            status=status,
            model_name=model_name,
            latency_ms=latency_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            output_summary=output_summary,
            started_at=started_at,
            finished_at=datetime.now(UTC),
        )
        self.session.add(row)
        await self.session.flush()
        return row.id

    def _build_graph(self, caller: CallerContext):  # type: ignore[no-untyped-def]
        graph = StateGraph(IncidentInvestigationState)

        async def intake_node(state: IncidentInvestigationState) -> dict[str, Any]:
            t0 = time.perf_counter()
            started = datetime.now(UTC)
            intake = run_incident_intake(
                incident_id=state["incident_id"],
                title=state["title"],
                description=state.get("description"),
                severity=state.get("severity", "medium"),
                primary_service=state.get("primary_service"),
                raw_payload=state.get("raw_payload") or {},
            )
            ms = int((time.perf_counter() - t0) * 1000)
            flags = list(intake.get("security_flags") or [])
            await self._log_step(
                incident_id=state["incident_id"],
                agent_name="incident_intake",
                started_at=started,
                latency_ms=ms,
                status="flagged" if flags else "completed",
                output_summary={
                    "primary_service": intake["primary_service"],
                    "category": intake["category"],
                    "security_flags": flags,
                },
            )
            timeline = list(state.get("timeline") or [])
            timeline.append({"agent": "incident_intake", "latency_ms": ms, "flags": flags})
            return {
                "intake": intake,
                "security_flags": flags,
                "rca_retry_count": 0,
                "citation_audit_errors": [],
                "timeline": timeline,
            }

        async def log_intelligence_node(state: IncidentInvestigationState) -> dict[str, Any]:
            t0 = time.perf_counter()
            started = datetime.now(UTC)
            intake = state["intake"]
            exec_id = await self._log_step(
                incident_id=state["incident_id"],
                agent_name="log_intelligence",
                started_at=started,
                latency_ms=0,
                status="running",
                output_summary={},
            )
            scoped_caller = CallerContext(
                actor_id=caller.actor_id,
                roles=caller.roles,
                is_agent=True,
                execution_id=exec_id,
            )
            log_intel = await run_log_intelligence(
                self.gateway,
                scoped_caller,
                incident_id=state["incident_id"],
                primary_service=intake["primary_service"],
            )
            ms = int((time.perf_counter() - t0) * 1000)
            merged_flags = sorted(
                set(state.get("security_flags") or []) | set(log_intel.get("log_injection_flags") or [])
            )
            timeline = list(state.get("timeline") or [])
            timeline.append(
                {
                    "agent": "log_intelligence",
                    "latency_ms": ms,
                    "logs_analyzed": log_intel["total_logs"],
                    "errors": log_intel["error_count"],
                }
            )
            return {
                "log_intelligence": log_intel,
                "security_flags": merged_flags,
                "timeline": timeline,
            }

        async def knowledge_retrieval_node(state: IncidentInvestigationState) -> dict[str, Any]:
            t0 = time.perf_counter()
            started = datetime.now(UTC)
            intake = state["intake"]
            log_intel = state.get("log_intelligence") or {}
            top_pat = (log_intel.get("top_patterns") or [{}])[0].get("template", "")
            query = f"{intake['title']} {intake['description']} {top_pat}".strip()

            knowledge = await run_knowledge_retrieval(
                self.gateway,
                caller,
                query=query,
                primary_service=intake["primary_service"],
            )
            ms = int((time.perf_counter() - t0) * 1000)
            merged_flags = sorted(
                set(state.get("security_flags") or []) | set(knowledge.get("runbook_injection_flags") or [])
            )
            await self._log_step(
                incident_id=state["incident_id"],
                agent_name="knowledge_retrieval",
                started_at=started,
                latency_ms=ms,
                status="completed",
                output_summary={
                    "passages_found": len(knowledge.get("passages") or []),
                    "chunk_ids": knowledge.get("chunk_ids") or [],
                },
            )
            timeline = list(state.get("timeline") or [])
            timeline.append(
                {
                    "agent": "knowledge_retrieval",
                    "latency_ms": ms,
                    "passages": len(knowledge.get("passages") or []),
                }
            )
            return {
                "knowledge_retrieval": knowledge,
                "security_flags": merged_flags,
                "timeline": timeline,
            }

        async def dependency_analysis_node(state: IncidentInvestigationState) -> dict[str, Any]:
            t0 = time.perf_counter()
            started = datetime.now(UTC)
            intake = state["intake"]
            dep = await run_dependency_analysis(
                self.gateway,
                caller,
                primary_service=intake["primary_service"],
            )
            ms = int((time.perf_counter() - t0) * 1000)
            await self._log_step(
                incident_id=state["incident_id"],
                agent_name="dependency_analysis",
                started_at=started,
                latency_ms=ms,
                status="completed",
                output_summary={
                    "blast_radius_count": dep["blast_radius_count"],
                    "upstream": dep["upstream_callers"],
                    "downstream": dep["downstream_dependencies"],
                },
            )
            timeline = list(state.get("timeline") or [])
            timeline.append(
                {
                    "agent": "dependency_analysis",
                    "latency_ms": ms,
                    "blast_radius": dep["blast_radius_count"],
                }
            )
            return {"dependency_analysis": dep, "timeline": timeline}

        async def rca_node(state: IncidentInvestigationState) -> dict[str, Any]:
            t0 = time.perf_counter()
            started = datetime.now(UTC)
            retry_errors = state.get("citation_audit_errors") or []
            feedback = (
                f"Previous RCA cited invalid evidence IDs not present in telemetry: {retry_errors}. "
                "Remove all fabricated IDs and cite ONLY allowed_evidence_ids."
                if retry_errors
                else None
            )
            rca, mode, telemetry = await run_root_cause_analysis(
                intake=state["intake"],
                log_intel=state["log_intelligence"],
                knowledge=state["knowledge_retrieval"],
                dependency=state["dependency_analysis"],
                llm_client=self.llm_client,
                use_llm=bool(state.get("use_llm", False)),
                retry_feedback=feedback,
            )
            ms = int((time.perf_counter() - t0) * 1000)
            await self._log_step(
                incident_id=state["incident_id"],
                agent_name="root_cause_analysis",
                started_at=started,
                latency_ms=ms,
                status="completed",
                model_name=telemetry.get("model_name"),
                prompt_tokens=telemetry.get("prompt_tokens"),
                completion_tokens=telemetry.get("completion_tokens"),
                output_summary={
                    "reasoning_mode": mode,
                    "abstained": rca.abstained,
                    "facts_count": len(rca.confirmed_facts),
                    "hypotheses_count": len(rca.probable_causes),
                },
            )
            timeline = list(state.get("timeline") or [])
            timeline.append(
                {
                    "agent": "root_cause_analysis",
                    "latency_ms": ms,
                    "mode": mode,
                    "abstained": rca.abstained,
                }
            )
            return {
                "rca_output": rca.model_dump(),
                "reasoning_mode": mode,
                "timeline": timeline,
            }

        async def citation_audit_node(state: IncidentInvestigationState) -> dict[str, Any]:
            valid_ids = _collect_valid_evidence_ids(
                state["intake"],
                state["log_intelligence"],
                state["knowledge_retrieval"],
            )
            rca_model = RootCauseAnalysisOutput.model_validate(state["rca_output"])
            sanitized, bad_ids = verify_rca_citations(rca_model, valid_evidence_ids=valid_ids)
            retries = int(state.get("rca_retry_count") or 0)
            if bad_ids:
                retries += 1
            return {
                "rca_output": sanitized.model_dump(),
                "citation_audit_errors": bad_ids,
                "rca_retry_count": retries,
            }

        def route_after_citation_audit(
            state: IncidentInvestigationState,
        ) -> Literal["root_cause_analysis", "remediation_planning"]:
            bad = state.get("citation_audit_errors") or []
            retries = int(state.get("rca_retry_count") or 0)
            if bad and retries <= 1 and state.get("reasoning_mode") == "llm":
                return "root_cause_analysis"
            return "remediation_planning"

        async def remediation_planning_node(state: IncidentInvestigationState) -> dict[str, Any]:
            t0 = time.perf_counter()
            started = datetime.now(UTC)
            rca_model = RootCauseAnalysisOutput.model_validate(state["rca_output"])
            draft = run_remediation_planning(
                intake=state["intake"],
                rca=rca_model,
                knowledge=state["knowledge_retrieval"],
            )
            ms = int((time.perf_counter() - t0) * 1000)
            await self._log_step(
                incident_id=state["incident_id"],
                agent_name="remediation_planning",
                started_at=started,
                latency_ms=ms,
                status="completed",
                output_summary={
                    "step_count": len(draft.steps),
                    "manual_only": draft.manual_investigation_only,
                },
            )
            timeline = list(state.get("timeline") or [])
            timeline.append(
                {
                    "agent": "remediation_planning",
                    "latency_ms": ms,
                    "steps": len(draft.steps),
                }
            )
            return {"plan_draft": draft.model_dump(), "timeline": timeline}

        async def security_governance_node(state: IncidentInvestigationState) -> dict[str, Any]:
            t0 = time.perf_counter()
            started = datetime.now(UTC)
            rca_model = RootCauseAnalysisOutput.model_validate(state["rca_output"])
            gov = await run_security_governance(
                self.gateway,
                caller,
                incident_id=state["incident_id"],
                security_flags=list(state.get("security_flags") or []),
                plan_draft=state["plan_draft"],
                abstained=rca_model.abstained,
            )
            ms = int((time.perf_counter() - t0) * 1000)
            await self._log_step(
                incident_id=state["incident_id"],
                agent_name="security_governance",
                started_at=started,
                latency_ms=ms,
                status=gov["decision"],
                output_summary={
                    "decision": gov["decision"],
                    "approval_count": len(gov.get("approval_requests") or []),
                    "blocked_reasons": gov.get("blocked_reasons") or [],
                },
            )
            timeline = list(state.get("timeline") or [])
            timeline.append(
                {
                    "agent": "security_governance",
                    "latency_ms": ms,
                    "decision": gov["decision"],
                }
            )
            return {
                "governance": gov,
                "terminal_state": gov["decision"],
                "timeline": timeline,
            }

        async def verification_node(state: IncidentInvestigationState) -> dict[str, Any]:
            t0 = time.perf_counter()
            started = datetime.now(UTC)
            intake = state["intake"]
            before_metrics = {k: float(v) for k, v in (state["log_intelligence"].get("latest_metrics") or {}).items()}
            ver = await run_verification_agent(
                self.gateway,
                caller,
                incident_id=state["incident_id"],
                primary_service=intake["primary_service"],
                before_metrics=before_metrics,
            )
            ms = int((time.perf_counter() - t0) * 1000)
            await self._log_step(
                incident_id=state["incident_id"],
                agent_name="verification",
                started_at=started,
                latency_ms=ms,
                status="completed",
                output_summary={"verdict": ver["verdict"], "score": ver["recovery_score"]},
            )
            timeline = list(state.get("timeline") or [])
            timeline.append({"agent": "verification", "latency_ms": ms, "verdict": ver["verdict"]})
            return {"verification": ver, "timeline": timeline}

        async def final_reporting_node(state: IncidentInvestigationState) -> dict[str, Any]:
            t0 = time.perf_counter()
            started = datetime.now(UTC)
            rca_model = RootCauseAnalysisOutput.model_validate(state["rca_output"])
            report = run_final_reporting(
                incident_id=state["incident_id"],
                intake=state["intake"],
                rca=rca_model,
                dependency=state["dependency_analysis"],
                plan_draft=state["plan_draft"],
                governance=state["governance"],
                verification=state.get("verification"),
                reasoning_mode=state.get("reasoning_mode", "deterministic_fallback"),
            )
            ms = int((time.perf_counter() - t0) * 1000)
            await self._log_step(
                incident_id=state["incident_id"],
                agent_name="final_reporting",
                started_at=started,
                latency_ms=ms,
                status="completed",
                output_summary={
                    "confidence": report.confidence,
                    "governance_status": report.governance_status,
                },
            )
            timeline = list(state.get("timeline") or [])
            timeline.append({"agent": "final_reporting", "latency_ms": ms})
            return {"final_report": report.model_dump(), "timeline": timeline}

        graph.add_node("incident_intake", intake_node)
        graph.add_node("log_intelligence", log_intelligence_node)
        graph.add_node("knowledge_retrieval", knowledge_retrieval_node)
        graph.add_node("dependency_analysis", dependency_analysis_node)
        graph.add_node("root_cause_analysis", rca_node)
        graph.add_node("citation_audit", citation_audit_node)
        graph.add_node("remediation_planning", remediation_planning_node)
        graph.add_node("security_governance", security_governance_node)
        graph.add_node("verification", verification_node)
        graph.add_node("final_reporting", final_reporting_node)

        graph.add_edge(START, "incident_intake")
        graph.add_edge("incident_intake", "log_intelligence")
        graph.add_edge("log_intelligence", "knowledge_retrieval")
        graph.add_edge("knowledge_retrieval", "dependency_analysis")
        graph.add_edge("dependency_analysis", "root_cause_analysis")
        graph.add_edge("root_cause_analysis", "citation_audit")
        graph.add_conditional_edges(
            "citation_audit",
            route_after_citation_audit,
            {
                "root_cause_analysis": "root_cause_analysis",
                "remediation_planning": "remediation_planning",
            },
        )
        graph.add_edge("remediation_planning", "security_governance")
        # Never auto-execute state-changing tools; proceed to final report (pausing at pending approval)
        graph.add_edge("security_governance", "final_reporting")
        graph.add_edge("verification", "final_reporting")
        graph.add_edge("final_reporting", END)

        return graph.compile(checkpointer=self.checkpointer)

    async def investigate_incident(
        self,
        incident: Incident,
        *,
        use_llm: bool = False,
        actor_id: str = "langgraph-orchestrator",
    ) -> dict[str, Any]:
        """Run bounded multi-agent investigation and persist RCA + status back to Incident."""
        caller = CallerContext(
            actor_id=actor_id,
            roles=frozenset({"agent"}),
            is_agent=True,
        )
        compiled = self._build_graph(caller)

        initial_state: IncidentInvestigationState = {
            "incident_id": incident.id,
            "title": incident.title,
            "description": incident.description,
            "severity": incident.severity,
            "primary_service": incident.primary_service,
            "raw_payload": incident.raw_payload or {},
            "use_llm": use_llm,
            "timeline": [],
        }

        final_state = await compiled.ainvoke(
            initial_state,
            config={
                "configurable": {"thread_id": incident.id},
                "recursion_limit": 12,
            },
        )

        # Persist normalized payload, RCA report, and updated incident status
        incident.normalized_payload = final_state.get("intake") or {}
        incident.primary_service = incident.normalized_payload.get("primary_service", incident.primary_service)
        incident.category = incident.normalized_payload.get("category", incident.category)
        incident.rca_report = {
            "rca": final_state.get("rca_output"),
            "dependency_analysis": final_state.get("dependency_analysis"),
            "plan_draft": final_state.get("plan_draft"),
            "governance": final_state.get("governance"),
            "final_report": final_state.get("final_report"),
            "timeline": final_state.get("timeline"),
        }

        gov_decision = (final_state.get("governance") or {}).get("decision")
        if gov_decision == "awaiting_human_approval":
            incident.status = "awaiting_approval"
        else:
            incident.status = "investigating"

        await self.session.flush()
        logger.info(
            "incident_investigation_completed",
            incident_id=incident.id,
            governance_decision=gov_decision,
            steps=len(final_state.get("timeline") or []),
        )
        return dict(final_state)
