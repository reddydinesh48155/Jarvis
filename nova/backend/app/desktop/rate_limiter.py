"""Per-user rate limiter for desktop actions — sliding-window, in-memory."""

from __future__ import annotations

import time
import logging
from collections import defaultdict, deque

logger = logging.getLogger("nova.desktop.rate_limiter")

# Default: 10 desktop actions per user per 60-second window.
DEFAULT_MAX_ACTIONS = 10
DEFAULT_WINDOW_SECONDS = 60.0


class DesktopRateLimiter:
    """Sliding-window rate limiter keyed by user_id."""

    def __init__(
        self,
        max_actions: int = DEFAULT_MAX_ACTIONS,
        window_seconds: float = DEFAULT_WINDOW_SECONDS,
    ) -> None:
        self.max_actions = max_actions
        self.window_seconds = window_seconds
        self._timestamps: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, user_id: str) -> bool:
        """Return True if the user is within the rate limit."""
        now = time.monotonic()
        timestamps = self._timestamps[user_id]

        # Evict expired entries
        while timestamps and (now - timestamps[0]) > self.window_seconds:
            timestamps.popleft()

        if len(timestamps) >= self.max_actions:
            logger.warning(
                "rate limit exceeded for user %s: %d actions in %.0fs window",
                user_id,
                len(timestamps),
                self.window_seconds,
            )
            return False

        timestamps.append(now)
        return True

    def reset(self, user_id: str | None = None) -> None:
        """Reset rate-limit state. If user_id is None, reset all users."""
        if user_id is None:
            self._timestamps.clear()
        else:
            self._timestamps.pop(user_id, None)


# Global singleton
desktop_rate_limiter = DesktopRateLimiter()

