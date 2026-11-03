"""API endpoints for JARVIS desktop companion settings, allow-list, and actions history."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.db.models import AuditLog, User
from app.db.session import get_db
from app.tools.audit import audit_logger

router = APIRouter(prefix="/desktop", tags=["desktop"])

ALLOWLIST_PATH = Path(__file__).resolve().parent.parent / "desktop" / "allowlist.json"


# ── Schemas ──────────────────────────────────────────────────────────

class DesktopSettingsResponse(BaseModel):
    desktop_actions_enabled: bool
    wake_word_enabled: bool
    wake_word: str


class UpdateDesktopSettingsRequest(BaseModel):
    desktop_actions_enabled: bool | None = None
    wake_word_enabled: bool | None = None
    wake_word: str | None = Field(None, min_length=1, max_length=50)


class AllowlistResponse(BaseModel):
    applications: dict[str, Any]
    sites: dict[str, Any]
    note: str = (
        "Read-only backend allow-list. The local companion independently enforces "
        "its own allowlist.json on your PC."
    )


class DesktopActionItem(BaseModel):
    id: str
    tool_name: str
    action: str
    target: str
    input_params: dict[str, Any]
    success: bool
    status: str
    error: str | None = None
    execution_time_ms: float | None = None
    created_at: datetime


class DesktopActionsListResponse(BaseModel):
    actions: list[DesktopActionItem]
    total: int
    limit: int
    offset: int


# ── Helpers ──────────────────────────────────────────────────────────

def _load_allowlist() -> dict[str, Any]:
    with open(ALLOWLIST_PATH, encoding="utf-8") as f:
        return json.load(f)


def _parse_desktop_action(entry_id: str, tool_name: str, params_raw: Any, success: bool, error_msg: str | None, time_ms: float | None, dt: datetime) -> DesktopActionItem:
    params: dict[str, Any] = {}
    if isinstance(params_raw, str):
        try:
            params = json.loads(params_raw)
        except Exception:
            params = {"raw": params_raw}
    elif isinstance(params_raw, dict):
        params = params_raw

    # Extract human-readable action and target
    action = tool_name.removeprefix("fast_path:").removeprefix("desktop.")
    target = ""
    if "app" in params:
        action = "open_app"
        target = str(params["app"])
    elif "url" in params:
        action = "open_site"
        target = str(params["url"])
    elif "site" in params:
        action = "open_site"
        target = str(params["site"])
    elif "query" in params:
        action = "search_web"
        engine = params.get("engine", "google")
        target = f"{engine}: {params['query']}"
    elif "command" in params:
        target = str(params["command"])

    # Determine status
    if success:
        status_str = "opened"
    elif error_msg and "offline" in error_msg.lower():
        status_str = "companion_offline"
    elif error_msg and "denied" in error_msg.lower():
        status_str = "denied"
    elif error_msg and "disabled" in error_msg.lower():
        status_str = "denied"
    else:
        status_str = "failed" if not success else "opened"

    return DesktopActionItem(
        id=entry_id,
        tool_name=tool_name,
        action=action,
        target=target,
        input_params=params,
        success=success,
        status=status_str,
        error=error_msg,
        execution_time_ms=time_ms,
        created_at=dt,
    )


# ── Endpoints ────────────────────────────────────────────────────────

@router.get("/settings", response_model=DesktopSettingsResponse)
async def get_desktop_settings(
    current_user: User = Depends(get_current_user),
) -> DesktopSettingsResponse:
    """Retrieve the current user's desktop actions and wake-word preferences."""
    return DesktopSettingsResponse(
        desktop_actions_enabled=current_user.desktop_actions_enabled,
        wake_word_enabled=current_user.wake_word_enabled,
        wake_word=current_user.wake_word,
    )


