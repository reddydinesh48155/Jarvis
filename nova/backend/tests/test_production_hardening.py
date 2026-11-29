"""Tests for production validator, admin bootstrapping, invite modes, lockout, and CSRF."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient

from app.cli import create_admin_cmd
from app.core.config import Settings, settings
from app.core.validator import validate_production_config
from app.db.models import InviteCode, User
from app.db.session import SessionLocal


def test_validator_rejects_unsafe_production_configs():
    # 1. Rejects weak / default JWT secret
    s1 = Settings(
        app_env="production",
        environment="production",
        jwt_secret_key="test-secret-key-that-is-at-least-32-bytes-long",
        frontend_origin="https://nova.example.com",
        secure_cookies=True,
        database_url="postgresql+asyncpg://user:pass@db.example.com/nova",
        rag_embedding_dimension=768,
    )
    errors = validate_production_config(s1)
    assert any("default/test JWT secret" in e for e in errors)

    # 2. Rejects localhost / wildcard CORS in production
    s2 = Settings(
        app_env="production",
        environment="production",
        jwt_secret_key="a" * 40,
        frontend_origin="http://localhost:3000,*",
        secure_cookies=True,
        database_url="postgresql+asyncpg://user:pass@db.example.com/nova",
        rag_embedding_dimension=768,
    )
    errors = validate_production_config(s2)
    assert any("refuses localhost" in e for e in errors)
    assert any("refuses wildcard" in e for e in errors)

    # 3. Rejects SQLite in production
    s3 = Settings(
        app_env="production",
        environment="production",
        jwt_secret_key="a" * 40,
        frontend_origin="https://nova.example.com",
        secure_cookies=True,
        database_url="sqlite+aiosqlite://",
        rag_embedding_dimension=768,
    )
    errors = validate_production_config(s3)
    assert any("refuses SQLite" in e for e in errors)

    # 4. Rejects embedding dimension mismatch
    s4 = Settings(
        app_env="production",
        environment="production",
        jwt_secret_key="a" * 40,
        frontend_origin="https://nova.example.com",
        secure_cookies=True,
        database_url="postgresql+asyncpg://user:pass@db.example.com/nova",
        rag_embedding_dimension=1536,
    )
    errors = validate_production_config(s4)
    assert any("dimension is 1536" in e for e in errors)

    # 5. Allows empty CSRF_SECRET_KEY in development, rejects empty/short/weak in production
    s_dev = Settings(
        _env_file=None,
        app_env="development",
        environment="development",
        jwt_secret_key="a" * 40,
        csrf_secret_key="",
    )
    assert s_dev.csrf_secret_key == ""
    assert validate_production_config(s_dev) == []

    for bad_csrf, expected in [
        ("", "requires CSRF_SECRET_KEY to be set"),
        ("short-key", "at least 16 characters"),
        ("csrf-secret", "known insecure"),
    ]:
        s_bad_csrf = Settings(
            app_env="production",
            environment="production",
            jwt_secret_key="a" * 40,
            frontend_origin="https://nova.example.com",
            secure_cookies=True,
            database_url="postgresql+asyncpg://user:pass@db.example.com/nova",
            rag_embedding_dimension=768,
            csrf_secret_key=bad_csrf,
        )
        csrf_errors = validate_production_config(s_bad_csrf)
        assert any(expected in e for e in csrf_errors)


def test_no_first_user_admin_in_production(client, monkeypatch):
    """In production, first user must NOT be promoted to admin automatically."""
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "app_env", "production")

    res = client.post("/auth/register", json={"email": "prod_user@example.com", "password": "Password123!"})
    assert res.status_code == 201
    assert res.json()["user"]["role"] == "user"


def test_registration_modes(client, monkeypatch):
    # 1. Closed mode
    monkeypatch.setattr(settings, "registration_mode", "closed")
    res = client.post("/auth/register", json={"email": "closed@example.com", "password": "Password123!"})
    assert res.status_code == 403
    assert "Registration is currently closed" in res.json()["detail"]

    # 2. Invite mode without code
    monkeypatch.setattr(settings, "registration_mode", "invite")
    res = client.post("/auth/register", json={"email": "invite@example.com", "password": "Password123!"})
    assert res.status_code == 400
    assert "Invite code is required" in res.json()["detail"]


def test_invite_code_lifecycle(client, monkeypatch):
    # 1. Register admin in dev mode
    admin_reg = client.post("/auth/register", json={"email": "admin_inviter@example.com", "password": "Password123!"})
    assert admin_reg.status_code == 201
    admin_token = admin_reg.json()["access_token"]

    # 2. Admin creates an invite code
    invite_res = client.post(
        "/admin/invites",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"expires_in_days": 1},
    )
    assert invite_res.status_code == 201
    code = invite_res.json()["code"]

    # 3. Switch registration mode to invite
    monkeypatch.setattr(settings, "registration_mode", "invite")

    # 4. Register using the invite code -> Success
    res = client.post(
        "/auth/register",
        json={
            "email": "invited_user@example.com",
            "password": "Password123!",
            "invite_code": code,
        },
    )
    assert res.status_code == 201
    assert res.json()["user"]["email"] == "invited_user@example.com"
    # New user defaults with desktop actions OFF
    assert res.json()["user"]["desktop_actions_enabled"] is False

    # 5. Second attempt with the SAME single-use invite code -> 400 Bad Request
    res2 = client.post(
        "/auth/register",
        json={
            "email": "second_user@example.com",
            "password": "Password123!",
            "invite_code": code,
        },
    )
    assert res2.status_code == 400
    assert "Invalid or expired invite code" in res2.json()["detail"]


def test_account_lockout(client, monkeypatch):
    monkeypatch.setattr(settings, "account_lockout_max_attempts", 3)
    monkeypatch.setattr(settings, "account_lockout_duration_minutes", 15)

    client.post("/auth/register", json={"email": "target@example.com", "password": "CorrectPassword123!"})

    # 3 consecutive bad logins
    for _ in range(3):
        res = client.post("/auth/login", json={"email": "target@example.com", "password": "WrongPassword!"})
        assert res.status_code == 401

    # 4th login attempt -> Account is locked (HTTP 423)
    locked_res = client.post("/auth/login", json={"email": "target@example.com", "password": "CorrectPassword123!"})
    assert locked_res.status_code == 423
    assert "Account is temporarily locked" in locked_res.json()["detail"]


def test_csrf_protection_in_production(client, monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "secure_cookies", False)

    reg_res = client.post("/auth/register", json={"email": "csrf_test@example.com", "password": "Password123!"})
    assert reg_res.status_code == 201

    # Refresh with cookie but MISSING X-CSRF-Token header in production -> 403 Forbidden
    refresh_no_csrf = client.post("/auth/refresh")
    assert refresh_no_csrf.status_code == 403
    assert "CSRF" in refresh_no_csrf.json()["detail"]

    # Extract csrf_token cookie
    csrf_cookie = client.cookies.get("csrf_token")
    assert csrf_cookie is not None

    # Refresh with matching X-CSRF-Token header -> 200 OK
    refresh_with_csrf = client.post("/auth/refresh", headers={"X-CSRF-Token": csrf_cookie})
    assert refresh_with_csrf.status_code == 200
    assert refresh_with_csrf.json()["access_token"]


def test_health_live_and_ready_endpoints(client):
    res_live = client.get("/health/live")
    assert res_live.status_code == 200
    assert res_live.json()["status"] == "live"

    res_ready = client.get("/health/ready")
    assert res_ready.status_code == 200
    assert res_ready.json()["status"] == "ready"


def test_health_providers_requires_admin(client):
    # Unauthenticated -> 401
    res = client.get("/health/providers")
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_validate_configured_models_detects_shutdown_ids():
    from app.core.validator import validate_configured_models

    s = Settings(
        gemini_llm_model="gemini-2.0-flash",
        gemini_embedding_model="text-embedding-004",
        jwt_secret_key="a" * 32,
    )
    warnings = await validate_configured_models(s)
    assert any("gemini-2.0-flash" in w for w in warnings)
    assert any("text-embedding-004" in w for w in warnings)


@pytest.mark.asyncio
async def test_validate_configured_models_passes_for_active_models():
    """Test that currently active/valid model names pass validation without warnings."""
    from app.core.validator import validate_configured_models

    s = Settings(
        gemini_llm_model="gemini-3.8-flash",
        gemini_embedding_model="gemini-embedding-2",
        groq_llm_model="qwen/qwen3.8-27b",  # Use active model, not deprecated llama-3.3-70b-versatile
        groq_stt_model="whisper-large-v3-turbo",
        deepgram_stt_model="nova-3",
        deepgram_tts_model="aura-asteria-en",
        jwt_secret_key="a" * 32,
    )
    warnings = await validate_configured_models(s)
    assert len(warnings) == 0


@pytest.mark.asyncio
async def test_validate_configured_models_warns_on_preview_models():
    from app.core.validator import validate_configured_models

    s = Settings(
        gemini_llm_model="gemini-3-flash-preview",
        gemini_embedding_model="gemini-embedding-2",
        groq_llm_model="qwen/qwen3.8-27b",
        groq_stt_model="whisper-large-v3-turbo",
        jwt_secret_key="a" * 32,
    )
    warnings = await validate_configured_models(s)
    assert any("[PREVIEW MODEL]" in w and "gemini-3-flash-preview" in w for w in warnings)


def test_cli_create_admin_warns_on_cli_password(caplog):
    import subprocess
    import sys
    from app.cli import main

    test_args = ["app.cli", "create-admin", "--email", "cli_test@example.com", "--password", "SecretPass123!"]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sys, "argv", test_args)
        # Avoid running real db in unit test
        async def dummy_create(email, password):
            pass
        from app import cli
        mp.setattr(cli, "create_admin_cmd", dummy_create)
        with caplog.at_level("WARNING"):
            main()
        assert any("[SECURITY WARNING]" in record.message for record in caplog.records)


def test_cli_create_admin_reads_from_env(monkeypatch, caplog):
    import sys
    from app.cli import main

    monkeypatch.setenv("ADMIN_PASSWORD", "EnvSecretPass123!")
    test_args = ["app.cli", "create-admin", "--email", "cli_env@example.com"]
    monkeypatch.setattr(sys, "argv", test_args)

    captured_pass = []
    async def dummy_create(email, password):
        captured_pass.append(password)

    from app import cli
    monkeypatch.setattr(cli, "create_admin_cmd", dummy_create)
    main()
    assert captured_pass == ["EnvSecretPass123!"]


@pytest.mark.asyncio
async def test_ratelimit_redis_path_and_fallback():
    import fakeredis.aioredis as fake_aioredis
    from app.middleware.security import RateLimitMiddleware
    from starlette.datastructures import Headers

    class DummyApp:
        pass

    middleware = RateLimitMiddleware(DummyApp())
    # Attach a fakeredis client to test the Redis path
    fake_client = fake_aioredis.FakeRedis(decode_responses=True)
    middleware._redis_client = fake_client

    bucket = []
    # Test Redis path succeeds within limit
    allowed1 = await middleware._check_rate_async("api", "10.0.0.1", 2, bucket, window=60.0)
    allowed2 = await middleware._check_rate_async("api", "10.0.0.1", 2, bucket, window=60.0)
    allowed3 = await middleware._check_rate_async("api", "10.0.0.1", 2, bucket, window=60.0)
    assert allowed1 is True
    assert allowed2 is True
    assert allowed3 is False

    # Test in-memory fallback when Redis client raises an exception
    class BrokenRedis:
        def pipeline(self):
            raise RuntimeError("Redis connection lost")

    middleware._redis_client = BrokenRedis()
    in_memory_bucket = []
    fallback_allowed1 = await middleware._check_rate_async("api", "10.0.0.2", 2, in_memory_bucket, window=60.0)
    fallback_allowed2 = await middleware._check_rate_async("api", "10.0.0.2", 2, in_memory_bucket, window=60.0)
    fallback_allowed3 = await middleware._check_rate_async("api", "10.0.0.2", 2, in_memory_bucket, window=60.0)
    assert fallback_allowed1 is True
    assert fallback_allowed2 is True
    assert fallback_allowed3 is False


@pytest.mark.asyncio
async def test_ratelimit_health_bypass_and_fixed_window_ttl(client):
    """Health probes bypass rate limiting and Redis TTL is only set once per window."""
    import fakeredis.aioredis as fake_aioredis
    from app.core.config import settings
    from app.middleware.security import RateLimitMiddleware

    class DummyApp:
        pass

    middleware = RateLimitMiddleware(DummyApp())
    fake_client = fake_aioredis.FakeRedis(decode_responses=True)
    middleware._redis_client = fake_client

    # First call sets TTL; second call must not reset a shortened TTL
    assert await middleware._check_rate_async("api", "10.0.0.9", 5, [], window=60.0) is True
    await fake_client.expire("ratelimit:api:10.0.0.9", 15)
    assert await middleware._check_rate_async("api", "10.0.0.9", 5, [], window=60.0) is True
    ttl_after = await fake_client.ttl("ratelimit:api:10.0.0.9")
    assert 0 < ttl_after <= 15

    # Health endpoints remain accessible even if API limit is set to 1
    orig_limit = settings.rate_limit_api_per_minute
    settings.rate_limit_api_per_minute = 1
    try:
        for _ in range(5):
            assert client.get("/health").status_code == 200
            assert client.get("/health/live").status_code == 200
            assert client.get("/health/ready").status_code == 200
    finally:
        settings.rate_limit_api_per_minute = orig_limit


@pytest.mark.asyncio
async def test_validate_configured_models_uses_gemini_header(monkeypatch):
    import httpx
    from app.core.validator import validate_configured_models

    captured_calls: list[tuple[str, dict[str, str]]] = []

    async def mock_get(self, url, *args, **kwargs):
        captured_calls.append((str(url), dict(kwargs.get("headers") or {})))
        return httpx.Response(status_code=200, json={}, request=httpx.Request("GET", str(url)))

    monkeypatch.setattr(httpx.AsyncClient, "get", mock_get)
    s = Settings(
        gemini_api_key="AIza_header_test_key",
        gemini_llm_model="gemini-3.5-flash-lite",
        gemini_embedding_model="gemini-embedding-2",
        groq_api_key="",
        jwt_secret_key="a" * 32,
    )
    warnings = await validate_configured_models(s)
    assert warnings == []
    assert len(captured_calls) >= 2
    for url, headers in captured_calls:
        assert "key=" not in url
        assert headers.get("x-goog-api-key") == "AIza_header_test_key"


