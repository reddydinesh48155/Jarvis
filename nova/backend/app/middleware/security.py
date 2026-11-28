"""Security middleware: secure headers and in-memory rate limiting."""

from __future__ import annotations

import time
import logging
from collections import defaultdict
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import settings

logger = logging.getLogger("nova.middleware.security")


class SecureHeadersMiddleware(BaseHTTPMiddleware):
    """Inject security headers into every HTTP response."""

    HEADERS = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "X-XSS-Protection": "1; mode=block",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "camera=(), microphone=(self), geolocation=()",
        "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'",
    }

    async def dispatch(self, request: Request, call_next: Callable) -> Response:  # type: ignore[type-arg]
        response = await call_next(request)
        for key, value in self.HEADERS.items():
            response.headers[key] = value
        if settings.is_production:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
            response.headers["X-DNS-Prefetch-Control"] = "on"
        return response


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Token-bucket rate limiter per client IP with Redis backend and in-memory fallback.

    Uses separate limits for auth endpoints vs general API.
    """

    def __init__(self, app: object, **kwargs: object) -> None:
        super().__init__(app, **kwargs)  # type: ignore[arg-type]
        # {ip: [(timestamp, count)]}
        self._auth_buckets: dict[str, list[float]] = defaultdict(list)
        self._api_buckets: dict[str, list[float]] = defaultdict(list)
        self._redis_client = None
        if settings.redis_url:
            try:
                import redis.asyncio as aioredis

                self._redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)
            except Exception as exc:
                logger.debug("Could not initialize Redis for rate limiting: %s", exc)

    def reset(self) -> None:
        """Clear all rate-limit buckets (used for testing)."""
        self._auth_buckets.clear()
        self._api_buckets.clear()

    async def _check_rate_async(
        self,
        endpoint_type: str,
        client_ip: str,
        limit: int,
        bucket: list[float],
        window: float = 60.0,
    ) -> bool:
        """Check rate limit against Redis if configured, otherwise using in-memory bucket."""
        if self._redis_client is not None:
            try:
                key = f"ratelimit:{endpoint_type}:{client_ip}"
                pipe = self._redis_client.pipeline()
                pipe.incr(key)
                pipe.ttl(key)
                results = await pipe.execute()
                count, ttl = int(results[0]), int(results[1])
                if ttl < 0:
                    await self._redis_client.expire(key, int(window))
                return count <= limit
            except Exception as exc:
                logger.debug("Redis rate limiter error: %s; falling back to in-memory", exc)

        # In-memory fallback
        return self._check_rate(bucket, limit, window)

    def _check_rate(self, bucket: list[float], limit: int, window: float = 60.0) -> bool:
        """Return True if request is allowed, False if rate-limited."""
        now = time.monotonic()
        # Purge entries older than the window
        bucket[:] = [t for t in bucket if now - t < window]
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True

    async def dispatch(self, request: Request, call_next: Callable) -> Response:  # type: ignore[type-arg]
        client_ip = request.client.host if request.client else "unknown"
        path = request.url.path

        # Never rate-limit orchestrator liveness/readiness probes.
        if path == "/health" or path.startswith("/health/"):
            return await call_next(request)

        if path.startswith("/auth/"):
            allowed = await self._check_rate_async(
                "auth",
                client_ip,
                settings.rate_limit_auth_per_minute,
                self._auth_buckets[client_ip],
            )
            if not allowed:
                logger.warning("rate limit exceeded for %s on auth endpoint", client_ip)
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Too many requests. Please try again later."},
                )
        else:
            allowed = await self._check_rate_async(
                "api",
                client_ip,
                settings.rate_limit_api_per_minute,
                self._api_buckets[client_ip],
            )
            if not allowed:
                logger.warning("rate limit exceeded for %s on API endpoint", client_ip)
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Too many requests. Please try again later."},
                )

        return await call_next(request)

