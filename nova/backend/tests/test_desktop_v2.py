"""Unit and integration tests for JARVIS Mode 2/2: UI, settings, presence, wake-word, and analytics."""

import json
from uuid import uuid4
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.desktop.service import get_user_desktop_settings, process_wake_word
from app.main import app
from app.services.metrics import MetricsTracker, TurnMetricsData
from app.tools.audit import audit_logger


@pytest.fixture
def client():
    return TestClient(app)


# ── 1. Wake-word logic ────────────────────────────────────────────────

class TestWakeWordLogic:
    def test_wake_word_detection_prefix(self):
        detected, cleaned = process_wake_word("jarvis open notepad", "jarvis")
        assert detected is True
        assert cleaned == "open notepad"

    def test_wake_word_detection_with_hey_prefix(self):
        detected, cleaned = process_wake_word("hey jarvis, open youtube", "jarvis")
        assert detected is True
        assert cleaned == "open youtube"

    def test_wake_word_detection_with_ok_prefix(self):
        detected, cleaned = process_wake_word("ok jarvis search google for cats", "jarvis")
        assert detected is True
        assert cleaned == "search google for cats"

    def test_wake_word_absent(self):
        detected, cleaned = process_wake_word("what is the weather today?", "jarvis")
        assert detected is False
        assert cleaned == "what is the weather today?"

    def test_custom_wake_word(self):
        detected, cleaned = process_wake_word("computer open calculator", "computer")
        assert detected is True
        assert cleaned == "open calculator"

    def test_wake_word_case_insensitive(self):
        detected, cleaned = process_wake_word("JARVIS open vs code", "jarvis")
        assert detected is True
        assert cleaned == "open vs code"


# ── 2. Settings Toggle Enforced Server-Side ──────────────────────────

class TestServerSideDesktopToggle:
    @pytest.mark.asyncio
    async def test_fast_path_refused_when_desktop_actions_disabled(self):
        """When user desktop_actions_enabled is False, fast-path refuses action."""
        from app.voice.pipeline import VoicePipeline
        from app.voice.providers.mock import MockLLM, MockSTT, MockTTS
        from app.desktop.fast_path import parse_fast_path

        events = []
        async def on_event(ev):
            events.append(ev)

        pipeline = VoicePipeline(
            stt=MockSTT(),
            llm=MockLLM(),
            tts=MockTTS(),
            on_event=on_event,
            user_id="user_disabled_123",
        )

        metrics = TurnMetricsData(
            session_id="s1",
            conversation_id="s1",
            user_id="user_disabled_123",
            turn_index=0,
        )

        commands = parse_fast_path("open notepad")
        assert commands is not None

        with patch("app.voice.pipeline.get_user_desktop_settings", return_value={"desktop_actions_enabled": False, "wake_word_enabled": False}):
            await pipeline._handle_fast_path(commands, metrics, 0.0)

        # Confirm refusal transcript emitted
        transcripts = [e for e in events if e.get("type") == "agent_transcript"]
        assert len(transcripts) >= 1
        assert "disabled in your settings" in transcripts[0]["text"]

        # Confirm desktop_action denied event emitted
        action_events = [e for e in events if e.get("type") == "desktop_action" and e.get("state") == "denied"]
        assert len(action_events) >= 1

    @pytest.mark.asyncio
    async def test_desktop_tools_refused_when_disabled(self):
        """Tool execution returns error when desktop actions are disabled in user settings."""
        from app.tools.base import ToolContext
        from app.tools.builtin.desktop_tools import OpenApplicationTool, OpenWebsiteTool, SearchWebTool

        ctx = ToolContext(user_id="user_disabled_123", metadata={"desktop_actions_enabled": False})

        app_tool = OpenApplicationTool()
        res = await app_tool.execute({"app": "notepad"}, context=ctx)
        assert res["ok"] is False
        assert res["code"] == "denied"
        assert "disabled" in res["message"].lower()

        site_tool = OpenWebsiteTool()
        res_site = await site_tool.execute({"site": "youtube.com"}, context=ctx)
        assert res_site["ok"] is False
        assert res_site["code"] == "denied"

        search_tool = SearchWebTool()
        res_search = await search_tool.execute({"engine": "google", "query": "livekit"}, context=ctx)
        assert res_search["ok"] is False
        assert res_search["code"] == "denied"


# ── 3. Spoken Turn vs Typed Turn Wake-Word Filtering ────────────────

