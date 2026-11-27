from datetime import datetime, timedelta, timezone
import logging
import secrets
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.security import decode_token, hash_password, hash_refresh_token, verify_password
from app.db.models import InviteCode, RefreshToken, User
from app.db.session import get_db
from app.services.auth import issue_token_pair, parse_user_id, utc_now

logger = logging.getLogger("nova.api.auth")

router = APIRouter(prefix="/auth", tags=["auth"])
bearer_scheme = HTTPBearer(auto_error=False)


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class RegisterCredentials(Credentials):
    invite_code: str | None = None


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    role: str = "user"
    desktop_actions_enabled: bool = True
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse


def normalize_email(email: str) -> str:
    return email.strip().lower()


def set_refresh_cookie(response: Response, refresh_token: str) -> None:
    is_secure = settings.secure_cookies
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=refresh_token,
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
        httponly=True,
        secure=is_secure,
        samesite=settings.cookie_samesite,
        path="/auth",
    )
    # Double-submit CSRF token (readable by client to send back in X-CSRF-Token header)
    csrf_token = secrets.token_hex(16)
    response.set_cookie(
        key="csrf_token",
        value=csrf_token,
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
        httponly=False,
        secure=is_secure,
        samesite=settings.cookie_samesite,
        path="/auth",
    )


def clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(key=settings.refresh_cookie_name, path="/auth")
    response.delete_cookie(key="csrf_token", path="/auth")


def validate_csrf_protection(request: Request, x_csrf_token: str | None = None) -> None:
    """Validate double-submit CSRF token on cookie-authenticated requests."""
    # Only validate if request is authenticated via refresh cookie
    if settings.refresh_cookie_name in request.cookies:
        csrf_cookie = request.cookies.get("csrf_token")
        token = x_csrf_token or request.headers.get("X-CSRF-Token")
        if settings.is_production:
            if not token or (csrf_cookie and token != csrf_cookie):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="CSRF token missing or invalid",
                )
        else:
            # In development/testing, validate if header is provided
            if token and csrf_cookie and token != csrf_cookie:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="CSRF token validation failed",
                )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_token(credentials.credentials)
        if payload.get("type") != "access":
            raise ValueError("Wrong token type")
        user_id = parse_user_id(payload)
        if user_id is None:
            raise ValueError("Invalid subject")
    except (JWTError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None

    user = await db.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User no longer exists",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


async def get_current_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    """Dependency that requires the authenticated user to be an admin."""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return current_user


async def build_token_response(db: AsyncSession, user: User, response: Response) -> TokenResponse:
    access_token, refresh_token, expires_in = await issue_token_pair(db, user)
    await db.commit()
    set_refresh_cookie(response, refresh_token)
    return TokenResponse(
        access_token=access_token,
        expires_in=expires_in,
        user=UserResponse.model_validate(user),
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(
    credentials: RegisterCredentials,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    # 1. Registration mode enforcement
    reg_mode = settings.registration_mode.lower().strip()
    if reg_mode == "closed":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Registration is currently closed",
        )

    invite: InviteCode | None = None
    if reg_mode == "invite":
        if not credentials.invite_code or not credentials.invite_code.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invite code is required for registration",
            )
        invite = await db.scalar(
            select(InviteCode).where(
                InviteCode.code == credentials.invite_code.strip(),
                InviteCode.is_revoked.is_(False),
                InviteCode.used_at.is_(None),
            )
        )
        is_expired = False
        if invite is not None and invite.expires_at is not None:
            exp = invite.expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            is_expired = exp < datetime.now(timezone.utc)

        if invite is None or is_expired:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired invite code",
            )

    email = normalize_email(str(credentials.email))
    existing_user = await db.scalar(select(User).where(User.email == email))
    if existing_user is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered")

    hashed_password = await run_in_threadpool(hash_password, credentials.password)

    # 2. Admin role determination:
    # In production: disable first-user promotion & email whitelist. Admin must use CLI.
    if settings.is_production:
        role = "user"
    else:
        admin_emails = {
            e.strip().lower()
            for e in settings.admin_emails.split(",")
            if e.strip()
        }
        user_count = await db.scalar(select(func.count()).select_from(User))
        role = "admin" if (user_count == 0 or email in admin_emails) else "user"

    # 3. New users start with desktop actions OFF
    user = User(
        email=email,
        hashed_password=hashed_password,
        role=role,
        desktop_actions_enabled=False,
    )
    db.add(user)
    try:
        await db.flush()
        if invite is not None:
            invite.used_at = datetime.now(timezone.utc)
            invite.used_by_user_id = user.id
            await db.flush()
        result = await build_token_response(db, user, response)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email is already registered") from None
    return result


