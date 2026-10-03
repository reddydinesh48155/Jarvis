"""Part 9: End-to-End Integration Tests exercising the complete pipeline.

Scenarios tested:
(a) Voice question -> STT -> Agent routing -> LLM -> TTS
(b) RAG-answerable question through full pipeline with citation
(c) HIGH-risk tool call through full pipeline including Part 8 HITL confirmation step
"""

import asyncio
from typing import Any
import pytest
from pydantic import BaseModel

from app.agents.base import AgentContext, AgentResponse, BaseAgent
from app.agents.registry import AgentRegistry
from app.agents.router import AgentRouter
from app.services.metrics import metrics_tracker
from app.tools.base import BaseTool, PermissionLevel, ToolContext, ToolResult
from app.tools.registry import ToolRegistry
from app.voice.pipeline import VoicePipeline
from app.voice.providers.base import ChatMessage, LLMProvider
from app.voice.providers.mock import MockLLM, MockSTT, MockTTS


@pytest.fixture(autouse=True)
def _clean_metrics():
    metrics_tracker.clear_memory_records()
    yield
    metrics_tracker.clear_memory_records()


# ─── (a) Voice Question -> STT -> Agent Routing -> LLM -> TTS ───────


@pytest.mark.asyncio
async def test_e2e_voice_routing_llm_tts():
    """Scenario (a): Voice question -> STT -> Agent routing -> LLM -> TTS audio output."""
    events: list[dict[str, Any]] = []
    audio_chunks: list[bytes] = []

    stt = MockSTT(transcription="Write a quick Python bubble sort function")
    router_llm = MockLLM(default_response="coding")
    agent_llm = MockLLM(
        default_response="Here is a bubble sort implementation in Python:\n```python\ndef bubble_sort(arr):\n    ...\n```"
    )
    tts = MockTTS(chunk_count=3, chunk_size=128)

    class GeneralAgent(BaseAgent):
        name = "main_assistant"
        display_name = "General Assistant"
        description = "Handles everyday questions"
        system_prompt = "You are a helpful assistant."

        async def handle(self, user_input: str, context: AgentContext, llm: LLMProvider, tools=None):
            return AgentResponse(content="I can help with that.", agent_name=self.name, agent_display_name=self.display_name)

    class CodingAgent(BaseAgent):
        name = "coding"
        display_name = "Code Specialist"
        description = "Expert in writing code, debugging, and software architecture"
        system_prompt = "You write clean, tested code."

        async def handle(self, user_input: str, context: AgentContext, llm: LLMProvider, tools=None):
            resp = await llm.generate_response([ChatMessage(role="user", content=user_input)])
            return AgentResponse(content=resp, agent_name=self.name, agent_display_name=self.display_name)

    general_agent = GeneralAgent()
    registry = AgentRegistry(default_agent=general_agent)
    registry.register(CodingAgent())
    router = AgentRouter(registry=registry, llm=router_llm)

    pipeline = VoicePipeline(
        stt=stt,
        llm=agent_llm,
        tts=tts,
        router=router,
        session_id="e2e-session-a",
        on_event=lambda e: events.append(e),
        on_audio_chunk=lambda c: audio_chunks.append(c),
    )

    fake_pcm = b"\x00\x01" * 1600
    await pipeline.process_audio_turn(fake_pcm, sample_rate=16000)

    # 1. Verify STT transcript event
    user_tx = next(e for e in events if e.get("type") == "user_transcript")
    assert user_tx["text"] == "Write a quick Python bubble sort function"

    # 2. Verify Agent Router selected coding agent
    active_ag = next(e for e in events if e.get("type") == "active_agent")
    assert active_ag["name"] == "coding"

    # 3. Verify Agent response text emitted
    agent_tx = next(e for e in events if e.get("type") == "agent_transcript")
    assert "bubble_sort" in agent_tx["text"]

    # 4. Verify TTS audio playback chunks received
    assert len(audio_chunks) == 3

    # 5. Verify Turn Metrics telemetry was recorded
    records = metrics_tracker.memory_records
    assert len(records) == 1
    rec = records[0]
    assert rec.session_id == "e2e-session-a"
    assert rec.agent_name == "coding"
    assert rec.stt_latency_ms is not None
    assert rec.llm_latency_ms is not None
    assert rec.tts_latency_ms is not None
    assert rec.total_turn_latency_ms > 0


