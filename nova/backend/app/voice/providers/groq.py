"""Groq hosted LLM and STT provider implementations using HTTPX."""

from __future__ import annotations

import io
import json
import logging
import wave
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.core.config import settings
from app.voice.providers.base import ChatMessage, HttpClientMixin, LLMProvider, ProviderError, STTProvider

logger = logging.getLogger("nova.voice.providers.groq")


def pcm_to_wav(pcm_bytes: bytes, sample_rate: int = 16000, channels: int = 1) -> bytes:
    """Wrap raw 16-bit mono PCM bytes into a standard WAV header."""
    if pcm_bytes.startswith(b"RIFF"):
        return pcm_bytes
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)  # 16-bit PCM = 2 bytes
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


class GroqLLM(HttpClientMixin, LLMProvider):
    """Hosted LLM provider via Groq's OpenAI-compatible API."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        base_url: str = "https://api.groq.com/openai/v1",
    ) -> None:
        self.api_key = api_key or settings.groq_api_key
        self.model = model or settings.groq_llm_model
        self.timeout = timeout or settings.provider_timeout_seconds
        self.base_url = base_url.rstrip("/")

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    def _headers(self) -> dict[str, str]:
        if not self.is_configured:
            raise ProviderError("Groq API key is not configured")
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _format_messages(self, messages: list[ChatMessage]) -> list[dict[str, str]]:
        return [{"role": msg.role, "content": msg.content} for msg in messages]

    async def generate_response(
        self,
        messages: list[ChatMessage],
        temperature: float = 0.7,
        max_tokens: int | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._format_messages(messages),
            "temperature": temperature,
            "stream": False,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        url = f"{self.base_url}/chat/completions"
        try:
            client = self._get_http_client()
            response = await client.post(url, headers=self._headers(), json=payload)
            if response.status_code == 429:
                raise ProviderError("Groq rate limit exceeded (429)")
            response.raise_for_status()
            data = response.json()
            choices = data.get("choices", [])
            if not choices:
                raise ProviderError("Groq response contained no choices")
            return str(choices[0].get("message", {}).get("content", "")).strip()
        except httpx.TimeoutException as exc:
            raise ProviderError(f"Groq LLM timed out after {self.timeout}s: {exc}") from exc
        except httpx.HTTPStatusError as exc:
            raise ProviderError(
                f"Groq LLM HTTP error {exc.response.status_code}: {exc.response.text}"
            ) from exc
        except Exception as exc:
            if isinstance(exc, ProviderError):
                raise
            raise ProviderError(f"Groq LLM call failed: {exc}") from exc

    async def stream_response(
        self,
        messages: list[ChatMessage],
        temperature: float = 0.7,
        max_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._format_messages(messages),
            "temperature": temperature,
            "stream": True,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        url = f"{self.base_url}/chat/completions"
        try:
            client = self._get_http_client()
            async with client.stream("POST", url, headers=self._headers(), json=payload) as response:
                if response.status_code == 429:
                    raise ProviderError("Groq rate limit exceeded (429)")
                if response.status_code >= 400:
                    body = await response.aread()
                    raise ProviderError(f"Groq HTTP error {response.status_code}: {body.decode(errors='ignore')}")

                async for line in response.aiter_lines():
                    line = line.strip()
                    if not line or line.startswith(":"):
                        continue
                    if line.startswith("data: "):
                        data_str = line[6:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                            choices = chunk.get("choices", [])
                            if choices:
                                delta = choices[0].get("delta", {})
                                content = delta.get("content")
                                if content:
                                    yield content
                        except json.JSONDecodeError:
                            continue
        except httpx.TimeoutException as exc:
            raise ProviderError(f"Groq streaming timed out after {self.timeout}s: {exc}") from exc
        except Exception as exc:
            if isinstance(exc, ProviderError):
                raise
            raise ProviderError(f"Groq streaming failed: {exc}") from exc


class GroqSTT(HttpClientMixin, STTProvider):
    """Hosted Speech-to-Text provider powered by Groq's Whisper API."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        language: str | None = None,
        timeout: float | None = None,
        base_url: str = "https://api.groq.com/openai/v1",
    ) -> None:
        self.api_key = api_key or settings.groq_api_key
        self.model = model or settings.groq_stt_model
        self.language = settings.groq_stt_language if language is None else language
        self.timeout = timeout or settings.provider_timeout_seconds
        self.base_url = base_url.rstrip("/")

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    async def transcribe(self, audio_data: bytes, sample_rate: int = 16000) -> str:
        if not audio_data:
            return ""
        if not self.is_configured:
            raise ProviderError("Groq API key is not configured")

        wav_bytes = pcm_to_wav(audio_data, sample_rate=sample_rate)
        url = f"{self.base_url}/audio/transcriptions"
        headers = {"Authorization": f"Bearer {self.api_key}"}
        files = {"file": ("audio.wav", wav_bytes, "audio/wav")}
        data: dict[str, str] = {
            "model": self.model,
            "response_format": "json",
            "temperature": "0.0",
        }
        if self.language and self.language.strip():
            data["language"] = self.language.strip()

        try:
            client = self._get_http_client()
            response = await client.post(url, headers=headers, files=files, data=data)
            if response.status_code == 429:
                raise ProviderError("Groq STT rate limit exceeded (429)")
            response.raise_for_status()
            res_json = response.json()
            return str(res_json.get("text", "")).strip()
        except httpx.TimeoutException as exc:
            raise ProviderError(f"Groq STT timed out after {self.timeout}s: {exc}") from exc
        except httpx.HTTPStatusError as exc:
            raise ProviderError(
                f"Groq STT HTTP error {exc.response.status_code}: {exc.response.text}"
            ) from exc
        except Exception as exc:
            if isinstance(exc, ProviderError):
                raise
            raise ProviderError(f"Groq STT failed: {exc}") from exc