@router.post("/login", response_model=TokenResponse)
async def login(credentials: Credentials, response: Response, db: AsyncSession = Depends(get_db)) -> TokenResponse:
    email = normalize_email(str(credentials.email))
    user = await db.scalar(select(User).where(User.email == email))

    now = datetime.now(timezone.utc)
    # Check account lockout
    if user is not None and user.locked_until is not None:
        locked_until = user.locked_until
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=timezone.utc)
        if now < locked_until:
            minutes_left = max(1, int((locked_until - now).total_seconds() // 60))
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail=f"Account is temporarily locked due to repeated failed login attempts. Try again in {minutes_left} minute(s).",
            )
        else:
            # Lockout expired
            user.locked_until = None
            user.failed_login_attempts = 0

    password_is_valid = (
        user is not None
        and await run_in_threadpool(verify_password, credentials.password, user.hashed_password)
    )
    if not password_is_valid:
        if user is not None:
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= settings.account_lockout_max_attempts:
                user.locked_until = now + timedelta(minutes=settings.account_lockout_duration_minutes)
                logger.warning(
                    "User %s locked out until %s after %d failed attempts",
                    email,
                    user.locked_until,
                    user.failed_login_attempts,
                )
            await db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    # Reset lockout on successful login
    user.failed_login_attempts = 0
    user.locked_until = None
    return await build_token_response(db, user, response)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias=settings.refresh_cookie_name),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    db: AsyncSession = Depends(get_db),
) -> TokenResponse:
    validate_csrf_protection(request, x_csrf_token)
    if not refresh_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token is required")

    try:
        payload = decode_token(refresh_token)
        if payload.get("type") != "refresh" or not isinstance(payload.get("jti"), str):
            raise ValueError("Invalid refresh token claims")
        user_id = parse_user_id(payload)
        if user_id is None:
            raise ValueError("Invalid refresh token subject")
    except (JWTError, ValueError):
        clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token") from None

    token_record = await db.scalar(
        select(RefreshToken).where(
            RefreshToken.id == payload["jti"],
            RefreshToken.token_hash == hash_refresh_token(refresh_token),
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > datetime.now(timezone.utc),
        )
    )
    if token_record is None:
        clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked refresh token")

    user = await db.scalar(select(User).where(User.id == user_id))
    if user is None:
        clear_refresh_cookie(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User no longer exists")

    token_record.revoked_at = utc_now()
    return await build_token_response(db, user, response)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    refresh_token: str | None = Cookie(default=None, alias=settings.refresh_cookie_name),
    x_csrf_token: str | None = Header(default=None, alias="X-CSRF-Token"),
    db: AsyncSession = Depends(get_db),
) -> None:
    validate_csrf_protection(request, x_csrf_token)
    if refresh_token:
        try:
            payload = decode_token(refresh_token)
            token_id = payload.get("jti")
            if isinstance(token_id, str):
                token_record = await db.scalar(
                    select(RefreshToken).where(
                        RefreshToken.id == token_id,
                        RefreshToken.token_hash == hash_refresh_token(refresh_token),
                        RefreshToken.revoked_at.is_(None),
                    )
                )
                if token_record is not None:
                    token_record.revoked_at = utc_now()
                    await db.commit()
        except JWTError:
            pass
    clear_refresh_cookie(response)


@router.get("/me", response_model=UserResponse)
async def me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return UserResponse.model_validate(current_user)
