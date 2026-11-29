"""Daily demo usage guard tracking voice seconds, LLM turns, and tokens in UTC."""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import DailyUsage, User

logger = logging.getLogger("nova.services.usage_guard")


class DemoLimitReachedException(Exception):
    """Raised when a user or global daily demo cap has been exceeded."""

    def __init__(self, message: str = "Demo limit reached. Please try again tomorrow.") -> None:
        super().__init__(message)
        self.message = message


class UsageGuardService:
    """Enforces daily caps reset at 00:00 UTC stored in PostgreSQL."""

    def get_today_utc(self) -> date:
        return datetime.now(timezone.utc).date()

    async def get_or_create_usage(
        self,
        db: AsyncSession,
        user_id: UUID | None,
        target_date: date,
    ) -> DailyUsage:
        """Fetch or initialize the daily usage record for user or global sentinel."""
        stmt = select(DailyUsage).where(
            DailyUsage.date == target_date,
            DailyUsage.user_id == user_id if user_id is not None else DailyUsage.user_id.is_(None),
        )
        record = await db.scalar(stmt)
        if record is None:
            record = DailyUsage(
                user_id=user_id,
                date=target_date,
                voice_seconds=0.0,
                llm_turns=0,
                tokens=0,
            )
            db.add(record)
            await db.flush()
        return record

    async def check_and_increment(
        self,
        db: AsyncSession,
        user_id: UUID | None,
        is_admin: bool = False,
        voice_seconds: float = 0.0,
        llm_turns: int = 0,
        tokens: int = 0,
    ) -> None:
        """Enforce daily caps before execution and increment consumption atomically."""
        if is_admin:
            # Admins are exempt from demo caps
            return

        if user_id is not None:
            role = await db.scalar(select(User.role).where(User.id == user_id))
            if role == "admin":
                return

        today = self.get_today_utc()

        # 1. Global cap check
        global_record = await self.get_or_create_usage(db, user_id=None, target_date=today)
        if (
            (settings.daily_global_voice_seconds > 0 and global_record.voice_seconds + voice_seconds > settings.daily_global_voice_seconds)
            or (settings.daily_global_llm_turns > 0 and global_record.llm_turns + llm_turns > settings.daily_global_llm_turns)
            or (settings.daily_global_tokens > 0 and global_record.tokens + tokens > settings.daily_global_tokens)
        ):
            logger.warning(
                "Global daily demo limit reached: voice=%.1f/%d, turns=%d/%d, tokens=%d/%d",
                global_record.voice_seconds + voice_seconds,
                settings.daily_global_voice_seconds,
                global_record.llm_turns + llm_turns,
                settings.daily_global_llm_turns,
                global_record.tokens + tokens,
                settings.daily_global_tokens,
            )
            raise DemoLimitReachedException("Global demo limit reached. Please try again tomorrow.")

        # 2. Per-user cap check (if authenticated)
        user_record: DailyUsage | None = None
        if user_id is not None:
            user_record = await self.get_or_create_usage(db, user_id=user_id, target_date=today)
            if (
                (settings.daily_voice_seconds_per_user > 0 and user_record.voice_seconds + voice_seconds > settings.daily_voice_seconds_per_user)
                or (settings.daily_llm_turns_per_user > 0 and user_record.llm_turns + llm_turns > settings.daily_llm_turns_per_user)
                or (settings.daily_tokens_per_user > 0 and user_record.tokens + tokens > settings.daily_tokens_per_user)
            ):
                logger.warning(
                    "User %s daily demo limit reached: voice=%.1f/%d, turns=%d/%d, tokens=%d/%d",
                    user_id,
                    user_record.voice_seconds + voice_seconds,
                    settings.daily_voice_seconds_per_user,
                    user_record.llm_turns + llm_turns,
                    settings.daily_llm_turns_per_user,
                    user_record.tokens + tokens,
                    settings.daily_tokens_per_user,
                )
                raise DemoLimitReachedException("User demo limit reached. Please try again tomorrow.")

        # Apply increments
        global_record.voice_seconds += voice_seconds
        global_record.llm_turns += llm_turns
        global_record.tokens += tokens

        if user_record is not None:
            user_record.voice_seconds += voice_seconds
            user_record.llm_turns += llm_turns
            user_record.tokens += tokens

        await db.commit()

    async def get_daily_usage_summary(self, db: AsyncSession, target_date: date | None = None) -> dict[str, Any]:
        """Summary of global and per-user daily usage for analytics."""
        query_date = target_date or self.get_today_utc()
        records = (await db.scalars(select(DailyUsage).where(DailyUsage.date == query_date))).all()

        global_stats = {"voice_seconds": 0.0, "llm_turns": 0, "tokens": 0}
        user_stats: list[dict[str, Any]] = []

        for r in records:
            if r.user_id is None:
                global_stats = {
                    "voice_seconds": r.voice_seconds,
                    "llm_turns": r.llm_turns,
                    "tokens": r.tokens,
                }
            else:
                user_stats.append({
                    "user_id": str(r.user_id),
                    "voice_seconds": r.voice_seconds,
                    "llm_turns": r.llm_turns,
                    "tokens": r.tokens,
                })

        return {
            "date": query_date.isoformat(),
            "global": global_stats,
            "global_caps": {
                "voice_seconds": settings.daily_global_voice_seconds,
                "llm_turns": settings.daily_global_llm_turns,
                "tokens": settings.daily_global_tokens,
            },
            "user_caps": {
                "voice_seconds": settings.daily_voice_seconds_per_user,
                "llm_turns": settings.daily_llm_turns_per_user,
                "tokens": settings.daily_tokens_per_user,
            },
            "user_records": user_stats,
        }


usage_guard = UsageGuardService()

