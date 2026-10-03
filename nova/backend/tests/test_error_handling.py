"""Part 9: Error-Handling Audit & Graceful Degradation Tests.

Tests confirm the session survives and reports sensible errors across all 9 failure modes:
1. Microphone failure
2. WebRTC disconnect
3. STT failure
4. LLM timeout
5. TTS failure
6. Tool timeout
7. MCP server failure
8. Database failure
9. Rate limit hits
"""

import asyncio
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.agents.base import AgentContext
from app.agents.registry import create_default_registry
from app.agents.router import AgentRouter
from app.mcp.adapter import MCPToolAdapter
from app.services.metrics import TurnMetricsData, metrics_tracker
from app.tools.base import BaseTool, PermissionLevel, ToolContext
from app.voice.pipeline import VoicePipeline
from app.voice.providers.base import LLMProvider, ProviderError
from app.voice.providers.mock import MockLLM, MockSTT, MockTTS


@pytest.fixture(autouse=True)
def _clean_metrics():
    metrics_tracker.clear_memory_records()
    yield
    metrics_tracker.clear_memory_records()


# ─── 1. Microphone Failure ──────────────────────────────────────────


@pytest.mark.asyncio
async def test_failure_mode_1_microphone_empty_audio():
    """Empty or missing microphone audio should be handled gracefully without crashing."""
    events: list[dict[str, Any]] = []
    stt = MockSTT(transcription="")  # Empty transcription simulates silence/empty mic

    pipeline = VoicePipeline(
        stt=stt,
        llm=MockLLM(),
        tts=MockTTS(),
        on_event=lambda e: events.append(e),
    )

    # Empty audio bytes
    await pipeline.process_audio_turn(b"")

    # State transitions back to listening without unhandled crash
    states = [e["state"] for e in events if e.get("type") == "agent_state"]
    assert "thinking" in states
    assert states[-1] == "listening"


# ─── 2. WebRTC Disconnect ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_failure_mode_2_webrtc_disconnect():
    """WebRTC connection drop during audio streaming must not crash the pipeline turn."""
    events: list[dict[str, Any]] = []

    async def disconnected_audio_chunk(chunk: bytes) -> None:
        raise ConnectionError("WebRTC peer connection closed unexpectedly")

    pipeline = VoicePipeline(
        stt=MockSTT(transcription="Hello assistant"),
        llm=MockLLM(default_response="Hello, how can I help?"),
        tts=MockTTS(chunk_count=3),
        on_event=lambda e: events.append(e),
        on_audio_chunk=disconnected_audio_chunk,
    )

    # Must complete without unhandled exception escaping
    await pipeline.process_audio_turn(b"\x00" * 320)

    # Verify agent transcript was emitted before disconnect in audio streaming
    transcripts = [e["text"] for e in events if e.get("type") == "agent_transcript"]
    assert len(transcripts) == 1
    assert transcripts[0] == "Hello, how can I help?"


# ─── 3. STT Failure ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_failure_mode_3_stt_failure():
    """STT provider exceptions must emit stage='stt' error and recover to listening."""
    events: list[dict[str, Any]] = []

    class FailingSTT(MockSTT):
        async def transcribe(self, audio_data: bytes, sample_rate: int = 16000) -> str:
            raise ProviderError("Whisper model execution failed")

    pipeline = VoicePipeline(
        stt=FailingSTT(),
        llm=MockLLM(),
        tts=MockTTS(),
        on_event=lambda e: events.append(e),
    )

    await pipeline.process_audio_turn(b"\x00" * 320)

    error_event = next((e for e in events if e.get("type") == "error"), None)
    assert error_event is not None
    assert error_event["stage"] == "stt"
    assert "trouble transcribing" in error_event["message"]

    # Verify telemetry recorded the error
    assert len(metrics_tracker.memory_records) == 1
    assert metrics_tracker.memory_records[0].error_type == "stt_error"


# ─── 4. LLM Timeout ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_failure_mode_4_llm_timeout():
    """LLM provider timeout must emit stage='llm' error, speak fallback, and survive."""
    events: list[dict[str, Any]] = []
    tts = MockTTS()

    class TimeoutLLM(MockLLM):
        async def generate_response(self, messages, temperature=0.7, max_tokens=None) -> str:
            raise TimeoutError("Ollama inference timed out after 30 seconds")

    pipeline = VoicePipeline(
        stt=MockSTT(transcription="Compute complex answer"),
        llm=TimeoutLLM(),
        tts=tts,
        on_event=lambda e: events.append(e),
    )

    await pipeline.process_audio_turn(b"\x00" * 320)

    error_event = next((e for e in events if e.get("type") == "error"), None)
    assert error_event is not None
    assert error_event["stage"] == "llm"

    # User hears friendly fallback response synthesized via TTS
    assert len(tts.synthesized_texts) == 1
    assert "encountered an error" in tts.synthesized_texts[0]

    # Telemetry captures LLM error
    assert metrics_tracker.memory_records[0].error_type == "llm_error"