# ─── (b) RAG Question Through Full Pipeline With Citation ────────────


@pytest.mark.asyncio
async def test_e2e_rag_question_with_citation():
    """Scenario (b): RAG question -> STT -> Research agent -> Knowledge tool -> Synthesized answer with citation -> TTS."""
    events: list[dict[str, Any]] = []
    audio_chunks: list[bytes] = []

    stt = MockSTT(transcription="What is our company's refund policy?")
    router_llm = MockLLM(default_response="research")
    agent_llm = MockLLM(
        default_response="Based on the company guidelines, customers can request a full refund within 30 days of purchase. [source: refund_policy.pdf, page 2]"
    )
    tts = MockTTS(chunk_count=2, chunk_size=256)

    class KnowledgeQueryParams(BaseModel):
        query: str

    class KnowledgeSearchTool(BaseTool):
        name = "knowledge_search"
        description = "Search indexed documents for verified factual answers"
        permission_level = PermissionLevel.LOW
        input_schema = KnowledgeQueryParams

        async def execute(self, params: KnowledgeQueryParams, context=None):
            return {
                "results": [
                    {
                        "document": "refund_policy.pdf",
                        "page": 2,
                        "text": "Full refunds are granted within 30 days of initial product delivery.",
                    }
                ]
            }

    tool_registry = ToolRegistry()
    search_tool = KnowledgeSearchTool()
    tool_registry.register(search_tool)

    class ResearchAgent(BaseAgent):
        name = "research"
        display_name = "Research Specialist"
        description = "Answers factual questions using indexed documents"
        system_prompt = "You cite sources."
        tools = [search_tool]

        async def handle(self, user_input: str, context: AgentContext, llm: LLMProvider, tools=None):
            # Agent calls knowledge tool
            t_res = await search_tool.run({"query": user_input}, ToolContext(user_id=context.user_id))
            # Synthesize answer with citation
            answer = await llm.generate_response([ChatMessage(role="user", content=user_input)])
            return AgentResponse(
                content=answer,
                agent_name=self.name,
                agent_display_name=self.display_name,
                metadata={"tool_called": search_tool.name, "tool_result": t_res.to_dict()},
            )

    research_agent = ResearchAgent()
    registry = AgentRegistry(default_agent=research_agent)
    router = AgentRouter(registry=registry, llm=router_llm)

    pipeline = VoicePipeline(
        stt=stt,
        llm=agent_llm,
        tts=tts,
        router=router,
        tool_registry=tool_registry,
        session_id="e2e-session-rag",
        on_event=lambda e: events.append(e),
        on_audio_chunk=lambda c: audio_chunks.append(c),
    )

    fake_pcm = b"\x00\x02" * 1600
    await pipeline.process_audio_turn(fake_pcm, sample_rate=16000)

    # Verify agent transcript has citation
    agent_tx = next(e for e in events if e.get("type") == "agent_transcript")
    assert "[source: refund_policy.pdf, page 2]" in agent_tx["text"]
    assert "30 days" in agent_tx["text"]

    # Verify audio chunks were synthesized
    assert len(audio_chunks) == 2

    # Verify telemetry tracked the tool execution and duration
    records = metrics_tracker.memory_records
    assert len(records) == 1
    rec = records[0]
    assert rec.agent_name == "research"
    assert rec.tool_name == "knowledge_search"
    assert rec.tool_success is True


# ─── (c) HIGH-Risk Tool Call With Part 8 HITL Confirmation ───────────