class TestPipelineWakeWordFiltering:
    @pytest.mark.asyncio
    async def test_spoken_turn_ignored_without_wake_word(self):
        """Spoken turn without wake-word is ignored when wake-word is enabled."""
        from app.voice.pipeline import VoicePipeline
        from app.voice.providers.mock import MockLLM, MockSTT, MockTTS

        events = []
        async def on_event(ev):
            events.append(ev)

        mock_stt = MockSTT()
        mock_stt.transcribe = AsyncMock(return_value="what is the time")

        mock_llm = MockLLM()
        mock_llm.generate_response = AsyncMock()

        pipeline = VoicePipeline(
            stt=mock_stt,
            llm=mock_llm,
            tts=MockTTS(),
            on_event=on_event,
            user_id="user_wake_enabled",
        )

        with patch("app.voice.pipeline.get_user_desktop_settings", return_value={"desktop_actions_enabled": True, "wake_word_enabled": True, "wake_word": "jarvis"}):
            await pipeline._run_turn(b"audio_bytes", 16000)

        # Wake-word ignored event emitted
        ignored_events = [e for e in events if e.get("type") == "wake_word_ignored"]
        assert len(ignored_events) == 1
        assert ignored_events[0]["wake_word"] == "jarvis"

        # LLM was never called
        mock_llm.generate_response.assert_not_called()

    @pytest.mark.asyncio
    async def test_typed_turn_bypasses_wake_word(self):
        """Typed turn bypasses wake-word check even when wake-word is enabled."""
        from app.voice.pipeline import VoicePipeline
        from app.voice.providers.mock import MockLLM, MockSTT, MockTTS

        events = []
        async def on_event(ev):
            events.append(ev)

        mock_llm = MockLLM()
        mock_llm.generate_response = AsyncMock(return_value="Hello there!")

        pipeline = VoicePipeline(
            stt=MockSTT(),
            llm=mock_llm,
            tts=MockTTS(),
            on_event=on_event,
            user_id="user_wake_enabled",
        )

        with patch("app.voice.pipeline.get_user_desktop_settings", return_value={"desktop_actions_enabled": True, "wake_word_enabled": True, "wake_word": "jarvis"}):
            # Typed turn without wake word
            await pipeline.process_text_turn("how are you")

        # Did NOT emit wake_word_ignored
        ignored_events = [e for e in events if e.get("type") == "wake_word_ignored"]
        assert len(ignored_events) == 0


# ── 4. User Scoping for /desktop/actions ─────────────────────────────

class TestDesktopActionsUserScoping:
    @pytest.mark.asyncio
    async def test_user_a_never_sees_user_b_actions(self):
        """GET /desktop/actions is strictly isolated to the authenticated user."""
        from app.api.desktop import list_desktop_actions
        from app.db.models import User

        user_a = User(id=uuid4(), email="usera@example.com", hashed_password="pw", role="user")
        user_b = User(id=uuid4(), email="userb@example.com", hashed_password="pw", role="user")

        audit_logger.clear_memory_logs()

        # Log action for user A
        await audit_logger.log_tool_call(
            tool_name="fast_path:open_app",
            user_id=str(user_a.id),
            input_params={"app": "notepad"},
            output_result={"message": "Opened Notepad."},
            success=True,
            error_message=None,
            permission_level="LOW",
        )

        # Log action for user B
        await audit_logger.log_tool_call(
            tool_name="fast_path:open_site",
            user_id=str(user_b.id),
            input_params={"url": "https://youtube.com"},
            output_result={"message": "Opened YouTube."},
            success=True,
            error_message=None,
            permission_level="LOW",
        )

        # Fetch actions for User A
        mock_db = AsyncMock()
        mock_db.scalar = AsyncMock(return_value=0)
        mock_execute = MagicMock()
        mock_execute.scalars.return_value.all.return_value = []
        mock_db.execute = AsyncMock(return_value=mock_execute)

        res_a = await list_desktop_actions(limit=20, offset=0, current_user=user_a, db=mock_db)
        # Should only contain user A's action
        for act in res_a.actions:
            assert act.action == "open_app"
            assert act.target == "notepad"
        assert res_a.total == 1

        # Fetch actions for User B
        res_b = await list_desktop_actions(limit=20, offset=0, current_user=user_b, db=mock_db)
        for act in res_b.actions:
            assert act.action == "open_site"
            assert act.target == "https://youtube.com"
        assert res_b.total == 1


# ── 5. Read-only Allow-list Endpoint ─────────────────────────────────

class TestDesktopAllowlistEndpoint:
    @pytest.mark.asyncio
    async def test_get_allowlist_returns_apps_and_sites(self):
        from app.api.desktop import get_desktop_allowlist
        from app.db.models import User

        user = User(id=uuid4(), email="test@example.com", hashed_password="pw", role="user")
        res = await get_desktop_allowlist(_current_user=user)

        assert "notepad" in res.applications
        assert "vscode" in res.applications
        assert "calculator" in res.applications
        assert "youtube.com" in res.sites
        assert "google.com" in res.sites
        assert "allowlist.json" in res.note


# ── 6. Analytics Aggregation with Desktop Actions ────────────────────

class TestAnalyticsDesktopAggregation:
    @pytest.mark.asyncio
    async def test_desktop_actions_appear_in_analytics(self):
        tracker = MetricsTracker()

        # Record desktop turn metrics
        t1 = TurnMetricsData(
            session_id="s1",
            conversation_id="s1",
            user_id="u1",
            turn_index=0,
            agent_name="desktop",
            tool_name="fast_path:open_app",
            tool_success=True,
            tool_latency_ms=45.0,
            total_turn_latency_ms=50.0,
        )
        t2 = TurnMetricsData(
            session_id="s1",
            conversation_id="s1",
            user_id="u1",
            turn_index=1,
            agent_name="desktop",
            tool_name="fast_path:open_site",
            tool_success=False,
            tool_latency_ms=30.0,
            total_turn_latency_ms=35.0,
        )
        await tracker.record_turn(t1)
        await tracker.record_turn(t2)

        data = await tracker.get_tool_metrics()
        assert "desktop_actions" in data
        assert len(data["desktop_actions"]) >= 2

        actions_by_name = {d["action"]: d for d in data["desktop_actions"]}
        assert "open_app" in actions_by_name
        assert actions_by_name["open_app"]["calls"] == 1
        assert actions_by_name["open_app"]["success_count"] == 1
        assert actions_by_name["open_app"]["success_rate"] == 1.0

        assert "open_site" in actions_by_name
        assert actions_by_name["open_site"]["calls"] == 1
        assert actions_by_name["open_site"]["failure_count"] == 1
        assert actions_by_name["open_site"]["success_rate"] == 0.0
