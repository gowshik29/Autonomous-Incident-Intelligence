"""OpsPilot AI FastAPI application entrypoint."""

from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from backend.api.v1.router import v1_router
from backend.core.config import Settings, get_settings
from backend.core.errors import register_exception_handlers
from backend.core.logging import configure_logging, get_logger
from backend.core.rate_limit import RateLimiter, RateLimitMiddleware
from backend.database.session import check_db_health, dispose_engine, get_engine

logger = get_logger("opspilot.app")

HTTP_REQUESTS_TOTAL = Counter(
    "opspilot_http_requests_total",
    "Total HTTP requests served by OpsPilot AI backend",
    ["method", "path", "status_code"],
)
HTTP_REQUEST_LATENCY = Histogram(
    "opspilot_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
)


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attach correlation IDs, structured access logs, and Prometheus metrics to every request."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)

        start = time.perf_counter()
        response = await call_next(request)
        duration = time.perf_counter() - start

        response.headers["X-Request-ID"] = request_id
        route_path = request.url.path
        HTTP_REQUESTS_TOTAL.labels(
            method=request.method,
            path=route_path,
            status_code=str(response.status_code),
        ).inc()
        HTTP_REQUEST_LATENCY.labels(method=request.method, path=route_path).observe(duration)
        return response


def create_app(settings: Settings | None = None) -> FastAPI:
    """Application factory supporting dependency injection and isolated testing."""
    cfg = settings or get_settings()
    configure_logging()

    rate_limiter = RateLimiter(
        limit_per_minute=cfg.RATE_LIMIT_REQUESTS_PER_MINUTE,
        valkey_url=cfg.VALKEY_URL if cfg.APP_ENV != "test" else None,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "opspilot_starting",
            env=cfg.APP_ENV,
            demo_mode=cfg.DEMO_MODE,
            version=cfg.APP_VERSION,
        )
        get_engine()
        await rate_limiter.connect()
        app.state.rate_limiter = rate_limiter
        try:
            yield
        finally:
            await rate_limiter.close()
            await dispose_engine()
            logger.info("opspilot_shutdown_complete")

    app = FastAPI(
        title=cfg.APP_NAME,
        version=cfg.APP_VERSION,
        description=("Open-source, local-first Agentic AI Incident Intelligence & Explainable Remediation Platform."),
        openapi_url="/openapi.json",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "Idempotency-Key"],
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=cfg.trusted_hosts_list)
    app.add_middleware(RateLimitMiddleware, limiter=rate_limiter)
    app.add_middleware(RequestContextMiddleware)

    register_exception_handlers(app)
    app.include_router(v1_router)

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, object]:
        return {
            "status": "ok",
            "service": cfg.APP_NAME,
            "version": cfg.APP_VERSION,
            "demo_mode": cfg.DEMO_MODE,
        }

    @app.get("/ready", tags=["system"])
    async def ready() -> JSONResponse:
        db_ok = await check_db_health()
        status_code = status.HTTP_200_OK if db_ok else status.HTTP_503_SERVICE_UNAVAILABLE
        return JSONResponse(
            status_code=status_code,
            content={
                "status": "ready" if db_ok else "degraded",
                "checks": {"database": "ok" if db_ok else "unreachable"},
            },
        )

    @app.get("/metrics", tags=["system"], include_in_schema=False)
    async def metrics() -> Response:
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app


app = create_app()
