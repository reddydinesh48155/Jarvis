"""Resilient ProviderChain with Circuit Breaker, Exponential Backoff, and Failover."""

from __future__ import annotations

import asyncio
import enum
import logging
import random
import time
from collections.abc import AsyncIterator
from typing import Any, Callable, TypeVar

from app.core.config import settings
from app.rag.embeddings import EmbeddingProvider, HashEmbeddingProvider
from app.voice.providers.base import (
    ChatMessage,
    LLMProvider,
    ProviderError,
    STTProvider,
    TTSProvider,
)

logger = logging.getLogger("nova.voice.providers.chain")

T = TypeVar("T")


class CircuitBreakerState(str, enum.Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """In-memory Circuit Breaker with closed, open, and half-open states."""

    def __init__(
        self,
        name: str,
        failure_threshold: int | None = None,
        recovery_seconds: float | None = None,
    ) -> None:
        self.name = name
        self.failure_threshold = failure_threshold or settings.circuit_breaker_failure_threshold
        self.recovery_seconds = recovery_seconds or settings.circuit_breaker_recovery_seconds
        self.state: CircuitBreakerState = CircuitBreakerState.CLOSED
        self.consecutive_failures: int = 0
        self.last_failure_time: float | None = None
        self._lock = asyncio.Lock()

    def can_execute(self) -> bool:
        """Check if execution is permitted under circuit breaker rules."""
        if self.state == CircuitBreakerState.CLOSED:
            return True
        now = time.monotonic()
        if self.state == CircuitBreakerState.OPEN:
            if self.last_failure_time is not None and (now - self.last_failure_time) >= self.recovery_seconds:
                self.state = CircuitBreakerState.HALF_OPEN
                logger.info("circuit breaker '%s' transition: OPEN -> HALF_OPEN", self.name)
                return True
            return False
        # HALF_OPEN: allow trial call
        return True

    def record_success(self) -> None:
        """Record successful execution, resetting circuit breaker to CLOSED."""
        if self.state != CircuitBreakerState.CLOSED:
            logger.info("circuit breaker '%s' transition: %s -> CLOSED", self.name, self.state.value)
        self.state = CircuitBreakerState.CLOSED
        self.consecutive_failures = 0

    def record_failure(self) -> None:
        """Record a failure, tripping breaker to OPEN if threshold reached."""
        self.consecutive_failures += 1
        self.last_failure_time = time.monotonic()
        if self.consecutive_failures >= self.failure_threshold:
            if self.state != CircuitBreakerState.OPEN:
                logger.warning(
                    "circuit breaker '%s' tripped OPEN (%d consecutive failures, threshold %d)",
                    self.name,
                    self.consecutive_failures,
                    self.failure_threshold,
                )
            self.state = CircuitBreakerState.OPEN

    def get_status(self) -> dict[str, Any]:
        """Return serializable circuit breaker diagnostics."""
        return {
            "name": self.name,
            "state": self.state.value,
            "consecutive_failures": self.consecutive_failures,
            "failure_threshold": self.failure_threshold,
            "recovery_seconds": self.recovery_seconds,
            "last_failure_time": self.last_failure_time,
        }


# Global registry of all circuit breakers for health check inspection
BREAKER_REGISTRY: dict[str, CircuitBreaker] = {}


def get_circuit_breaker(name: str) -> CircuitBreaker:
    """Retrieve or create a registered circuit breaker."""
    if name not in BREAKER_REGISTRY:
        BREAKER_REGISTRY[name] = CircuitBreaker(name=name)
    return BREAKER_REGISTRY[name]


def get_all_breaker_states() -> dict[str, dict[str, Any]]:
    """Return status dictionary of all registered circuit breakers."""
    return {name: breaker.get_status() for name, breaker in BREAKER_REGISTRY.items()}


async def execute_with_backoff(
    name: str,
    func: Callable[[], Any],
    max_retries: int = 1,
    base_delay: float = 0.2,
    jitter: float = 0.05,
) -> Any:
    """Execute async operation with exponential backoff and jitter."""
    breaker = get_circuit_breaker(name)
    if not breaker.can_execute():
        raise ProviderError(f"Circuit breaker for provider '{name}' is OPEN")

    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            result = await func()
            breaker.record_success()
            return result
        except Exception as exc:
            last_exc = exc
            if attempt < max_retries:
                delay = (base_delay * (2**attempt)) + random.uniform(-jitter, jitter)
                delay = max(0.01, delay)
                logger.debug(
                    "provider '%s' error: %s (retrying in %.2fs, attempt %d/%d)",
                    name,
                    exc,
                    delay,
                    attempt + 1,
                    max_retries,
                )
                await asyncio.sleep(delay)
            else:
                breaker.record_failure()

    raise ProviderError(f"Provider '{name}' failed after {max_retries + 1} attempts: {last_exc}") from last_exc


class _ProviderChainMixin:
    """Shared lifecycle helpers (warm-up and cleanup) for provider chains."""

    providers: list[tuple[str, Any]]

    async def warm_up(self) -> None:
        for _, provider in self.providers:
            warm = getattr(provider, "warm_up", None)
            if callable(warm):
                await warm()

    async def aclose(self) -> None:
        for name, provider in self.providers:
            close = getattr(provider, "aclose", None)
            if callable(close):
                try:
                    await close()
                except Exception:
                    logger.warning("failed to close provider '%s'", name, exc_info=True)


class LLMChain(_ProviderChainMixin, LLMProvider):
    """Resilient LLM chain with per-provider circuit breaker and failover."""

    def __init__(self, providers: list[tuple[str, LLMProvider]]) -> None:
        self.providers = providers
        self.last_provider: str | None = None
        self.last_ttft_ms: float | None = None

    async def generate_response(
        self,
        messages: list[ChatMessage],
        temperature: float = 0.7,
        max_tokens: int | None = None,
    ) -> str:
        self.last_provider = None
        self.last_ttft_ms = None
        last_error: Exception | None = None
        for name, provider in self.providers:
            breaker = get_circuit_breaker(f"llm_{name}")
            if not breaker.can_execute():
                logger.info("skipping LLM provider '%s' (circuit breaker OPEN)", name)
                continue

            async def _call() -> str:
                return await provider.generate_response(
                    messages=messages, temperature=temperature, max_tokens=max_tokens
                )

            try:
                start = time.perf_counter()
                res = await execute_with_backoff(f"llm_{name}", _call)
                duration_ms = (time.perf_counter() - start) * 1000.0
                self.last_provider = name
                logger.info("LLM provider '%s' succeeded in %.1fms", name, duration_ms)
                return res
            except Exception as exc:
                last_error = exc
                logger.warning("LLM provider '%s' failed: %s; falling back to next provider", name, exc)

        raise ProviderError(f"All LLM providers in chain failed: {last_error}")

    async def stream_response(
        self,
        messages: list[ChatMessage],
        temperature: float = 0.7,
        max_tokens: int | None = None,
    ) -> AsyncIterator[str]:
        """Stream response with strict failover rule: fail over ONLY before the first token."""
        self.last_provider = None
        self.last_ttft_ms = None
        last_error: Exception | None = None
        for name, provider in self.providers:
            breaker = get_circuit_breaker(f"llm_{name}")
            if not breaker.can_execute():
                logger.info("skipping LLM stream provider '%s' (circuit breaker OPEN)", name)
                continue

            token_yielded = False
            start = time.perf_counter()
            ttft_ms: float | None = None
            try:
                async for token in provider.stream_response(
                    messages=messages, temperature=temperature, max_tokens=max_tokens
                ):
                    if not token_yielded:
                        ttft_ms = (time.perf_counter() - start) * 1000.0
                        self.last_provider = name
                        self.last_ttft_ms = ttft_ms
                    token_yielded = True
                    yield token
                total_ms = (time.perf_counter() - start) * 1000.0
                self.last_provider = name
                if ttft_ms is None:
                    ttft_ms = total_ms
                    self.last_ttft_ms = ttft_ms
                logger.info(
                    "LLM provider '%s' streamed response (ttft=%.1fms total=%.1fms)",
                    name,
                    ttft_ms,
                    total_ms,
                )
                breaker.record_success()
                return
            except Exception as exc:
                breaker.record_failure()
                last_error = exc
                if token_yielded:
                    # RULE: Fail over only before the first token is emitted.
                    logger.error(
                        "LLM provider '%s' stream failed after first token was yielded: %s. Raising without failover.",
                        name,
                        exc,
                    )
                    raise ProviderError(
                        f"LLM stream from '{name}' interrupted mid-response: {exc}"
                    ) from exc

                logger.warning(
                    "LLM provider '%s' stream failed before first token: %s; falling back to next provider",
                    name,
                    exc,
                )

        raise ProviderError(f"All LLM providers in chain failed before emitting tokens: {last_error}")


class STTChain(_ProviderChainMixin, STTProvider):
    """Resilient Speech-to-Text chain with circuit breaker and failover."""

    def __init__(self, providers: list[tuple[str, STTProvider]]) -> None:
        self.providers = providers
        self.last_provider: str | None = None

    async def transcribe(self, audio_data: bytes, sample_rate: int = 16000) -> str:
        self.last_provider = None
        last_error: Exception | None = None
        for name, provider in self.providers:
            breaker = get_circuit_breaker(f"stt_{name}")
            if not breaker.can_execute():
                logger.info("skipping STT provider '%s' (circuit breaker OPEN)", name)
                continue

            async def _call() -> str:
                return await provider.transcribe(audio_data, sample_rate=sample_rate)

            try:
                start = time.perf_counter()
                res = await execute_with_backoff(f"stt_{name}", _call)
                duration_ms = (time.perf_counter() - start) * 1000.0
                self.last_provider = name
                logger.info("STT provider '%s' transcribed audio in %.1fms", name, duration_ms)
                return res
            except Exception as exc:
                last_error = exc
                logger.warning("STT provider '%s' failed: %s; falling back", name, exc)

        raise ProviderError(f"All STT providers in chain failed: {last_error}")


class TTSChain(_ProviderChainMixin, TTSProvider):
    """Resilient Text-to-Speech chain with circuit breaker and failover."""

    def __init__(self, providers: list[tuple[str, TTSProvider]]) -> None:
        self.providers = providers
        self.last_provider: str | None = None

    async def synthesize(self, text: str) -> AsyncIterator[bytes]:
        self.last_provider = None
        last_error: Exception | None = None
        for name, provider in self.providers:
            breaker = get_circuit_breaker(f"tts_{name}")
            if not breaker.can_execute():
                logger.info("skipping TTS provider '%s' (circuit breaker OPEN)", name)
                continue

            chunk_yielded = False
            start = time.perf_counter()
            first_chunk_ms: float | None = None
            try:
                async for chunk in provider.synthesize(text):
                    if not chunk_yielded:
                        first_chunk_ms = (time.perf_counter() - start) * 1000.0
                        self.last_provider = name
                    chunk_yielded = True
                    yield chunk
                total_ms = (time.perf_counter() - start) * 1000.0
                self.last_provider = name
                logger.info(
                    "TTS provider '%s' synthesized audio (first_chunk=%.1fms total=%.1fms)",
                    name,
                    first_chunk_ms if first_chunk_ms is not None else total_ms,
                    total_ms,
                )
                breaker.record_success()
                return
            except Exception as exc:
                breaker.record_failure()
                last_error = exc
                if chunk_yielded:
                    logger.error("TTS provider '%s' failed mid-audio: %s. Raising without failover.", name, exc)
                    raise ProviderError(f"TTS stream from '{name}' interrupted mid-audio: {exc}") from exc
                logger.warning("TTS provider '%s' failed before emitting audio: %s; falling back", name, exc)

        raise ProviderError(f"All TTS providers in chain failed: {last_error}")


class EmbeddingChain(_ProviderChainMixin, EmbeddingProvider):
    """Resilient Embedding chain with circuit breaker and failover."""

    def __init__(self, providers: list[tuple[str, EmbeddingProvider]], dimension: int = 768) -> None:
        self.providers = providers
        self.dimension = dimension
        for name, provider in self.providers:
            if provider.dimension != self.dimension:
                raise ValueError(
                    f"Embedding provider '{name}' dimension ({provider.dimension}) does not match expected ({self.dimension})"
                )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        last_error: Exception | None = None
        for name, provider in self.providers:
            breaker = get_circuit_breaker(f"embedding_{name}")
            if not breaker.can_execute():
                logger.info("skipping embedding provider '%s' (circuit breaker OPEN)", name)
                continue

            async def _call() -> list[list[float]]:
                return await provider.embed(texts)

            try:
                return await execute_with_backoff(f"embedding_{name}", _call)
            except Exception as exc:
                last_error = exc
                logger.warning("embedding provider '%s' failed: %s; falling back", name, exc)

        raise RuntimeError(f"All embedding providers in chain failed: {last_error}")


def build_llm_chain() -> LLMChain:
    """Build configured LLMProvider chain from environment settings."""
    from app.voice.providers.gemini import GeminiLLM
    from app.voice.providers.groq import GroqLLM
    from app.voice.providers.mock import MockLLM
    from app.voice.providers.ollama import OllamaLLM

    providers: list[tuple[str, LLMProvider]] = []
    for provider_name in settings.parsed_llm_providers:
        if provider_name == "groq" and settings.groq_api_key:
            providers.append(("groq", GroqLLM()))
        elif provider_name == "gemini" and settings.gemini_api_key:
            providers.append(("gemini", GeminiLLM()))
        elif provider_name == "ollama":
            providers.append(("ollama", OllamaLLM()))

    if not providers:
        providers.append(("mock", MockLLM()))

    return LLMChain(providers)


def build_stt_chain() -> STTChain:
    """Build configured STTProvider chain from environment settings."""
    from app.voice.providers.deepgram import DeepgramSTT
    from app.voice.providers.groq import GroqSTT
    from app.voice.providers.mock import MockSTT

    providers: list[tuple[str, STTProvider]] = []
    for provider_name in settings.parsed_stt_providers:
        if provider_name == "groq" and settings.groq_api_key:
            providers.append(("groq", GroqSTT()))
        elif provider_name == "deepgram" and settings.deepgram_api_key:
            providers.append(("deepgram", DeepgramSTT()))
        elif provider_name == "whisper":
            try:
                import faster_whisper  # noqa: F401
                from app.voice.providers.whisper import FasterWhisperSTT

                providers.append(("whisper", FasterWhisperSTT()))
            except Exception:
                logger.debug("faster-whisper not available; skipping whisper in STT chain")

    if not providers:
        providers.append(("mock", MockSTT(transcription="Hello, how can I assist you?")))

    return STTChain(providers)


def build_tts_chain() -> TTSChain:
    """Build configured TTSProvider chain from environment settings."""
    import shutil
    from app.voice.providers.deepgram import DeepgramTTS
    from app.voice.providers.mock import MockTTS
    from app.voice.providers.piper import PiperTTS

    providers: list[tuple[str, TTSProvider]] = []
    for provider_name in settings.parsed_tts_providers:
        if provider_name == "piper" and shutil.which(settings.piper_binary_path):
            providers.append(("piper", PiperTTS()))
        elif provider_name == "deepgram" and settings.deepgram_api_key:
            providers.append(("deepgram", DeepgramTTS()))

    if not providers:
        providers.append(("mock", MockTTS()))

    return TTSChain(providers)


def build_embedding_chain(dimension: int = 768) -> EmbeddingChain:
    """Build configured EmbeddingProvider chain from environment settings."""
    from app.rag.embeddings import GeminiEmbeddingProvider, HashEmbeddingProvider, OllamaEmbeddingProvider

    providers: list[tuple[str, EmbeddingProvider]] = []
    for provider_name in settings.parsed_embedding_providers:
        if provider_name == "gemini" and settings.gemini_api_key:
            providers.append(("gemini", GeminiEmbeddingProvider(dimension=dimension)))
        elif provider_name == "ollama":
            providers.append(("ollama", OllamaEmbeddingProvider(dimension=dimension)))
        elif provider_name == "hash":
            providers.append(("hash", HashEmbeddingProvider(dimension=dimension)))

    if not providers:
        providers.append(("hash", HashEmbeddingProvider(dimension=dimension)))

    return EmbeddingChain(providers, dimension=dimension)
