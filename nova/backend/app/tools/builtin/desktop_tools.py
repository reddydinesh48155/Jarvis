"""Desktop tools for JARVIS mode — open apps, open sites, search web.

These tools are registered in the ToolRegistry so the LLM-based DesktopAgent
can use them for fuzzy requests. Simple commands use the fast-path parser
directly and skip these tools entirely.
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel, Field

from app.desktop.rate_limiter import desktop_rate_limiter
from app.desktop.schemas import DesktopActionResult, SearchEngine
from app.desktop.validators import (
    is_allowlisted_host,
    is_lookalike_host,
    validate_open_app,
    validate_open_site,
    validate_search_web,
    get_allowed_apps,
    get_allowed_sites,
)
from app.tools.audit import audit_logger
from app.tools.base import BaseTool, PermissionLevel, SecurityError, ToolContext

logger = logging.getLogger("nova.tools.desktop")


# ── Input schemas ────────────────────────────────────────────────────


class OpenAppInput(BaseModel):
    app: str = Field(..., description="Application name or alias (e.g. 'notepad', 'vs code').")


class OpenSiteInput(BaseModel):
    site: str = Field(..., description="Site name or domain (e.g. 'youtube', 'google.com').")
    url: str | None = Field(None, description="Full HTTPS URL to open. Auto-built from site if omitted.")


class SearchWebInput(BaseModel):
    engine: str = Field(..., description="Search engine: 'google' or 'youtube'.")
    query: str = Field(..., min_length=1, max_length=200, description="The search query.")


# ── Shared helpers ───────────────────────────────────────────────────


def _check_rate_limit(ctx: ToolContext | None) -> DesktopActionResult | None:
    """Return an error result if rate limit is exceeded, else None."""
    user_id = (ctx.user_id if ctx else None) or "anonymous"
    if not desktop_rate_limiter.allow(user_id):
        return DesktopActionResult(
            ok=False,
            message="Rate limit exceeded — too many desktop actions. Please wait a moment.",
            code="rate_limited",
        )
    return None


async def _check_desktop_enabled(ctx: ToolContext | None) -> DesktopActionResult | None:
    """Check if desktop actions are enabled for this user. Enforced server-side."""
    if ctx is not None and ctx.metadata.get("desktop_actions_enabled") is False:
        return DesktopActionResult(
            ok=False,
            message="Desktop actions are disabled in your settings.",
            code="denied",
        )
    if ctx and ctx.user_id:
        try:
            from app.desktop.service import get_user_desktop_settings
            settings = await get_user_desktop_settings(ctx.user_id)
            if not settings.get("desktop_actions_enabled", True):
                return DesktopActionResult(
                    ok=False,
                    message="Desktop actions are disabled in your settings.",
                    code="denied",
                )
        except Exception:
            pass
    return None


async def _send_to_companion(
    ctx: ToolContext | None,
    action: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Attempt to send the action to the companion via the DesktopBridge.

    The bridge is expected to be available in ``ctx.metadata["desktop_bridge"]``
    when the pipeline runs inside a LiveKit room. Outside of a room (tests,
    REST API), return a result indicating the companion is offline.
    """
    bridge = (ctx.metadata if ctx else {}).get("desktop_bridge")
    if bridge is None:
        return {
            "ok": False,
            "message": "Desktop companion is not available in this context.",
            "code": "companion_offline",
        }

    result: DesktopActionResult = await bridge.execute(action, payload)
    return result.model_dump()


# ── Tool implementations ────────────────────────────────────────────


class OpenApplicationTool(BaseTool):
    """Open an allow-listed desktop application."""

    name = "open_application"
    description = (
        "Open a desktop application on the user's computer. "
        "Supported apps: " + ", ".join(get_allowed_apps().keys()) + "."
    )
    input_schema = OpenAppInput
    permission_level = PermissionLevel.LOW
    timeout_seconds = 15.0

    async def execute(self, params: Any, context: ToolContext | None = None) -> Any:
        disabled_err = await _check_desktop_enabled(context)
        if disabled_err:
            return disabled_err.model_dump()

        rate_err = _check_rate_limit(context)
        if rate_err:
            return rate_err.model_dump()

        app_name = params.app if isinstance(params, OpenAppInput) else params.get("app", "")
        canonical, err = validate_open_app(app_name)
        if canonical is None:
            return DesktopActionResult(ok=False, message=err, code="validation_error").model_dump()

        return await _send_to_companion(context, "open_app", {"app": canonical})


class OpenWebsiteTool(BaseTool):
    """Open a website in the user's default browser.

    Allow-listed hosts are LOW risk. Non-allow-listed HTTPS hosts go through
    the Part 8 confirmation flow (MEDIUM risk). Other schemes are always
    rejected.
    """

    name = "open_website"
    description = (
        "Open a website on the user's computer. "
        "Allow-listed sites: " + ", ".join(get_allowed_sites().keys()) + ". "
        "Other HTTPS sites require user confirmation."
    )
    input_schema = OpenSiteInput
    permission_level = PermissionLevel.LOW  # Elevated per-call for non-allow-listed hosts
    timeout_seconds = 15.0

    async def execute(self, params: Any, context: ToolContext | None = None) -> Any:
        disabled_err = await _check_desktop_enabled(context)
        if disabled_err:
            return disabled_err.model_dump()

        rate_err = _check_rate_limit(context)
        if rate_err:
            return rate_err.model_dump()

        site = params.site if isinstance(params, OpenSiteInput) else params.get("site", "")
        url = params.url if isinstance(params, OpenSiteInput) else params.get("url")

        safe_url, err = validate_open_site(site, url)
        if safe_url is None:
            return DesktopActionResult(ok=False, message=err, code="validation_error").model_dump()

        # Determine if this host requires HITL confirmation
        from urllib.parse import urlparse

        parsed = urlparse(safe_url)
        host = (parsed.hostname or "").lower().removeprefix("www.")

        if is_lookalike_host(host):
            raise SecurityError(f"Suspicious lookalike host: {host}")

        if not is_allowlisted_host(host):
            # Non-allow-listed host — require confirmation (Part 8 flow)
            ctx = context or ToolContext()
            if not ctx.confirmed:
                return {
                    "ok": False,
                    "message": f"Opening '{host}' requires your confirmation. Proceed?",
                    "code": "requires_confirmation",
                    "requires_confirmation": True,
                    "url": safe_url,
                }

        return await _send_to_companion(context, "open_site", {"url": safe_url})


class SearchWebTool(BaseTool):
    """Search Google or YouTube — URL is built server-side."""

    name = "search_web"
    description = (
        "Search Google or YouTube. The search URL is built server-side for safety. "
        "Supported engines: google, youtube."
    )
    input_schema = SearchWebInput
    permission_level = PermissionLevel.LOW
    timeout_seconds = 15.0

    async def execute(self, params: Any, context: ToolContext | None = None) -> Any:
        disabled_err = await _check_desktop_enabled(context)
        if disabled_err:
            return disabled_err.model_dump()

        rate_err = _check_rate_limit(context)
        if rate_err:
            return rate_err.model_dump()

        engine = params.engine if isinstance(params, SearchWebInput) else params.get("engine", "")
        query = params.query if isinstance(params, SearchWebInput) else params.get("query", "")

        url, err = validate_search_web(engine, query)
        if url is None:
            return DesktopActionResult(ok=False, message=err, code="validation_error").model_dump()

        return await _send_to_companion(
            context, "search_web", {"engine": engine, "query": query, "url": url}
        )

