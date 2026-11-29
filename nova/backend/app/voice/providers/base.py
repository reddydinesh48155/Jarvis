"""Abstract base provider interfaces for STT, LLM, and TTS."""

from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from collections.abc import AsyncIterable, AsyncIterator
from dataclasses import dataclass, field
import re
from typing import Any

import httpx

_URL_PATTERN = re.compile(r"https?://[^\s'\"]+")
_SECRET_FIELD_PATTERN = re.compile(
    r"(?i)\b(x-goog-api-key|authorization|api[_-]?key|key)(\s*[:=]\s*)([^\s,'\"&}]+)"
)


def sanitize_error_text(text: str, secret: str | None = None) -> str:
    """Redact URLs, credential parameters, and explicit secret values from error text."""
    sanitized = _URL_PATTERN.sub("[REDACTED_URL]", text)
    sanitized = _SECRET_FIELD_PATTERN.sub(r"\1\2[REDACTED]", sanitized)
    if secret:
        sanitized = sanitized.replace(secret, "[REDACTED]")
    return sanitized


def sanitize_httpx_error(exc: Exception, secret: str | None = None) -> str:
    """Return a safe exception message without leaking request URLs or secrets."""
    if isinstance(exc, httpx.HTTPStatusError):
        raw = exc.response.text or exc.response.reason_phrase or f"HTTP {exc.response.status_code}"
    elif isinstance(exc, httpx.TimeoutException):
        return type(exc).__name__
    else:
        raw = str(exc) or type(exc).__name__
    return sanitize_error_text(raw, secret=secret)


class HttpClientMixin:
    """Reusable persistent httpx.AsyncClient scoped to the active event loop."""

    timeout: float
    _http_client: httpx.AsyncClient | None = None
    _http_loop: asyncio.AbstractEventLoop | None = None

    def _get_http_client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        if (
            self._http_client is None
            or self._http_client.is_closed
            or self._http_loop is not loop
        ):
            self._http_client = httpx.AsyncClient(timeout=self.timeout)
            self._http_loop = loop
        return self._http_client

    async def warm_up(self) -> None:
        """Open the underlying HTTP/TLS connection early so first turns skip handshake latency."""
        base_url = getattr(self, "base_url", None)
        if not base_url:
            return
        try:
            client = self._get_http_client()
            await client.get(base_url, timeout=3.0)
        except Exception:
            pass

    async def aclose(self) -> None:
        if self._http_client is not None and not self._http_client.is_closed:
            await self._http_client.aclose()
        self._http_client = None
        self._http_loop = None


@dataclass
class ChatMessage:
    """A single turn in an LLM conversation."""

    role: str  # "system" | "user" | "assistant"
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


class ProviderError(Exception):
    """Base exception for voice and model providers."""


class STTProvider(ABC):
    """Abstract interface for Speech-to-Text providers."""

    @abstractmethod
    async def transcribe(self, audio_data: bytes, sample_rate: int = 16000) -> str:
        """Transcribe raw 16-bit mono PCM audio bytes into text."""

    async def transcribe_stream(
        self, audio_stream: AsyncIterable[bytes], sample_rate: int = 16000
    ) -> AsyncIterator[str]:
        """Stream partial/final transcriptions from an incoming audio stream.

        Default fallback buffers the stream and yields the single final transcript.
        """
        chunks: list[bytes] = []
        async for chunk in audio_stream:
            chunks.append(chunk)
        if chunks:
            full_audio = b"".join(chunks)
            text = await self.transcribe(full_audio, sample_rate=sample_rate)
            if text:
                yield text


class LLMProvider(ABC):
    """Abstract interface for Language Model providers."""

    @abstractmethod
    async def generate_response(
        self,
        messages: list[ChatMessage],
        temperature: float = 0.7,
        max_tokens: int | None = None,
    ) -> str:
        """Generate a complete text response from conversation messages."""

    @abstractmethod
    async def stream_response(
        self,
        messages: list[ChatMessage],
        temperature: float = 0.7,
        max_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        """Stream text response tokens from conversation messages."""


class TTSProvider(ABC):
    """Abstract interface for Text-to-Speech providers."""

    @abstractmethod
    async def synthesize(self, text: str) -> AsyncIterator[bytes]:
        """Synthesize text into a stream of raw 16-bit mono PCM audio chunks."""

