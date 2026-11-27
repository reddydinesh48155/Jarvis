"""Test configuration for NOVA backend.

Strategy
--------
* Each test gets a fresh in-memory SQLite database for isolation.
* The ``RateLimitMiddleware`` in-memory buckets are reset before every test
  so rate-limit counters never bleed between tests.
* ``settings`` is ``@lru_cache`` — env vars must be set *before* the first
  import of any app module.  The conftest module-level code handles this.
"""

from __future__ import annotations

import asyncio
import os

# ---------------------------------------------------------------------------
# CRITICAL: env vars must be set BEFORE any app module is imported.
# The @lru_cache on settings() means the first import wins.
# ---------------------------------------------------------------------------
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-that-is-at-least-32-bytes-long")
os.environ.setdefault("CSRF_SECRET_KEY", "test-csrf-secret-key-16-bytes")
os.environ.setdefault("PASSWORD_HASH_ROUNDS", "12")
os.environ["DATABASE_URL"] = "sqlite+aiosqlite://"
os.environ.setdefault("LIVEKIT_URL", "wss://test.livekit.cloud")
os.environ.setdefault("LIVEKIT_API_KEY", "test-livekit-api-key")
os.environ.setdefault("LIVEKIT_API_SECRET", "test-livekit-api-secret")
# Set to max allowed by the Settings model validators (le=100, le=600)
os.environ["RATE_LIMIT_AUTH_PER_MINUTE"] = "100"
os.environ["RATE_LIMIT_API_PER_MINUTE"] = "600"
# Clear cached settings so the new env vars take effect
try:
    from app.core.config import get_settings
    get_settings.cache_clear()
except Exception:
    pass

from collections.abc import AsyncGenerator, Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.middleware.security import RateLimitMiddleware


def _make_engine():
    return create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )


def _reset_rate_limiter() -> None:
    """Clear in-memory rate-limit buckets so tests don't bleed into each other."""
    for middleware in app.middleware_stack.__dict__.get("middleware", []) if hasattr(app.middleware_stack, "__dict__") else []:
        if isinstance(middleware, RateLimitMiddleware):
            middleware.reset()
            return
    # Fallback: walk the middleware via the internal starlette app structure
    _walk_and_reset(app)


def _walk_and_reset(obj: object) -> None:
    """Recursively walk ASGI middleware wrappers to find RateLimitMiddleware."""
    if isinstance(obj, RateLimitMiddleware):
        obj.reset()
        return
    for attr in ("app", "middleware", "middleware_stack"):
        child = getattr(obj, attr, None)
        if child is not None and child is not obj:
            _walk_and_reset(child)


@pytest.fixture(autouse=True)
def _clear_rate_limits() -> None:
    """Reset rate-limit counters before every single test."""
    _walk_and_reset(app)


@pytest.fixture()
def client() -> Generator[TestClient, None, None]:
    """Synchronous TestClient backed by a fresh in-memory SQLite database.

    Uses a dedicated asyncio event loop for DB setup/teardown so it never
    conflicts with any pytest-asyncio managed loop.
    """
    engine = _make_engine()
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def _setup() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async def _teardown() -> None:
        await engine.dispose()

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with session_factory() as session:
            yield session

    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(_setup())
        app.dependency_overrides[get_db] = override_get_db
        with TestClient(app, raise_server_exceptions=True) as tc:
            yield tc
    finally:
        app.dependency_overrides.clear()
        loop.run_until_complete(_teardown())
        loop.close()
