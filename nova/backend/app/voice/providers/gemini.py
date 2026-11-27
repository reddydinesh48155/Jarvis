"""Gemini hosted LLM provider implementation using HTTPX."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.core.config import settings
from app.voice.providers.base import ChatMessage, LLMProvider, ProviderError

logger = logging.getLogger("nova.voice.providers.gemini")


class GeminiLLM(LLMProvider):
    """Hosted LLM provider via Google Gemini API."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
    ) -> None:
        self.api_key = api_key or settings.gemini_api_key
        self.model = model or settings.gemini_llm_model
        self.timeout = timeout or settings.provider_timeout_seconds
        self.base_url = base_url.rstrip("/")

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    def _format_payload(
        self,
        messages: list[ChatMessage],
        temperature: float = 0.7,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        system_texts: list[str] = []
        contents: list[dict[str, Any]] = []

        for msg in messages:
            if msg.role == "system":
                system_texts.append(msg.content)
            elif msg.role == "assistant":
                contents.append({"role": "model", "parts": [{"text": msg.content}]})
            else:
                contents.append({"role": "user", "parts": [{"text": msg.content}]})

        # Gemini requires at least one content part
        if not contents:
            contents.append({"role": "user", "parts": [{"text": "Hello"}]})

        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
            },
        }
        if system_texts:
            payload["system_instruction"] = {
                "parts": [{"text": "\n\n".join(system_texts)}]
            }
        if max_tokens is not None:
            payload["generationConfig"]["maxOutputTokens"] = max_tokens

        return payload

    async def generate_response(
        self,
        messages: list[ChatMessage],
        temperature: float = 0.7,
        max_tokens: int | None = None,
    ) -> str:
        if not self.is_configured:
            raise ProviderError("Gemini API key is not configured")

        url = f"{self.base_url}/models/{self.model}:generateContent?key={self.api_key}"
        payload = self._format_payload(messages, temperature=temperature, max_tokens=max_tokens)

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.post(url, json=payload)
                if response.status_code == 429:
                    raise ProviderError("Gemini rate limit exceeded (429)")
                response.raise_for_status()
                data = response.json()
                candidates = data.get("candidates", [])
                if not candidates:
                    raise ProviderError("Gemini response contained no candidates")
                parts = candidates[0].get("content", {}).get("parts", [])
                if not parts:
                    return ""
                return "".join(p.get("text", "") for p in parts).strip()
        except httpx.TimeoutException as exc:
            raise ProviderError(f"Gemini LLM timed out after {self.timeout}s: {exc}") from exc
        except httpx.HTTPStatusError as exc:
            raise ProviderError(
                f"Gemini LLM HTTP error {exc.response.status_code}: {exc.response.text}"
            ) from exc
        except Exception as exc:
            if isinstance(exc, ProviderError):
                raise
            raise ProviderError(f"Gemini LLM call failed: {exc}") from exc

    async def stream_response(
        self,
        messages: list[ChatMessage],
        temperature: float = 0.7,
        max_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        if not self.is_configured:
            raise ProviderError("Gemini API key is not configured")

        url = f"{self.base_url}/models/{self.model}:streamGenerateContent?alt=sse&key={self.api_key}"
        payload = self._format_payload(messages, temperature=temperature, max_tokens=max_tokens)

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream("POST", url, json=payload) as response:
                    if response.status_code == 429:
                        raise ProviderError("Gemini rate limit exceeded (429)")
                    if response.status_code >= 400:
                        body = await response.aread()
                        raise ProviderError(f"Gemini HTTP error {response.status_code}: {body.decode(errors='ignore')}")

                    async for line in response.aiter_lines():
                        line = line.strip()
                        if not line or line.startswith(":"):
                            continue
                        if line.startswith("data: "):
                            data_str = line[6:].strip()
                            try:
                                chunk = json.loads(data_str)
                                candidates = chunk.get("candidates", [])
                                if candidates:
                                    parts = candidates[0].get("content", {}).get("parts", [])
                                    for part in parts:
                                        text = part.get("text")
                                        if text:
                                            yield text
                            except json.JSONDecodeError:
                                continue
        except httpx.TimeoutException as exc:
            raise ProviderError(f"Gemini streaming timed out after {self.timeout}s: {exc}") from exc
        except Exception as exc:
            if isinstance(exc, ProviderError):
                raise
            raise ProviderError(f"Gemini streaming failed: {exc}") from exc