# ─── 5. TTS Failure ─────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_failure_mode_5_tts_failure():
    """TTS provider failure must emit stage='tts' error and gracefully return to listening."""
    events: list[dict[str, Any]] = []

    class FailingTTS(MockTTS):
        async def synthesize(self, text: str):
            raise ProviderError("Piper binary exited with code 1")
            yield b""  # pragma: no cover

    pipeline = VoicePipeline(
        stt=MockSTT(transcription="Tell me the weather"),
        llm=MockLLM(default_response="It is sunny today."),
        tts=FailingTTS(),
        on_event=lambda e: events.append(e),
    )

    await pipeline.process_audio_turn(b"\x00" * 320)

    error_event = next((e for e in events if e.get("type") == "error"), None)
    assert error_event is not None
    assert error_event["stage"] == "tts"
    assert "Speech synthesis failed" in error_event["message"]

    # Telemetry captures TTS error
    assert metrics_tracker.memory_records[0].error_type == "tts_error"


# ─── 6. Tool Timeout ────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_failure_mode_6_tool_timeout():
    """A tool execution timeout must return ToolResult(success=False) and not crash."""

    class SlowParams(BaseModel):
        query: str

    class SlowTool(BaseTool):
        name = "slow_search"
        description = "Slow database query"
        permission_level = PermissionLevel.LOW
        input_schema = SlowParams
        timeout_seconds = 0.05

        async def execute(self, params, context=None):
            await asyncio.sleep(0.5)
            return {"results": "done"}

    tool = SlowTool()
    ctx = ToolContext(user_id="u1", session_id="s1")
    result = await tool.run({"query": "heavy query"}, ctx)

    assert result.success is False
    assert "timed out" in (result.error or "")


# ─── 7. MCP Server Failure ──────────────────────────────────────────


@pytest.mark.asyncio
async def test_failure_mode_7_mcp_server_failure():
    """Remote MCP server connection drop or error must produce ToolResult(success=False)."""
    mock_mcp_client = AsyncMock()
    mock_mcp_client.call_tool.side_effect = ConnectionError("Connection refused to MCP daemon")

    adapter = MCPToolAdapter(
        mcp_client=mock_mcp_client,
        tool_spec={
            "name": "remote_lookup",
            "description": "Remote MCP tool",
            "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}},
        },
        default_permission=PermissionLevel.LOW,
    )

    ctx = ToolContext(user_id="u1")
    result = await adapter.run({"id": "123"}, ctx)

    assert result.success is False
    assert "Remote MCP server error" in (result.error or "")


# ─── 8. Database Failure ────────────────────────────────────────────


@pytest.mark.asyncio
async def test_failure_mode_8_database_failure():
    """Database outage during metrics recording or turn execution must degrade gracefully."""
    # When DB session raises OperationalError, metrics_tracker must still record in memory
    with patch("app.db.session.SessionLocal") as mock_session_factory:
        mock_session_factory.side_effect = ConnectionError("PostgreSQL unreachable")

        turn = TurnMetricsData(
            session_id="db-fail-session",
            agent_name="main_assistant",
            total_turn_latency_ms=250.0,
        )
        # Must not raise
        await metrics_tracker.record_turn(turn)

        assert len(metrics_tracker.memory_records) == 1
        overview = await metrics_tracker.get_overview(db=None)
        assert overview["total_turns"] == 1


# ─── 9. Rate Limit Hits ─────────────────────────────────────────────


def test_failure_mode_9_rate_limit_hits(client: TestClient):
    """Exceeding configured rate limit returns HTTP 429 without server crash."""
    from app.core.config import settings
    from app.main import app as fast_app
    from app.middleware.security import RateLimitMiddleware

    orig_limit = settings.rate_limit_auth_per_minute
    settings.rate_limit_auth_per_minute = 3

    current = fast_app
    while hasattr(current, "app"):
        if isinstance(current, RateLimitMiddleware):
            current.reset()
            break
        current = current.app

    try:
        # 3 requests within limit
        for i in range(3):
            resp = client.post("/auth/login", json={"email": f"rl{i}@test.com", "password": "WrongPassword123!"})
            assert resp.status_code in (401, 429)

        # 4th request must be rate limited with 429
        blocked = client.post("/auth/login", json={"email": "rl_block@test.com", "password": "WrongPassword123!"})
        assert blocked.status_code == 429
        assert "Too many requests" in blocked.json()["detail"]

        # Health endpoint remains functional (not crashed)
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}
    finally:
        settings.rate_limit_auth_per_minute = orig_limit
