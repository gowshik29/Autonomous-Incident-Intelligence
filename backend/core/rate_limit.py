"""API rate limiter with Valkey (Redis-compatible) primary backend and in-memory fallback.

Uses fixed-window counter per client identity (authenticated subject or client IP)
to protect API endpoints from abuse while remaining deterministic in test/SQLite modes.
"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from dataclasses import dataclass

from fastapi import Request, status
from redis.asyncio import Redis
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse, Response

from backend.core.config import get_settings
from backend.core.errors import ErrorResponse
from backend.core.logging import get_logger

logger = get_logger("opspilot.rate_limit")


@dataclass
class RateLimitResult:
    allowed: bool
    remaining: int
    reset_epoch: int


class RateLimiter:
    """Sliding/fixed window rate limiter backed by Valkey with memory fallback."""

    def __init__(self, limit_per_minute: int, valkey_url: str | None = None) -> None:
        self.limit_per_minute = max(1, limit_per_minute)
        self.valkey_url = valkey_url
        self._redis: Redis | None = None
        self._valkey_available = False
        self._memory_buckets: dict[str, tuple[int, int]] = defaultdict(lambda: (0, 0))
        self._lock = asyncio.Lock()

    async def connect(self) -> None:
        if not self.valkey_url:
            return
        try:
            client = Redis.from_url(
                self.valkey_url,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
            )
            await client.ping()
            self._redis = client
            self._valkey_available = True
            logger.info("valkey_rate_limiter_connected")
        except Exception as exc:
            self._redis = None
            self._valkey_available = False
            logger.warning("valkey_unavailable_using_memory_fallback", reason=str(exc))

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None
            self._valkey_available = False

    def reset_memory(self) -> None:
        """Clear in-memory buckets (useful between isolated test runs)."""
        self._memory_buckets.clear()

    async def check(self, key: str) -> RateLimitResult:
        now = int(time.time())
        window = now // 60
        reset_epoch = (window + 1) * 60

        if self._valkey_available and self._redis is not None:
            redis_key = f"opspilot:rl:{key}:{window}"
            try:
                count = await self._redis.incr(redis_key)
                if count == 1:
                    await self._redis.expire(redis_key, 65)
                allowed = count <= self.limit_per_minute
                return RateLimitResult(
                    allowed=allowed,
                    remaining=max(0, self.limit_per_minute - int(count)),
                    reset_epoch=reset_epoch,
                )
            except Exception as exc:
                logger.warning("valkey_rate_limit_fallback", reason=str(exc))
                self._valkey_available = False

        async with self._lock:
            prev_window, count = self._memory_buckets[key]
            if prev_window != window:
                count = 0
            count += 1
            self._memory_buckets[key] = (window, count)
            allowed = count <= self.limit_per_minute
            return RateLimitResult(
                allowed=allowed,
                remaining=max(0, self.limit_per_minute - count),
                reset_epoch=reset_epoch,
            )


class RateLimitMiddleware(BaseHTTPMiddleware):
    """FastAPI middleware applying per-client rate limiting to /api routes."""

    _EXEMPT_PATHS = frozenset({"/health", "/ready", "/metrics", "/docs", "/redoc", "/openapi.json"})

    def __init__(self, app, limiter: RateLimiter) -> None:  # type: ignore[no-untyped-def]
        super().__init__(app)
        self.limiter = limiter

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        settings = get_settings()
        if not settings.RATE_LIMIT_ENABLED or request.url.path in self._EXEMPT_PATHS:
            return await call_next(request)

        client_host = request.client.host if request.client else "unknown"
        result = await self.limiter.check(f"ip:{client_host}")

        if not result.allowed:
            request_id = getattr(request.state, "request_id", None)
            payload = ErrorResponse(
                error_code="RATE_LIMIT_EXCEEDED",
                message="API rate limit exceeded. Retry after the reset window.",
                request_id=request_id,
            ).model_dump()
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content=payload,
                headers={
                    "X-RateLimit-Limit": str(self.limiter.limit_per_minute),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(result.reset_epoch),
                },
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(self.limiter.limit_per_minute)
        response.headers["X-RateLimit-Remaining"] = str(result.remaining)
        response.headers["X-RateLimit-Reset"] = str(result.reset_epoch)
        return response