@pytest.mark.asyncio
async def test_e2e_high_risk_tool_with_hitl_confirmation():
    """Scenario (c): High-risk tool call -> confirmation requested -> user speaks 'yes' -> executes."""
    events: list[dict[str, Any]] = []
    audio_chunks: list[bytes] = []

    class DeleteParams(BaseModel):
        target: str

    executed_actions: list[str] = []

    class DeleteFilesTool(BaseTool):
        name = "delete_test_files"
        description = "Permanently deletes test files"
        permission_level = PermissionLevel.HIGH
        input_schema = DeleteParams

        async def execute(self, params: DeleteParams, context=None):
            executed_actions.append(params.target)
            return {"deleted_target": params.target, "count": 10}

    delete_tool = DeleteFilesTool()
    tool_registry = ToolRegistry()
    tool_registry.register(delete_tool)

    class SystemAgent(BaseAgent):
        name = "system_agent"
        display_name = "System Ops Specialist"
        description = "Handles system maintenance operations"
        system_prompt = "You manage maintenance."
        tools = [delete_tool]

        async def handle(self, user_input: str, context: AgentContext, llm: LLMProvider, tools=None):
            # Attempt to execute tool with current context.confirmed flag
            ctx = ToolContext(user_id=context.user_id, confirmed=context.confirmed)
            t_res = await delete_tool.run({"target": "/tmp/test_dir"}, ctx)

            if t_res.requires_confirmation:
                prompt_msg = "The action 'delete_test_files' is HIGH-risk. Do you confirm you want to proceed?"
                return AgentResponse(
                    content=prompt_msg,
                    agent_name=self.name,
                    agent_display_name=self.display_name,
                    metadata={
                        "requires_confirmation": True,
                        "tool_name": delete_tool.name,
                        "arguments": {"target": "/tmp/test_dir"},
                    },
                )

            # Executed successfully when confirmed
            return AgentResponse(
                content="Files have been permanently deleted.",
                agent_name=self.name,
                agent_display_name=self.display_name,
                metadata={"tool_called": delete_tool.name, "tool_result": t_res.to_dict()},
            )

    sys_agent = SystemAgent()
    registry = AgentRegistry(default_agent=sys_agent)
    router = AgentRouter(registry=registry, llm=MockLLM())

    tts = MockTTS(chunk_count=1)

    # Pipeline Turn 1: User says "Delete all test files"
    pipeline = VoicePipeline(
        stt=MockSTT(transcription="Delete all test files"),
        llm=MockLLM(),
        tts=tts,
        router=router,
        tool_registry=tool_registry,
        session_id="e2e-session-hitl",
        on_event=lambda e: events.append(e),
        on_audio_chunk=lambda c: audio_chunks.append(c),
    )

    await pipeline.process_audio_turn(b"\x00" * 320)

    # Verify confirmation was requested and NOT executed yet
    assert len(executed_actions) == 0
    confirm_req = next((e for e in events if e.get("type") == "tool_confirmation_request"), None)
    assert confirm_req is not None
    assert confirm_req["tool_name"] == "delete_test_files"
    assert pipeline._pending_tool_confirmation is not None

    # Pipeline Turn 2: User says "Yes, do it"
    pipeline.stt = MockSTT(transcription="Yes, do it")
    await pipeline.process_audio_turn(b"\x00" * 320)

    # Verify confirmation was accepted and tool was executed
    confirm_result = next((e for e in events if e.get("type") == "tool_confirmation_result"), None)
    assert confirm_result is not None
    assert confirm_result["outcome"] == "confirmed"

    # Execution happened exactly once
    assert len(executed_actions) == 1
    assert executed_actions[0] == "/tmp/test_dir"

    # Final agent transcript confirms execution
    final_txs = [e["text"] for e in events if e.get("type") == "agent_transcript"]
    assert "permanently deleted" in final_txs[-1]
