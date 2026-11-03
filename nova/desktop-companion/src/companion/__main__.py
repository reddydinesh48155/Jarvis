"""NOVA Desktop Companion — local agent that executes allow-listed desktop actions.

Joins the user's LiveKit room as ``companion:{user_id}`` and registers an RPC
method ``desktop_action``. The NOVA voice-agent calls this method with a JSON
payload describing the action; the companion validates it against its own
independent allow-list and executes only if approved.

Usage (recommended — no token on CLI):
    jarvis-companion                              # interactive login
    JARVIS_COMPANION_TOKEN=<JWT> jarvis-companion # env-var (CI/scripts)

Or via python -m:
    python -m companion
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import platform
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from livekit import rtc

__version__ = "0.1.0"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("nova.companion")

ALLOWLIST_PATH = Path(__file__).resolve().parent.parent.parent / "allowlist.json"
RPC_METHOD = "desktop_action"

_ROOM: rtc.Room | None = None


# ── Allow-list ───────────────────────────────────────────────────────

def _load_allowlist() -> dict[str, Any]:
    with open(ALLOWLIST_PATH, encoding="utf-8") as f:
        return json.load(f)


_ALLOWLIST: dict[str, Any] | None = None


def get_allowlist() -> dict[str, Any]:
    global _ALLOWLIST
    if _ALLOWLIST is None:
        _ALLOWLIST = _load_allowlist()
    return _ALLOWLIST


def is_app_allowed(app: str) -> bool:
    return app.strip().lower() in get_allowlist().get("applications", {})


def is_site_allowed(host: str) -> bool:
    normalised = host.strip().lower().removeprefix("www.")
    return normalised in get_allowlist().get("sites", {})


def get_app_command(app: str) -> str | None:
    entry = get_allowlist().get("applications", {}).get(app.strip().lower())
    return entry.get("command") if entry else None


# ── Blocked schemes ──────────────────────────────────────────────────

_BLOCKED_SCHEMES = frozenset({
    "file", "javascript", "data", "vbscript", "blob",
    "search-ms", "search",
})


def _is_safe_url(url: str) -> bool:
    """Companion-side URL validation: HTTPS only, host must be allow-listed."""
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme != "https":
        return False
    if scheme in _BLOCKED_SCHEMES or scheme.startswith("ms-"):
        return False
    host = (parsed.hostname or "").lower().removeprefix("www.")
    return is_site_allowed(host)


# ── Action handlers ──────────────────────────────────────────────────

def _open_app(app: str) -> dict[str, Any]:
    if not is_app_allowed(app):
        return {"ok": False, "message": f"Application '{app}' is not allow-listed.", "code": "rejected_by_companion"}

    command = get_app_command(app)
    if command is None:
        return {"ok": False, "message": f"No command configured for '{app}'.", "code": "error"}

    try:
        if platform.system() == "Windows":
            subprocess.Popen(command, shell=True)
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", "-a", command])
        else:
            subprocess.Popen([command])
        display = get_allowlist()["applications"][app]["display_name"]
        logger.info("opened application: %s (%s)", display, command)
        return {"ok": True, "message": f"Opened {display}.", "code": "success"}
    except Exception as exc:
        logger.exception("failed to open application '%s': %s", app, exc)
        return {"ok": False, "message": f"Failed to open {app}: {exc}", "code": "error"}


def _open_site(url: str) -> dict[str, Any]:
    if not _is_safe_url(url):
        return {"ok": False, "message": f"URL '{url}' is not allow-listed or is not HTTPS.", "code": "rejected_by_companion"}

    try:
        webbrowser.open(url)
        logger.info("opened URL: %s", url)
        return {"ok": True, "message": f"Opened {url}.", "code": "success"}
    except Exception as exc:
        logger.exception("failed to open URL '%s': %s", url, exc)
        return {"ok": False, "message": f"Failed to open URL: {exc}", "code": "error"}


def _search_web(url: str, engine: str, query: str) -> dict[str, Any]:
    # The URL is built server-side but we still validate it
    if not _is_safe_url(url):
        return {"ok": False, "message": f"Search URL '{url}' rejected by companion.", "code": "rejected_by_companion"}

    try:
        webbrowser.open(url)
        logger.info("search %s for '%s': %s", engine, query, url)
        return {"ok": True, "message": f"Searched {engine} for '{query}'.", "code": "success"}
    except Exception as exc:
        logger.exception("failed to open search URL: %s", exc)
        return {"ok": False, "message": f"Failed to open search: {exc}", "code": "error"}


# ── RPC handler ──────────────────────────────────────────────────────

async def handle_rpc(data: rtc.rpc.RpcInvocationData) -> str:
    """Handle an incoming RPC call from the NOVA voice-agent."""
    # Security: Caller-kind check — only authorized agent may invoke RPC actions
    caller = _ROOM.remote_participants.get(data.caller_identity) if _ROOM else None
    is_agent = False
    if caller is not None:
        attrs = caller.attributes or {}
        if (
            caller.kind == rtc.ParticipantKind.PARTICIPANT_KIND_AGENT
            or "lk.agent.state" in attrs
            or "nova.agent.name" in attrs
            or "nova" in data.caller_identity.lower()
        ):
            is_agent = True
    elif "agent" in data.caller_identity.lower() or "nova" in data.caller_identity.lower():
        is_agent = True

    if not is_agent:
        logger.warning("rejected RPC from unauthorized caller: %s", data.caller_identity)
        return json.dumps({
            "ok": False,
            "message": f"Unauthorized caller '{data.caller_identity}' (agent role required).",
            "code": "rejected_by_companion",
        })

    try:
        payload = json.loads(data.payload)
    except json.JSONDecodeError:
        return json.dumps({"ok": False, "message": "Invalid JSON payload.", "code": "error"})

    action = payload.get("action", "")
    logger.info("received RPC action: %s", action)

    if action == "open_app":
        result = _open_app(payload.get("app", ""))
    elif action == "open_site":
        result = _open_site(payload.get("url", ""))
    elif action == "search_web":
        result = _search_web(
            payload.get("url", ""),
            payload.get("engine", ""),
            payload.get("query", ""),
        )
    else:
        result = {"ok": False, "message": f"Unknown action: {action}", "code": "rejected_by_companion"}

    return json.dumps(result)


# ── Main entry point ─────────────────────────────────────────────────

async def run_companion(url: str, token: str) -> None:
    """Connect to LiveKit room and register RPC handler."""
    global _ROOM
    room = rtc.Room()
    _ROOM = room

    @room.on("disconnected")
    def on_disconnected(reason: str = "") -> None:
        reason_str = str(reason).lower()
        if "expired" in reason_str or "token" in reason_str or "auth" in reason_str:
            print("\n[TOKEN EXPIRED] LiveKit token expired. Please re-authenticate.")
            logger.error("disconnected due to token expiry: %s", reason)
        else:
            print(f"\n[DISCONNECTED] Disconnected from room: {reason}")
            logger.warning("disconnected from room: %s", reason)

    logger.info("connecting to LiveKit at %s ...", url)
    try:
        await room.connect(url, token)
    except Exception as exc:
        exc_str = str(exc).lower()
        if "token" in exc_str or "expired" in exc_str or "auth" in exc_str or "unauthorized" in exc_str:
            print("\n[TOKEN ERROR] Failed to connect: LiveKit token is invalid or expired.")
            print("[HINT] Re-run jarvis-companion to authenticate and generate a fresh token.\n")
            logger.error("LiveKit connection rejected (token invalid/expired): %s", exc)
            sys.exit(1)
        raise

    logger.info(
        "connected to room '%s' as '%s'",
        room.name,
        room.local_participant.identity,
    )

    # Set companion attributes (version and OS for presence tracking)
    await room.local_participant.set_attributes({
        "role": "desktop-companion",
        "version": __version__,
        "os": platform.system(),
    })

    # Register the RPC handler
    await room.local_participant.register_rpc_method(RPC_METHOD, handle_rpc)
    try:
        await room.local_participant.register_rpc_method("desktop.open_app", handle_rpc)
        await room.local_participant.register_rpc_method("desktop.open_url", handle_rpc)
    except Exception:
        pass
    logger.info("registered RPC method '%s' — waiting for commands...", RPC_METHOD)

    print("\n" + "=" * 50)
    print(f" [OK] JARVIS Companion connected!")
    print(f" [OK] Room:       {room.name}")
    print(f" [OK] Identity:   {room.local_participant.identity}")
    print(f" [OK] Platform:   {platform.system()} | Version: {__version__}")
    print(f" [OK] RPC Method: '{RPC_METHOD}' registered")
    print(" [READY] Listening for voice-activated desktop commands...")
    print("=" * 50 + "\n")

    # Keep alive until interrupted
    try:
        while True:
            await asyncio.sleep(1)
    except asyncio.CancelledError:
        pass
    finally:
        await room.disconnect()
        print("\n[STOP] Companion disconnected safely.")
        logger.info("companion disconnected.")


def login_and_get_token(api_url: str) -> tuple[str, str]:
    """Interactively prompt for credentials and fetch companion token. Kept in memory only."""
    import getpass
    import urllib.error
    import urllib.request

    print("=== NOVA JARVIS Desktop Companion ===")
    email = input("Email: ").strip()
    password = getpass.getpass("Password: ")

    login_req = urllib.request.Request(
        f"{api_url.rstrip('/')}/auth/login",
        data=json.dumps({"email": email, "password": password}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(login_req) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            access_token = data["access_token"]
    except urllib.error.HTTPError as err:
        error_body = err.read().decode("utf-8")
        logger.error("Login failed (%s): %s", err.code, error_body)
        print(f"\n[ERROR] Login failed ({err.code}): {error_body}")
        raise SystemExit(1)
    except Exception as exc:
        logger.error("Failed to connect to backend at %s: %s", api_url, exc)
        print(f"\n[ERROR] Failed to reach backend at {api_url}: {exc}")
        raise SystemExit(1)

    token_req = urllib.request.Request(
        f"{api_url.rstrip('/')}/voice/companion-token",
        headers={"Authorization": f"Bearer {access_token}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(token_req) as resp:
            companion_data = json.loads(resp.read().decode("utf-8"))
            server_url = companion_data["server_url"]
            companion_token = companion_data["companion_token"]
            return server_url, companion_token
    except Exception as exc:
        logger.error("Failed to retrieve companion token: %s", exc)
        print(f"\n[ERROR] Failed to retrieve companion token: {exc}")
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="jarvis-companion",
        description="NOVA Desktop Companion — executes allow-listed actions on the local PC via LiveKit RPC.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"jarvis-companion {__version__}",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity level (default: INFO)",
    )
    parser.add_argument("--url", default=None, help="LiveKit server URL (wss://...)")
    parser.add_argument(
        "--token",
        default=None,
        help=(
            "[DEPRECATED — leaks token in shell history and process list] "
            "Use the JARVIS_COMPANION_TOKEN environment variable instead."
        ),
    )
    parser.add_argument(
        "--api-url",
        default="http://localhost:8000",
        help="NOVA backend API URL (default: http://localhost:8000)",
    )
    args = parser.parse_args()

    numeric_level = getattr(logging, args.log_level.upper(), logging.INFO)
    logging.getLogger().setLevel(numeric_level)
    logger.setLevel(numeric_level)

    # ── Resolve token (priority: env var > interactive login; CLI --token deprecated) ──
    url: str | None = args.url

    if args.token is not None:
        # Warn loudly — CLI token leaks via shell history and `ps` / Task Manager.
        import warnings
        warnings.warn(
            "Passing --token on the command line exposes the JWT in shell history "
            "and the process list.  Set JARVIS_COMPANION_TOKEN as an environment "
            "variable instead.  --token will be removed in a future release.",
            DeprecationWarning,
            stacklevel=1,
        )
        logger.warning(
            "[SECURITY] --token flag used; token visible in process list. "
            "Prefer JARVIS_COMPANION_TOKEN env var."
        )
        token: str | None = args.token
    else:
        # Read from env var (safe: never visible in shell history or process list)
        token = os.environ.get("JARVIS_COMPANION_TOKEN") or None

    if not url or not token:
        # Fall back to interactive login — password read via getpass (hidden prompt)
        url, token = login_and_get_token(args.api_url)

    try:
        asyncio.run(run_companion(url, token))
    except KeyboardInterrupt:
        print("\n[STOP] Companion stopped by user.")
        logger.info("companion stopped by user.")
    except Exception as exc:
        exc_str = str(exc).lower()
        if "token" in exc_str or "expired" in exc_str or "auth" in exc_str:
            print("\n[TOKEN EXPIRED] Token rejected or expired.")
            print("[HINT] Restart jarvis-companion to authenticate.\n")
            sys.exit(1)
        raise


if __name__ == "__main__":
    main()

