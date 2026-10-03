"""Lazy Supabase client configuration.

This client is intentionally separate from the existing PostgreSQL engine.
Supabase REST/API access uses SUPABASE_URL and SUPABASE_KEY; DATABASE_URL
continues to control the application's PostgreSQL connection.
"""

from functools import lru_cache

from supabase import Client, create_client

from app.core.config import settings


@lru_cache
def get_supabase_client() -> Client:
    """Return the configured Supabase client without performing a request."""

    if not settings.supabase_url or not settings.supabase_key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_KEY must be configured")
    return create_client(settings.supabase_url, settings.supabase_key)
