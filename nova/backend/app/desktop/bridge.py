"""DesktopBridge — communicates with the local companion via LiveKit RPC."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from app.desktop.schemas import DesktopActionResult

logger = logging.getLogger("nova.desktop.bridge")

# The companion joins the user's room with this identity pattern.
COMPANION_IDENTITY_PREFIX = "companion:"

# RPC method name the companion registers.
RPC_METHOD = "desktop_action"

# Timeout for a single RPC call in seconds.
RPC_TIMEOUT_SECONDS = 10.0


class DesktopBridge:
    """Send validated desktop action requests to the local companion over LiveKit RPC.

    The bridge locates the companion participant in the user's LiveKit room
    (identity ``companion:{user_id}``, attribute ``role=desktop-companion``)
    and issues an RPC call. The companion independently validates the action
    against its own allow-list before executing.
    """

    def __init__(self, room: Any, user_id: str) -> None:
        self._room = room
        self._user_id = user_id
        self._companion_identity = f"{COMPANION_IDENTITY_PREFIX}{user_id}"

    def _find_companion(self) -> Any | None:
        """Locate the companion participant in the room by identity and attribute."""
        user_clean = self._user_id.replace("-", "").lower()
        expected_identities = {
            f"{COMPANION_IDENTITY_PREFIX}{self._user_id}".lower(),
            f"{COMPANION_IDENTITY_PREFIX}{user_clean}",
        }
        for identity, participant in self._room.remote_participants.items():
            norm_id = str(identity).replace("-", "").lower()
            if str(identity).lower() in expected_identities or norm_id == f"{COMPANION_IDENTITY_PREFIX}{user_clean}":
                attrs = getattr(participant, "attributes", {}) or {}
                if attrs.get("role") == "desktop-companion":
                    return participant
        return None

    async def execute(self, action: str, payload: dict[str, Any]) -> DesktopActionResult:
        """Send an action request to the companion and return the result.

        Args:
            action: One of ``open_app``, ``open_site``, ``search_web``.
            payload: Action-specific parameters already validated by the backend.

        Returns:
            ``DesktopActionResult`` with the outcome.
        """
        companion = self._find_companion()
        if companion is None:
            logger.warning(
                "companion not found in room for user %s (expected identity '%s')",
                self._user_id,
                self._companion_identity,
            )
            return DesktopActionResult(
                ok=False,
                message=(
                    "Desktop companion is offline. Please start the companion app on your PC "
                    "and try again."
                ),
                code="companion_offline",
            )

        request_payload = json.dumps({"action": action, **payload})

        try:
            target_identity = getattr(companion, "identity", self._companion_identity)
            response_str = await asyncio.wait_for(
                self._room.local_participant.perform_rpc(
                    destination_identity=target_identity,
                    method=RPC_METHOD,
                    payload=request_payload,
                ),
                timeout=RPC_TIMEOUT_SECONDS,
            )
            response = json.loads(response_str)
            return DesktopActionResult(
                ok=response.get("ok", False),
                message=response.get("message", ""),
                code=response.get("code", "success" if response.get("ok") else "error"),
            )
        except asyncio.TimeoutError:
            logger.error("RPC call to companion timed out for user %s", self._user_id)
            return DesktopActionResult(
                ok=False,
                message="Desktop companion did not respond in time.",
                code="timeout",
            )
        except Exception as exc:
            logger.exception("RPC call to companion failed: %s", exc)
            return DesktopActionResult(
                ok=False,
                message=f"Communication error with desktop companion: {exc}",
                code="error",
            )

