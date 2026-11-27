"""Health, readiness, liveness, and provider diagnostic endpoints."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_admin
from app.db.models import User
from app.db.session import get_db
from app.voice.providers.chain import get_all_breaker_states

logger = logging.getLogger("nova.api.health")

router = APIRouter(prefix="/health", tags=["health"])


@router.get("", summary="General health check")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/live", summary="Liveness probe")
async def health_live() -> dict[str, str]:
    return {"status": "live"}


@router.get("/ready", summary="Readiness probe")
async def health_ready(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    # Check Database connectivity
    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:
        logger.warning("readiness probe failed database check: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connectivity unavailable",
        ) from exc

    return {
        "status": "ready",
        "database": "connected",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/providers", summary="Provider circuit breaker diagnostics (Admin only)")
async def health_providers(
    admin: User = Depends(get_current_admin),
) -> dict[str, Any]:
    return {
        "providers": get_all_breaker_states(),
    }

