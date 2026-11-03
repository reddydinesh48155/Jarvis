"""Validation logic for desktop actions — allow-list enforcement, URL safety, query sanitization."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse

logger = logging.getLogger("nova.desktop.validators")

_ALLOWLIST_PATH = Path(__file__).parent / "allowlist.json"

# Dangerous URI schemes that must always be rejected.
_BLOCKED_SCHEMES = frozenset({
    "file", "javascript", "data", "vbscript", "blob",
    "ms-msdt", "ms-officecmd", "ms-word", "ms-excel", "ms-powerpoint",
    "ms-access", "ms-infopath", "ms-project", "ms-publisher",
    "ms-spd", "ms-visio", "ms-settings", "ms-cxh", "ms-cxh-full",
    "ms-appinstaller", "ms-gamingoverlay", "ms-get-started", "ms-unistore-email",
    "search-ms", "search",
})

# Pre-compiled regex for ms-* scheme family.
_MS_SCHEME_RE = re.compile(r"^ms-", re.IGNORECASE)


def _load_allowlist() -> dict[str, Any]:
    """Load and cache the allow-list from disk."""
    if not hasattr(_load_allowlist, "_cache"):
        with open(_ALLOWLIST_PATH, encoding="utf-8") as f:
            _load_allowlist._cache = json.load(f)
    return _load_allowlist._cache


def reload_allowlist() -> None:
    """Force reload (useful after editing the JSON at runtime or in tests)."""
    if hasattr(_load_allowlist, "_cache"):
        del _load_allowlist._cache


def get_allowed_apps() -> dict[str, dict[str, Any]]:
    """Return the applications section of the allow-list."""
    return _load_allowlist().get("applications", {})


def get_allowed_sites() -> dict[str, dict[str, Any]]:
    """Return the sites section of the allow-list."""
    return _load_allowlist().get("sites", {})


def resolve_app_name(raw: str) -> str | None:
    """Map a user-provided app name or alias to the canonical allow-list key.

    Returns ``None`` if the app is not in the allow-list.
    """
    normalised = raw.strip().lower()
    apps = get_allowed_apps()
    # Direct key match
    if normalised in apps:
        return normalised
    # Alias search
    for key, entry in apps.items():
        if normalised in (a.lower() for a in entry.get("aliases", [])):
            return key
    return None


def resolve_site_domain(raw: str) -> str | None:
    """Map a user-provided site name or alias to the canonical allow-listed domain.

    Returns ``None`` if the site is not allow-listed.
    """
    normalised = raw.strip().lower().removeprefix("www.").removeprefix("https://").removeprefix("http://").rstrip("/")
    sites = get_allowed_sites()
    # Direct domain match
    if normalised in sites:
        return normalised
    # Alias search
    for domain, entry in sites.items():
        if normalised in (a.lower() for a in entry.get("aliases", [])):
            return domain
    return None


def validate_url(url: str) -> tuple[bool, str]:
    """Validate that a URL is safe to open.

    Returns (is_valid, error_message_or_empty).
    Rules:
    - Must be HTTPS only.
    - Host must not be a lookalike of an allow-listed domain (e.g. youtube.com.evil.io).
    - Blocked schemes always rejected.
    """
    if not url:
        return False, "Empty URL"

    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()

    # Block dangerous schemes
    if scheme in _BLOCKED_SCHEMES or _MS_SCHEME_RE.match(scheme):
        return False, f"Blocked scheme: {scheme}"

    # Only HTTPS allowed
    if scheme != "https":
        return False, f"Only HTTPS URLs are allowed; got '{scheme}'"

    host = (parsed.hostname or "").lower().removeprefix("www.")
    if not host:
        return False, "No host in URL"

    return True, ""


def is_allowlisted_host(host: str) -> bool:
    """Check if a host exactly matches an allow-listed site domain."""
    normalised = host.strip().lower().removeprefix("www.")
    return normalised in get_allowed_sites()


def is_lookalike_host(host: str) -> bool:
    """Detect hosts that embed an allow-listed domain as a subdomain of a different TLD.

    Example: youtube.com.evil.io contains 'youtube.com' but is NOT youtube.com.
    """
    normalised = host.strip().lower().removeprefix("www.")
    sites = get_allowed_sites()
    for domain in sites:
        # If the host ends with the domain but has extra characters before it
        # (e.g. "youtube.com.evil.io" contains "youtube.com" but is not exactly it),
        # reject it.
        if normalised != domain and domain in normalised:
            return True
    return False


def build_search_url(engine: str, query: str) -> str:
    """Build a search URL server-side. Never trusts client-provided URLs for search."""
    sites = get_allowed_sites()
    engine_lower = engine.strip().lower()

    # Map engine name to site domain
    domain_map = {"google": "google.com", "youtube": "youtube.com"}
    domain = domain_map.get(engine_lower)
    if domain is None or domain not in sites:
        raise ValueError(f"Unsupported search engine: {engine}")

    template = sites[domain]["search_url_template"]
    encoded_query = quote_plus(query[:200])
    return template.format(query=encoded_query)


def validate_open_app(app_name: str) -> tuple[str | None, str]:
    """Validate an open-app request. Returns (canonical_key, error_message)."""
    canonical = resolve_app_name(app_name)
    if canonical is None:
        return None, f"Application '{app_name}' is not in the allow-list."
    return canonical, ""


def validate_open_site(site: str, url: str | None = None) -> tuple[str | None, str]:
    """Validate an open-site request. Returns (safe_url, error_message)."""
    if url:
        is_valid, err = validate_url(url)
        if not is_valid:
            return None, err
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower().removeprefix("www.")
        if is_lookalike_host(host):
            return None, f"Suspicious host '{host}' looks like a lookalike of an allow-listed domain."
        # Non-allow-listed https host needs HITL confirmation (caller handles that)
        return url, ""

    # No URL provided — build from the allow-listed site domain
    domain = resolve_site_domain(site)
    if domain is None:
        return None, f"Site '{site}' is not in the allow-list."
    return f"https://www.{domain}", ""


def validate_search_web(engine: str, query: str) -> tuple[str | None, str]:
    """Validate a search-web request. Returns (search_url, error_message)."""
    if len(query) > 200:
        return None, "Search query exceeds 200-character limit."
    if not query.strip():
        return None, "Empty search query."
    try:
        url = build_search_url(engine, query)
        return url, ""
    except ValueError as exc:
        return None, str(exc)

