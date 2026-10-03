"""Middleware to propagate correlation IDs across incoming HTTP requests."""

from __future__ import annotations

from uuid import uuid4
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from app.core.logging import clear_log_context, set_log_context


class CorrelationIdMiddleware(BaseHTTPMiddleware):
    """Extract or generate correlation identifiers and bind them to the logging context."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        session_id = request.headers.get("X-Session-ID") or request.headers.get("x-session-id")
        conversation_id = (
            request.headers.get("X-Conversation-ID")
            or request.headers.get("x-conversation-id")
            or str(uuid4())
        )

        set_log_context(session_id=session_id, conversation_id=conversation_id)
        try:
            response = await call_next(request)
            if session_id:
                response.headers["X-Session-ID"] = session_id
            response.headers["X-Conversation-ID"] = conversation_id
            return response
        finally:
            clear_log_context()
