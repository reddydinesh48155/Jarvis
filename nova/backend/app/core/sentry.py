"""Sentry SDK initialization with automated secret and transcript scrubbing."""

from __future__ import annotations

import logging
from typing import Any

from app.core.config import settings

logger = logging.getLogger("nova.core.sentry")

SENSITIVE_KEY_SUBSTRINGS = (
    "password",
    "secret",
    "token",
    "auth",
    "key",
    "cookie",
    "transcript",
    "prompt",
    "audio",
    "jwt",
)


def _scrub_dict(data: dict[str, Any]) -> dict[str, Any]:
    scrubbed: dict[str, Any] = {}
    for k, v in data.items():
        key_lower = str(k).lower()
        if any(sensitive in key_lower for sensitive in SENSITIVE_KEY_SUBSTRINGS):
            scrubbed[k] = "[SCRUBBED]"
        elif isinstance(v, dict):
            scrubbed[k] = _scrub_dict(v)
        elif isinstance(v, list):
            scrubbed[k] = [_scrub_dict(item) if isinstance(item, dict) else item for item in v]
        else:
            scrubbed[k] = v
    return scrubbed


def before_send_scrubber(event: dict[str, Any], hint: dict[str, Any]) -> dict[str, Any] | None:
    """Scrub sensitive credentials, tokens, API keys, and transcripts before sending to Sentry."""
    try:
        # Scrub request headers, cookies, and data
        if "request" in event and isinstance(event["request"], dict):
            req = event["request"]
            if "headers" in req and isinstance(req["headers"], dict):
                req["headers"] = _scrub_dict(req["headers"])
            if "cookies" in req:
                req["cookies"] = "[SCRUBBED]"
            if "data" in req and isinstance(req["data"], dict):
                req["data"] = _scrub_dict(req["data"])

        # Scrub breadcrumb data
        if "breadcrumbs" in event and isinstance(event["breadcrumbs"], dict):
            crumbs = event["breadcrumbs"].get("values", [])
            for c in crumbs:
                if "data" in c and isinstance(c["data"], dict):
                    c["data"] = _scrub_dict(c["data"])

        # Scrub extra / contexts
        if "extra" in event and isinstance(event["extra"], dict):
            event["extra"] = _scrub_dict(event["extra"])
        if "contexts" in event and isinstance(event["contexts"], dict):
            event["contexts"] = _scrub_dict(event["contexts"])

    except Exception as exc:
        logger.debug("Non-fatal error scrubbing Sentry event: %s", exc)

    return event


def init_sentry(service_name: str = "nova-backend") -> None:
    """Initialize Sentry SDK if SENTRY_DSN is configured."""
    if not settings.sentry_dsn or not settings.sentry_dsn.strip():
        logger.debug("Sentry DSN not configured; skipping Sentry initialization.")
        return

    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=settings.sentry_dsn,
            traces_sample_rate=settings.sentry_traces_sample_rate,
            environment=settings.environment,
            before_send=before_send_scrubber,
            send_default_pii=False,
        )
        logger.info("Sentry initialized for %s (env=%s)", service_name, settings.environment)
    except ImportError:
        logger.debug("sentry-sdk not installed; skipping initialization.")
    except Exception as exc:
        logger.warning("Failed to initialize Sentry SDK: %s", exc)

