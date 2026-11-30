"""Tests for ProviderChain, Circuit Breaker, failover, and the LLM streaming failover rule."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest

from app.voice.providers.base import ChatMessage, LLMProvider, ProviderError, STTProvider, TTSProvider
from app.voice.providers.chain import (
    CircuitBreaker,
    CircuitBreakerState,
    EmbeddingChain,
    LLMChain,
    STTChain,
    TTSChain,
    get_all_breaker_states,
    get_circuit_breaker,
)
from app.rag.embeddings import HashEmbeddingProvider


class MockFailingLLM(LLMProvider):
    def __init__(self, fail_after_tokens: int = 0) -> None:
        self.fail_after_tokens = fail_after_tokens

    async def generate_response(self, messages: list[ChatMessage], **kwargs) -> str:
        raise ProviderError("Primary provider connection failure (500)")

    async def stream_response(self, messages: list[ChatMessage], **kwargs) -> AsyncIterator[str]:
        if self.fail_after_tokens == 0:
            raise ProviderError("Immediate streaming connection failure")
        for i in range(self.fail_after_tokens):
            yield f"token_{i} "
        raise ProviderError("Mid-stream network interruption")


class MockWorkingLLM(LLMProvider):
    async def generate_response(self, messages: list[ChatMessage], **kwargs) -> str:
        return "Response from working fallback LLM"

    async def stream_response(self, messages: list[ChatMessage], **kwargs) -> AsyncIterator[str]:
        yield "Fallback "
        yield "working "
        yield "stream"


def test_circuit_breaker_transitions():
    cb = CircuitBreaker(name="test_breaker", failure_threshold=2, recovery_seconds=0.1)
    assert cb.state == CircuitBreakerState.CLOSED
    assert cb.can_execute() is True

    # 1st failure
    cb.record_failure()
    assert cb.consecutive_failures == 1
    assert cb.state == CircuitBreakerState.CLOSED

    # 2nd failure -> trips OPEN
    cb.record_failure()
    assert cb.consecutive_failures == 2
    assert cb.state == CircuitBreakerState.OPEN
    assert cb.can_execute() is False

    # Wait for recovery window to expire
    time.sleep(0.12)
    assert cb.can_execute() is True
    assert cb.state == CircuitBreakerState.HALF_OPEN

    # Success in half-open resets to CLOSED
    cb.record_success()
    assert cb.state == CircuitBreakerState.CLOSED
    assert cb.consecutive_failures == 0


@pytest.mark.asyncio
async def test_llm_chain_failover_generate():
    chain = LLMChain([
        ("failing", MockFailingLLM()),
        ("working", MockWorkingLLM()),
    ])
    result = await chain.generate_response([ChatMessage(role="user", content="Hi")])
    assert result == "Response from working fallback LLM"


@pytest.mark.asyncio
async def test_streaming_failover_rule_before_first_token():
    """Rule: LLM streaming fails over if error occurs BEFORE the first token is emitted."""
    chain = LLMChain([
        ("failing_early", MockFailingLLM(fail_after_tokens=0)),
        ("working_fallback", MockWorkingLLM()),
    ])
    tokens = []
    async for token in chain.stream_response([ChatMessage(role="user", content="Hi")]):
        tokens.append(token)

    assert "".join(tokens) == "Fallback working stream"


@pytest.mark.asyncio
async def test_streaming_failover_rule_after_first_token():
    """Rule: LLM streaming does NOT fail over once a token has yielded; raises ProviderError immediately."""
    chain = LLMChain([
        ("failing_midstream", MockFailingLLM(fail_after_tokens=2)),
        ("working_fallback", MockWorkingLLM()),
    ])
    tokens = []
    with pytest.raises(ProviderError, match="interrupted mid-response"):
        async for token in chain.stream_response([ChatMessage(role="user", content="Hi")]):
            tokens.append(token)

    # Only received tokens from the first provider; never switched to fallback mid-stream
    assert "".join(tokens) == "token_0 token_1 "


@pytest.mark.asyncio
async def test_embedding_chain_dimension_check():
    p1 = HashEmbeddingProvider(dimension=768)
    p2 = HashEmbeddingProvider(dimension=512)

    with pytest.raises(ValueError, match="dimension .* does not match"):
        EmbeddingChain([("p1", p1), ("p2", p2)], dimension=768)


def test_health_providers_registry():
    breaker = get_circuit_breaker("diag_test")
    breaker.record_failure()
    states = get_all_breaker_states()
    assert "diag_test" in states
    assert states["diag_test"]["consecutive_failures"] >= 1


@pytest.mark.asyncio
async def test_provider_chains_aclose_inner_providers():
    closed: list[str] = []

    class _ClosableLLM(MockWorkingLLM):
        async def aclose(self) -> None:
            closed.append("llm")

    class _ClosableSTT(STTProvider):
        async def transcribe(self, audio_data: bytes, sample_rate: int = 16000) -> str:
            return "ok"

        async def aclose(self) -> None:
            closed.append("stt")

    class _ClosableTTS(TTSProvider):
        def __init__(self) -> None:
            self.warmed = False

        async def warm_up(self) -> None:
            self.warmed = True

        async def synthesize(self, text: str) -> AsyncIterator[bytes]:
            yield b""

        async def aclose(self) -> None:
            closed.append("tts")

    llm_chain = LLMChain([("closable", _ClosableLLM()), ("plain", MockWorkingLLM())])
    stt_chain = STTChain([("closable", _ClosableSTT())])
    tts_provider = _ClosableTTS()
    tts_chain = TTSChain([("closable", tts_provider)])

    await tts_chain.warm_up()
    assert tts_provider.warmed is True

    await llm_chain.aclose()
    await stt_chain.aclose()
    await tts_chain.aclose()

    assert closed == ["llm", "stt", "tts"]