@router.patch("/settings", response_model=DesktopSettingsResponse)
async def update_desktop_settings(
    payload: UpdateDesktopSettingsRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DesktopSettingsResponse:
    """Update desktop actions enablement or wake-word configuration."""
    if payload.desktop_actions_enabled is not None:
        current_user.desktop_actions_enabled = payload.desktop_actions_enabled

    if payload.wake_word_enabled is not None:
        current_user.wake_word_enabled = payload.wake_word_enabled

    if payload.wake_word is not None:
        clean_word = payload.wake_word.strip().lower()
        if not clean_word:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Wake word cannot be empty",
            )
        current_user.wake_word = clean_word

    db.add(current_user)
    await db.commit()
    await db.refresh(current_user)

    return DesktopSettingsResponse(
        desktop_actions_enabled=current_user.desktop_actions_enabled,
        wake_word_enabled=current_user.wake_word_enabled,
        wake_word=current_user.wake_word,
    )


@router.get("/allowlist", response_model=AllowlistResponse)
async def get_desktop_allowlist(
    _current_user: User = Depends(get_current_user),
) -> AllowlistResponse:
    """Return the read-only server-side desktop action allow-list.

    Neither the frontend nor API can modify this list. It is loaded directly
    from backend/app/desktop/allowlist.json.
    """
    data = _load_allowlist()
    return AllowlistResponse(
        applications=data.get("applications", {}),
        sites=data.get("sites", {}),
    )


@router.get("/actions", response_model=DesktopActionsListResponse)
async def list_desktop_actions(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> DesktopActionsListResponse:
    """List recent desktop actions for the authenticated user, paginated.

    Strictly scoped to the current user (user A never sees user B's actions).
    """
    user_id_str = str(current_user.id)
    user_id_hex = current_user.id.hex

    desktop_tool_names = [
        "open_application",
        "open_website",
        "search_web",
        "desktop_action",
        "fast_path:open_app",
        "fast_path:open_site",
        "fast_path:search_web",
    ]

    try:
        # Query persistent DB
        user_filter = or_(
            AuditLog.user_id == user_id_str,
            AuditLog.user_id == user_id_hex,
        )
        tool_filter = or_(
            AuditLog.tool_name.in_(desktop_tool_names),
            AuditLog.tool_name.like("fast_path:%"),
        )
        base_query = select(AuditLog).where(user_filter, tool_filter)

        # Count total
        count_stmt = select(func.count()).select_from(base_query.subquery())
        total = await db.scalar(count_stmt) or 0

        # Fetch page
        query = base_query.order_by(AuditLog.created_at.desc()).offset(offset).limit(limit)
        results = (await db.execute(query)).scalars().all()

        actions = [
            _parse_desktop_action(
                entry_id=str(r.id),
                tool_name=r.tool_name,
                params_raw=r.input_params,
                success=r.success,
                error_msg=r.error_message,
                time_ms=r.execution_time_ms,
                dt=r.created_at,
            )
            for r in results
        ]

        if total > 0 or not audit_logger._memory_logs:
            return DesktopActionsListResponse(
                actions=actions,
                total=total,
                limit=limit,
                offset=offset,
            )
    except Exception:
        # Fall back to in-memory audit logs (e.g. in test envs)
        pass

    # Filter in-memory logs
    mem_matches = [
        log for log in audit_logger._memory_logs
        if (log.user_id in (user_id_str, user_id_hex))
        and (log.tool_name in desktop_tool_names or log.tool_name.startswith("fast_path:"))
    ]
    total_mem = len(mem_matches)
    page_logs = list(reversed(mem_matches))[offset : offset + limit]

    mem_actions = [
        _parse_desktop_action(
            entry_id=log.id,
            tool_name=log.tool_name,
            params_raw=log.input_params,
            success=log.success,
            error_msg=log.error_message,
            time_ms=log.execution_time_ms,
            dt=log.timestamp,
        )
        for log in page_logs
    ]

    return DesktopActionsListResponse(
        actions=mem_actions,
        total=total_mem,
        limit=limit,
        offset=offset,
    )
