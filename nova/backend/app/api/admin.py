"""Admin-only API endpoints for audit logs and user management."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import UserResponse, get_current_admin
from app.db.models import AuditLog, InviteCode, User
from app.db.session import get_db
from app.tools.audit import audit_logger


router = APIRouter(prefix="/admin", tags=["admin"])


# ─── Response Schemas ────────────────────────────────────────────────


class AuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    tool_name: str
    permission_level: str
    user_id: str | None
    success: bool
    error_message: str | None
    requires_confirmation: bool
    confirmed: bool
    execution_time_ms: float | None
    created_at: datetime | None = None
    timestamp: datetime | None = None


class AuditLogListResponse(BaseModel):
    logs: list[AuditLogResponse]
    total: int


class UserListResponse(BaseModel):
    users: list[UserResponse]
    total: int


# ─── Endpoints ───────────────────────────────────────────────────────


@router.get("/audit-logs", response_model=AuditLogListResponse)
async def list_audit_logs(
    _admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    tool_name: str | None = Query(default=None),
    user_id: str | None = Query(default=None),
) -> AuditLogListResponse:
    """Return audit logs. Tries DB first, falls back to in-memory logs."""
    try:
        query = select(AuditLog).order_by(AuditLog.created_at.desc())
        count_query = select(func.count()).select_from(AuditLog)

        if tool_name:
            query = query.where(AuditLog.tool_name == tool_name)
            count_query = count_query.where(AuditLog.tool_name == tool_name)
        if user_id:
            query = query.where(AuditLog.user_id == user_id)
            count_query = count_query.where(AuditLog.user_id == user_id)

        total = await db.scalar(count_query) or 0
        results = (await db.execute(query.offset(offset).limit(limit))).scalars().all()

        logs = [
            AuditLogResponse(
                id=str(r.id),
                tool_name=r.tool_name,
                permission_level=r.permission_level,
                user_id=r.user_id,
                success=r.success,
                error_message=r.error_message,
                requires_confirmation=r.requires_confirmation,
                confirmed=r.confirmed,
                execution_time_ms=r.execution_time_ms,
                created_at=r.created_at,
            )
            for r in results
        ]
        return AuditLogListResponse(logs=logs, total=total)
    except Exception:
        # Fall back to in-memory logs if DB table doesn't exist
        memory_logs = audit_logger.get_recent_logs(limit=limit + offset)

        filtered = memory_logs
        if tool_name:
            filtered = [l for l in filtered if l.tool_name == tool_name]
        if user_id:
            filtered = [l for l in filtered if l.user_id == user_id]

        total = len(filtered)
        page = filtered[offset : offset + limit]
        logs = [
            AuditLogResponse(
                id=l.id,
                tool_name=l.tool_name,
                permission_level=l.permission_level,
                user_id=l.user_id,
                success=l.success,
                error_message=l.error_message,
                requires_confirmation=l.requires_confirmation,
                confirmed=l.confirmed,
                execution_time_ms=l.execution_time_ms,
                timestamp=l.timestamp,
            )
            for l in page
        ]
        return AuditLogListResponse(logs=logs, total=total)


@router.get("/users", response_model=UserListResponse)
async def list_users(
    _admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> UserListResponse:
    """List all registered users (admin only)."""
    total = await db.scalar(select(func.count()).select_from(User)) or 0
    results = (await db.execute(select(User).order_by(User.created_at.desc()))).scalars().all()
    users = [UserResponse.model_validate(u) for u in results]
    return UserListResponse(users=users, total=total)


class CreateInviteRequest(BaseModel):
    expires_in_days: int = 7


class InviteCodeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    is_revoked: bool
    created_at: datetime
    expires_at: datetime | None
    used_at: datetime | None
    created_by_user_id: UUID | None
    used_by_user_id: UUID | None


@router.post("/invites", response_model=InviteCodeResponse, status_code=status.HTTP_201_CREATED)
async def create_invite(
    payload: CreateInviteRequest | None = None,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> InviteCodeResponse:
    """Generate a single-use registration invite code (admin only)."""
    days = payload.expires_in_days if payload else 7
    expires_at = datetime.now(timezone.utc) + timedelta(days=days) if days > 0 else None
    code = f"nova_{secrets.token_urlsafe(16)}"

    invite = InviteCode(
        code=code,
        created_by_user_id=admin.id,
        is_revoked=False,
        expires_at=expires_at,
    )
    db.add(invite)
    await db.commit()
    await db.refresh(invite)
    return InviteCodeResponse.model_validate(invite)


@router.get("/invites", response_model=list[InviteCodeResponse])
async def list_invites(
    _admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> list[InviteCodeResponse]:
    """List all invite codes (admin only)."""
    results = (await db.scalars(select(InviteCode).order_by(InviteCode.created_at.desc()))).all()
    return [InviteCodeResponse.model_validate(i) for i in results]


@router.delete("/invites/{code}", status_code=status.HTTP_200_OK)
async def revoke_invite(
    code: str,
    _admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Revoke an invite code (admin only)."""
    invite = await db.scalar(select(InviteCode).where(InviteCode.code == code))
    if invite is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invite code not found")
    invite.is_revoked = True
    await db.commit()
    return {"status": "revoked", "code": code}

