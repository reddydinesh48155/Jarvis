"""Deepgram hosted STT and TTS provider implementations using HTTPX."""

from __future__ import annotations

import io
import logging
import wave
from collections.abc import AsyncIterator

import httpx

from app.core.config import settings
from app.voice.providers.base import (
    HttpClientMixin,
    ProviderError,
    STTProvider,
    TTSProvider,
    sanitize_error_text,
    sanitize_httpx_error,
)
from app.voice.providers.groq import pcm_to_wav

logger = logging.getLogger("nova.voice.providers.deepgram")


class DeepgramSTT(HttpClientMixin, STTProvider):
    """Hosted Speech-to-Text provider via Deepgram API."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        base_url: str = "https://api.deepgram.com/v1",
    ) -> None:
        self.api_key = api_key or settings.deepgram_api_key
        self.model = model or settings.deepgram_stt_model
        self.timeout = timeout or settings.provider_timeout_seconds
        self.base_url = base_url.rstrip("/")

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    async def transcribe(self, audio_data: bytes, sample_rate: int = 16000) -> str:
        if not audio_data:
            return ""
        if not self.is_configured:
            raise ProviderError("Deepgram API key is not configured")

        wav_bytes = pcm_to_wav(audio_data, sample_rate=sample_rate)
        url = f"{self.base_url}/listen?model={self.model}&smart_format=true"
        headers = {
            "Authorization": f"Token {self.api_key}",
            "Content-Type": "audio/wav",
        }

        try:
            client = self._get_http_client()
            response = await client.post(url, headers=headers, content=wav_bytes)
            if response.status_code == 429:
                raise ProviderError("Deepgram STT rate limit exceeded (429)")
            response.raise_for_status()
            data = response.json()
            channels = data.get("results", {}).get("channels", [])
            if channels:
                alternatives = channels[0].get("alternatives", [])
                if alternatives:
                    return str(alternatives[0].get("transcript", "")).strip()
            return ""
        except httpx.TimeoutException as exc:
            raise ProviderError(
                f"Deepgram STT timed out after {self.timeout}s: {sanitize_httpx_error(exc, self.api_key)}"
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise ProviderError(
                f"Deepgram STT HTTP error {exc.response.status_code}: {sanitize_httpx_error(exc, self.api_key)}"
            ) from exc
        except Exception as exc:
            if isinstance(exc, ProviderError):
                raise
            raise ProviderError(f"Deepgram STT failed: {sanitize_httpx_error(exc, self.api_key)}") from exc


class DeepgramTTS(HttpClientMixin, TTSProvider):
    """Hosted Text-to-Speech provider via Deepgram Aura API."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        chunk_size: int = 4096,
        sample_rate: int | None = None,
        base_url: str = "https://api.deepgram.com/v1",
    ) -> None:
        self.api_key = api_key or settings.deepgram_api_key
        self.model = model or settings.deepgram_tts_model
        self.timeout = timeout or settings.provider_timeout_seconds
        self.chunk_size = chunk_size
        self.sample_rate = sample_rate or settings.voice_sample_rate
        self.base_url = base_url.rstrip("/")

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    async def synthesize(self, text: str) -> AsyncIterator[bytes]:
        clean_text = text.strip()
        if not clean_text:
            return
        if not self.is_configured:
            raise ProviderError("Deepgram API key is not configured")

        url = (
            f"{self.base_url}/speak?model={self.model}"
            f"&encoding=linear16&sample_rate={self.sample_rate}&container=none"
        )
        headers = {
            "Authorization": f"Token {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {"text": clean_text}

        try:
            client = self._get_http_client()
            async with client.stream("POST", url, headers=headers, json=payload) as response:
                if response.status_code == 429:
                    raise ProviderError("Deepgram TTS rate limit exceeded (429)")
                if response.status_code >= 400:
                    body = await response.aread()
                    safe_body = sanitize_error_text(body.decode(errors="ignore"), secret=self.api_key)
                    raise ProviderError(
                        f"Deepgram TTS HTTP error {response.status_code}: {safe_body}"
                    )
                pending = b""
                async for chunk in response.aiter_bytes(chunk_size=self.chunk_size):
                    if not chunk:
                        continue
                    buf = pending + chunk
                    usable_len = len(buf) - (len(buf) % 2)
                    if usable_len > 0:
                        yield buf[:usable_len]
                    pending = buf[usable_len:]
        except httpx.TimeoutException as exc:
            raise ProviderError(
                f"Deepgram TTS timed out after {self.timeout}s: {sanitize_httpx_error(exc, self.api_key)}"
            ) from exc
        except Exception as exc:
            if isinstance(exc, ProviderError):
                raise
            raise ProviderError(f"Deepgram TTS failed: {sanitize_httpx_error(exc, self.api_key)}") from exc

