"""Typed state schema for OpsPilot AI's LangGraph incident investigation workflow."""

from __future__ import annotations

from typing import Any, TypedDict


class IncidentInvestigationState(TypedDict, total=False):
    incident_id: str
    title: str
    description: str | None
    severity: str
    primary_service: str | None
    raw_payload: dict[str, Any]
    use_llm: bool

    # Agent outputs
    intake: dict[str, Any]
    log_intelligence: dict[str, Any]
    knowledge_retrieval: dict[str, Any]
    dependency_analysis: dict[str, Any]
    rca_output: dict[str, Any]
    reasoning_mode: str
    rca_retry_count: int
    citation_audit_errors: list[str]
    plan_draft: dict[str, Any]
    governance: dict[str, Any]
    verification: dict[str, Any] | None
    final_report: dict[str, Any]

    # Security & control flags
    security_flags: list[str]
    terminal_state: str
    timeline: list[dict[str, Any]]
