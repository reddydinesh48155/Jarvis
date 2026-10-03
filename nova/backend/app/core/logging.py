"""Structured logging configuration with session and conversation correlation."""

from __future__ import annotations

import contextvars
import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any

# Context variables for distributed request/turn correlation
current_session_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "current_session_id", default=None
)
current_conversation_id: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "current_conversation_id", default=None
)


def set_log_context(
    session_id: str | None = None, conversation_id: str | None = None
) -> None:
    """Set the session and/or conversation correlation identifiers for current async context."""
    if session_id is not None:
        current_session_id.set(session_id)
    if conversation_id is not None:
        current_conversation_id.set(conversation_id)


def clear_log_context() -> None:
    """Reset session and conversation correlation identifiers."""
    current_session_id.set(None)
    current_conversation_id.set(None)


class StructuredLogFilter(logging.Filter):
    """Inject correlation context into all LogRecords passing through."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.session_id = current_session_id.get() or "-"
        record.conversation_id = current_conversation_id.get() or "-"
        return True


class StructuredLogFormatter(logging.Formatter):
    """Format logs with consistent timestamps, severity, module, and correlation IDs."""

    def __init__(self, json_format: bool = False) -> None:
        super().__init__()
        self.json_format = json_format

    def format(self, record: logging.LogRecord) -> str:
        session_id = getattr(record, "session_id", "-")
        conversation_id = getattr(record, "conversation_id", "-")
        timestamp = datetime.now(timezone.utc).isoformat()

        if self.json_format:
            payload: dict[str, Any] = {
                "timestamp": timestamp,
                "level": record.levelname,
                "logger": record.name,
                "message": record.getMessage(),
                "session_id": session_id,
                "conversation_id": conversation_id,
            }
            if record.exc_info:
                payload["exception"] = self.formatException(record.exc_info)
            return json.dumps(payload)

        # Standard human-readable structured line
        base = (
            f"[{timestamp}] [{record.levelname:<7}] [{record.name}] "
            f"[session={session_id} conv={conversation_id}] {record.getMessage()}"
        )
        if record.exc_info:
            base += f"\n{self.formatException(record.exc_info)}"
        return base


def setup_logging(level: int = logging.INFO, json_format: bool = False) -> None:
    """Initialize structured logging across the root and application loggers."""
    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    # Remove existing stream handlers to avoid double-logging
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(level)
    handler.addFilter(StructuredLogFilter())
    handler.setFormatter(StructuredLogFormatter(json_format=json_format))
    root_logger.addHandler(handler)
