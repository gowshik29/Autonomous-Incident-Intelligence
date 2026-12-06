"""Strict Pydantic schemas for multi-agent outputs, epistemic separation, and reports."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ConfirmedFact(BaseModel):
    statement: str = Field(min_length=3, max_length=500)
    evidence_ids: list[str] = Field(min_length=1)
    source_type: Literal["log", "metric", "trace", "runbook", "dependency"]


class RootCauseHypothesis(BaseModel):
    rank: int = Field(ge=1, le=5)
    root_cause: str = Field(min_length=3, max_length=500)
    affected_service: str = Field(min_length=2, max_length=128)
    confidence: float = Field(ge=0.0, le=1.0)
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    reasoning: str = Field(min_length=3, max_length=1000)


class RootCauseAnalysisOutput(BaseModel):
    """Epistemically disciplined RCA separating confirmed facts, hypotheses, and missing evidence."""

    confirmed_facts: list[ConfirmedFact] = Field(default_factory=list)
    probable_causes: list[RootCauseHypothesis] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    abstained: bool = False
    abstention_reason: str | None = None


class PlannedRemediationStep(BaseModel):
    order: int = Field(ge=1, le=10)
    action_type: str = Field(min_length=2, max_length=128)
    target_service: str = Field(min_length=2, max_length=128)
    parameters: dict[str, Any] = Field(default_factory=dict)
    expected_outcome: str = Field(min_length=3, max_length=500)
    runbook_citation_id: str | None = None


class RemediationPlanDraft(BaseModel):
    summary: str = Field(min_length=3, max_length=500)
    steps: list[PlannedRemediationStep] = Field(default_factory=list)
    prerequisites: list[str] = Field(default_factory=list)
    rollback_plan: dict[str, Any] = Field(default_factory=dict)
    manual_investigation_only: bool = False


class FinalIncidentReport(BaseModel):
    incident_id: str
    executive_summary: str
    technical_report_markdown: str
    root_cause_summary: str
    confidence: float
    abstained: bool
    governance_status: str
    verification_verdict: str | None = None
    evidence_citations: list[str] = Field(default_factory=list)
    reasoning_mode: str = "deterministic_fallback"
