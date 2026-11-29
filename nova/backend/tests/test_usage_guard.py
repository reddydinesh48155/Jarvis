"""Tests for demo usage caps, global limits, midnight reset, and admin exemption."""

from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.db.base import Base
from app.db.models import User
from app.services.usage_guard import DemoLimitReachedException, UsageGuardService


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_user_daily_turn_cap(db_session, monkeypatch):
    guard = UsageGuardService()
    user_id = uuid4()
    monkeypatch.setattr(settings, "daily_llm_turns_per_user", 2)
    monkeypatch.setattr(settings, "daily_global_llm_turns", 100)

    # 1st turn -> OK
    await guard.check_and_increment(db_session, user_id=user_id, llm_turns=1)
    # 2nd turn -> OK
    await guard.check_and_increment(db_session, user_id=user_id, llm_turns=1)

    # 3rd turn -> Exceeds cap
    with pytest.raises(DemoLimitReachedException, match="User demo limit reached"):
        await guard.check_and_increment(db_session, user_id=user_id, llm_turns=1)


@pytest.mark.asyncio
async def test_admin_is_exempt_from_caps(db_session, monkeypatch):
    guard = UsageGuardService()
    admin_id = uuid4()
    monkeypatch.setattr(settings, "daily_llm_turns_per_user", 1)

    # Admin should never be blocked even after multiple turns
    await guard.check_and_increment(db_session, user_id=admin_id, is_admin=True, llm_turns=1)
    await guard.check_and_increment(db_session, user_id=admin_id, is_admin=True, llm_turns=1)
    await guard.check_and_increment(db_session, user_id=admin_id, is_admin=True, llm_turns=1)


@pytest.mark.asyncio
async def test_db_admin_user_exempt_without_flag(db_session, monkeypatch):
    guard = UsageGuardService()
    admin_user = User(
        email="real_admin@example.com",
        hashed_password="hashed-password",
        role="admin",
    )
    db_session.add(admin_user)
    await db_session.commit()
    await db_session.refresh(admin_user)

    monkeypatch.setattr(settings, "daily_llm_turns_per_user", 1)

    # Even without passing is_admin=True, DB role="admin" is exempt
    for _ in range(3):
        await guard.check_and_increment(db_session, user_id=admin_user.id, llm_turns=1)


@pytest.mark.asyncio
async def test_global_daily_voice_seconds_cap(db_session, monkeypatch):
    guard = UsageGuardService()
    monkeypatch.setattr(settings, "daily_global_voice_seconds", 60)
    monkeypatch.setattr(settings, "daily_voice_seconds_per_user", 100)

    # 50 seconds -> OK
    await guard.check_and_increment(db_session, user_id=uuid4(), voice_seconds=50.0)

    # Another 20 seconds -> Exceeds 60s global cap
    with pytest.raises(DemoLimitReachedException, match="Global demo limit reached"):
        await guard.check_and_increment(db_session, user_id=uuid4(), voice_seconds=20.0)


@pytest.mark.asyncio
async def test_midnight_reset(db_session, monkeypatch):
    guard = UsageGuardService()
    user_id = uuid4()
    monkeypatch.setattr(settings, "daily_llm_turns_per_user", 1)

    yesterday = date.today() - timedelta(days=1)
    today = date.today()

    # Yesterday's usage record
    rec = await guard.get_or_create_usage(db_session, user_id, yesterday)
    rec.llm_turns = 10
    await db_session.commit()

    # Today is a new day: user should have 0 usage for today
    today_rec = await guard.get_or_create_usage(db_session, user_id, today)
    assert today_rec.llm_turns == 0

    # User can make a call today without being blocked by yesterday's usage
    await guard.check_and_increment(db_session, user_id=user_id, llm_turns=1)

