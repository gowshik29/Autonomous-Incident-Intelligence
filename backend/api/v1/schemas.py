"""Pydantic v2 API schemas for OpsPilot AI v1 endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class PaginatedResponse[T](BaseModel):
    """Standard paginated collection envelope."""

    items: list[T]
    total: int
    limit: int
    offset: int


# ---------------------------------------------------------------------------
# Auth & User Schemas
# ---------------------------------------------------------------------------


class UserRegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    full_name: str | None = Field(default=None, max_length=128)
    roles: list[Literal["viewer", "engineer", "sre_approver", "admin"]] = Field(default_factory=lambda: ["viewer"])


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    username: str
    email: str
    full_name: str | None
    is_active: bool
    roles: list[str]
    created_at: datetime


class UpdateUserRolesRequest(BaseModel):
    roles: list[Literal["viewer", "engineer", "sre_approver", "admin"]] = Field(min_length=1)


class TokenPairResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in_seconds: int


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(min_length=16)


# ---------------------------------------------------------------------------
# Incident Schemas
# ---------------------------------------------------------------------------

SeverityLiteral = Literal["low", "medium", "high", "critical"]
IncidentStatusLiteral = Literal["open", "investigating", "awaiting_approval", "remediating", "resolved", "closed"]


class IncidentCreateRequest(BaseModel):
    title: str = Field(min_length=3, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    severity: SeverityLiteral = "medium"
    primary_service: str | None = Field(default=None, max_length=128)
    category: str | None = Field(default=None, max_length=64)
    raw_payload: dict[str, Any] = Field(default_factory=dict)


class IncidentUpdateRequest(BaseModel):
    status: IncidentStatusLiteral | None = None
    severity: SeverityLiteral | None = None
    primary_service: str | None = Field(default=None, max_length=128)
    category: str | None = Field(default=None, max_length=64)


class IncidentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    description: str | None
    severity: str
    status: str
    primary_service: str | None
    category: str | None
    raw_payload: dict[str, Any]
    normalized_payload: dict[str, Any]
    rca_report: dict[str, Any] | None
    reported_by: str | None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None


# ---------------------------------------------------------------------------
# Service Topology & Audit Schemas
# ---------------------------------------------------------------------------


class ServiceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    tier: str
    health_status: str
    description: str | None
    service_metadata: dict[str, Any]


class DependencyEdgeResponse(BaseModel):
    source: str
    target: str
    dependency_type: str
    criticality: str


class TopologyResponse(BaseModel):
    services: list[ServiceResponse]
    edges: list[DependencyEdgeResponse]


class AuditEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    seq_id: int
    event_id: str
    event_type: str
    actor_id: str
    actor_role: str
    resource_type: str
    resource_id: str
    outcome: str
    details: dict[str, Any]
    prev_hash: str
    event_hash: str
    created_at: datetime


class AuditVerifyResponse(BaseModel):
    valid: bool
    verified_events: int
    error: str | None = None
