"""API v1 router aggregation."""

from __future__ import annotations

from fastapi import APIRouter

from backend.api.v1.approvals import router as approvals_router
from backend.api.v1.auth import router as auth_router
from backend.api.v1.incidents import router as incidents_router
from backend.api.v1.investigations import router as investigations_router
from backend.api.v1.knowledge import router as knowledge_router
from backend.api.v1.services import router as services_router
from backend.api.v1.simulator import router as simulator_router

v1_router = APIRouter(prefix="/api/v1")
v1_router.include_router(auth_router)
v1_router.include_router(incidents_router)
v1_router.include_router(investigations_router)
v1_router.include_router(approvals_router)
v1_router.include_router(knowledge_router)
v1_router.include_router(services_router)
v1_router.include_router(simulator_router)
