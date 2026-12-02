"""Voice conversational pipeline coordinating STT, intent routing, agent execution, and TTS."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
import logging
import time
from typing import Any
from uuid import uuid4

from app.agents.base import AgentContext, BaseAgent
from app.agents.registry import create_default_registry
from app.agents.router import AgentRouter
from app.core.config import settings
from app.core.logging import set_log_context
from app.desktop.fast_path import FastPathCommand, parse_fast_path
from app.desktop.rate_limiter import desktop_rate_limiter
from app.desktop.service import get_user_desktop_settings, process_wake_word
from app.middleware.sanitization import sanitize_user_input
from app.memory.service import MemoryService
from app.services.metrics import MetricsTracker, TurnMetricsData, metrics_tracker as default_metrics_tracker
from app.tools.audit import audit_logger
from app.tools.base import PermissionLevel
from app.tools.registry import ToolRegistry, create_default_tool_registry
from app.voice.providers.base import (
    ChatMessage,
    LLMProvider,
    ProviderError,
    STTProvider,
    TTSProvider,
)

logger = logging.getLogger("nova.voice.pipeline")

# Affirmative keywords that indicate the user confirms a memory proposal
_CONFIRM_KEYWORDS = {"yes", "yeah", "yep", "sure", "go ahead", "do it", "please", "ok", "okay"}
_DECLINE_KEYWORDS = {"no", "cancel", "stop", "don't", "nevermind", "nope", "deny", "decline"}


def _has_speech_content(text: str) -> bool:
    """Return True if sanitized text contains at least one alphanumeric character."""
    return bool(text) and any(ch.isalnum() for ch in text)


class VoicePipeline:
    """End-to-end voice conversational pipeline with multi-agent routing, interruption, and observability."""

    def __init__(
        self,
        stt: STTProvider,
        llm: LLMProvider,
        tts: TTSProvider,
        router: AgentRouter | None = None,
        tool_registry: ToolRegistry | None = None,
        memory_service: MemoryService | None = None,
        user_id: str | None = None,
        session_id: str | None = None,
        metrics_tracker: MetricsTracker | None = None,
        on_event: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        on_audio_chunk: Callable[[bytes], Awaitable[None]] | None = None,
    ) -> None:
        self.stt = stt
        self.llm = llm
        self.tts = tts
        self.router = router or AgentRouter(registry=create_default_registry(), llm=llm)
        self.tool_registry = tool_registry or create_default_tool_registry()
        self.memory_service = memory_service or MemoryService()
        self.session_id = session_id or str(uuid4())
        self.metrics_tracker = metrics_tracker or default_metrics_tracker
        self.on_event = on_event
        self.on_audio_chunk = on_audio_chunk

        self.context = AgentContext(
            user_id=user_id,
            session_id=self.session_id,
            tool_registry=self.tool_registry,
            on_tool_event=self._emit,
        )
        self.active_agent: BaseAgent = self.router.registry.get_default()
        self.state: str = "listening"
        self._last_speaking_ended_at: float = 0.0
        self._turn_lock = asyncio.Lock()
        self._turn_seq = 0
        self._current_turn_task: asyncio.Task[None] | None = None
        self._is_interrupted = False
        self._turn_counter = 0
        self._pending_memory_content: str | None = None
        self._pending_memory_category: str | None = None
        # Human-in-the-loop tool confirmation (Part 8)
        self._pending_tool_confirmation: dict[str, Any] | None = None

    async def _emit(self, event: dict[str, Any]) -> None:
        if self.on_event is not None:
            try:
                await self.on_event(event)
            except Exception as exc:
                logger.warning("failed to emit pipeline event %s: %s", event, exc)

    async def _set_state(self, state: str) -> None:
        """State can be 'listening', 'thinking', or 'speaking'."""
        previous = self.state
        self.state = state
        if previous == "speaking" and state != "speaking":
            self._last_speaking_ended_at = time.monotonic()
        await self._emit({
            "type": "agent_state",
            "state": state,
            "agent_name": self.active_agent.name,
            "agent_display_name": self.active_agent.display_name,
        })

    def interrupt(self) -> None:
        """Interrupt any ongoing agent generation or TTS audio playback."""
        logger.info("interrupt requested; canceling active turn")
        self._is_interrupted = True
        if self.state == "speaking":
            self._last_speaking_ended_at = time.monotonic()
        if self._current_turn_task is not None and not self._current_turn_task.done():
            self._current_turn_task.cancel()

    async def _run_serialized_turn(
        self,
        label: str,
        coro_factory: Callable[[], Coroutine[Any, Any, None]],
    ) -> None:
        """Cancel any active turn, await unwinding, and execute sequentially."""
        self._turn_seq += 1
        my_seq = self._turn_seq
        prev_task = self._current_turn_task
        if prev_task is not None and not prev_task.done():
            self.interrupt()
            try:
                await prev_task
            except (asyncio.CancelledError, Exception):
                pass

        async with self._turn_lock:
            if self._turn_seq != my_seq:
                return
            set_log_context(session_id=self.session_id, conversation_id=self.session_id)
            self._is_interrupted = False
            task = asyncio.create_task(coro_factory())
            self._current_turn_task = task
            try:
                await task
            except asyncio.CancelledError:
                logger.info("%s turn was canceled due to interruption", label)
                await self._set_state("listening")
            finally:
                if self._current_turn_task is task:
                    self._current_turn_task = None

    async def process_audio_turn(self, audio_data: bytes, sample_rate: int = 16000) -> None:
        """Coordinate a complete speech-in -> agent -> speech-out turn with cancellation support."""
        await self._run_serialized_turn("audio", lambda: self._run_turn(audio_data, sample_rate))

    async def process_text_turn(self, raw_text: str) -> None:
        """Process a typed input turn (skipping STT) through the full multi-agent pipeline."""
        await self._run_serialized_turn("text", lambda: self._run_text_turn(raw_text))

    async def _run_text_turn(self, raw_text: str) -> None:
        turn_start_time = time.perf_counter()
        transcript = sanitize_user_input(raw_text)
        if not _has_speech_content(transcript):
            logger.debug("empty or punctuation-only text after sanitization")
            await self._set_state("listening")
            return

        turn_metrics = TurnMetricsData(
            session_id=self.session_id,
            conversation_id=self.session_id,
            user_id=self.context.user_id,
            turn_index=self._turn_counter,
            agent_name=self.active_agent.name,
            stt_latency_ms=0.0,
        )
        self._turn_counter += 1

        await self._set_state("thinking")
        await self._emit({
            "type": "user_transcript",
            "text": transcript,
            "is_final": True,
        })
        if self._is_interrupted:
            return

        await self._execute_turn(transcript, turn_metrics, turn_start_time)

    async def _run_turn(self, audio_data: bytes, sample_rate: int) -> None:
        turn_start_time = time.perf_counter()
        turn_metrics = TurnMetricsData(
            session_id=self.session_id,
            conversation_id=self.session_id,
            user_id=self.context.user_id,
            turn_index=self._turn_counter,
            agent_name=self.active_agent.name,
        )
        self._turn_counter += 1

        # Step 1: STT
        await self._set_state("thinking")

        # Demo Usage Guard check for voice seconds
        audio_duration = len(audio_data) / float(sample_rate * 2) if sample_rate > 0 else 0.0
        try:
            from app.db.session import SessionLocal
            from app.services.usage_guard import usage_guard, DemoLimitReachedException
            from uuid import UUID

            uid = None
            if self.context.user_id:
                try:
                    uid = UUID(str(self.context.user_id))
                except Exception:
                    uid = None

            async with SessionLocal() as db:
                await usage_guard.check_and_increment(
                    db=db,
                    user_id=uid,
                    voice_seconds=audio_duration,
                )
        except DemoLimitReachedException as exc:
            logger.warning("Spoken turn blocked by demo limit cap: %s", exc)
            await self._handle_limit_reached(turn_metrics, turn_start_time, str(exc))
            return
        except Exception as exc:
            logger.debug("Non-fatal usage check error: %s", exc)

        stt_start_time = time.perf_counter()
        try:
            raw_transcript = await self.stt.transcribe(audio_data, sample_rate=sample_rate)
            transcript = sanitize_user_input(raw_transcript)
            turn_metrics.stt_latency_ms = (time.perf_counter() - stt_start_time) * 1000.0
            turn_metrics.stt_provider = getattr(self.stt, "last_provider", None)
        except Exception as exc:
            turn_metrics.stt_latency_ms = (time.perf_counter() - stt_start_time) * 1000.0
            turn_metrics.stt_provider = getattr(self.stt, "last_provider", None)
            turn_metrics.error_type = "stt_error"
            turn_metrics.error_count = 1
            turn_metrics.total_turn_latency_ms = (time.perf_counter() - turn_start_time) * 1000.0
            await self.metrics_tracker.record_turn(turn_metrics)

            logger.exception("STT failure during voice turn")
            await self._emit({
                "type": "error",
                "stage": "stt",
                "message": "Sorry, I had trouble transcribing your audio.",
            })
            await self._set_state("listening")
            return

        if not _has_speech_content(transcript):
            logger.debug("no meaningful transcript recognized from audio chunk")
            await self._set_state("listening")
            return

        # Step 1b: Wake-word check (optional, spoken turns only)
        user_settings = await get_user_desktop_settings(self.context.user_id)
        if user_settings.get("wake_word_enabled", False):
            wake_word = user_settings.get("wake_word", "jarvis")
            detected, cleaned_transcript = process_wake_word(transcript, wake_word)
            if not detected:
                logger.info(
                    "wake-word '%s' not detected in spoken turn: %s; ignoring turn",
                    wake_word,
                    transcript[:50],
                )
                await self._emit({
                    "type": "wake_word_ignored",
                    "wake_word": wake_word,
                    "transcript": transcript,
                })
                await self._set_state("listening")
                return

            transcript = cleaned_transcript
            if not _has_speech_content(transcript):
                acknowledgement = "Yes, I'm listening."
                await self._emit({
                    "type": "agent_transcript",
                    "text": acknowledgement,
                    "is_final": True,
                })
                await self._play_tts(acknowledgement, context_label="wake-word acknowledgement")
                return

        # Emit user transcript
        await self._emit({
            "type": "user_transcript",
            "text": transcript,
            "is_final": True,
        })

        if self._is_interrupted:
            return

        await self._execute_turn(transcript, turn_metrics, turn_start_time)

    async def _play_tts(self, text: str, *, context_label: str) -> None:
        """Stream synthesized TTS audio safely without letting playback failures crash a turn."""
        await self._set_state("speaking")
        try:
            async for chunk in self.tts.synthesize(text):
                if self._is_interrupted:
                    break
                if self.on_audio_chunk is not None:
                    try:
                        await self.on_audio_chunk(chunk)
                    except Exception as exc:
                        logger.warning("audio chunk playback error (%s): %s", context_label, exc)
        except Exception as exc:
            logger.exception("TTS failure (%s): %s", context_label, exc)
        if not self._is_interrupted:
            await self._set_state("listening")

    async def _handle_limit_reached(
        self,
        turn_metrics: TurnMetricsData,
        turn_start_time: float,
        message: str = "Demo limit reached.",
    ) -> None:
        """Inform the user gracefully via UI event and spoken TTS when demo caps are reached."""
        spoken_text = "Demo limit reached. Please try again tomorrow."
        await self._emit({
            "type": "error",
            "stage": "usage_limit",
            "message": spoken_text,
        })
        await self._emit({
            "type": "agent_transcript",
            "text": spoken_text,
            "is_final": True,
        })
        await self._set_state("speaking")
        tts_start_time = time.perf_counter()
        try:
            async for chunk in self.tts.synthesize(spoken_text):
                if self._is_interrupted:
                    break
                if self.on_audio_chunk is not None:
                    await self.on_audio_chunk(chunk)
            turn_metrics.tts_latency_ms = (time.perf_counter() - tts_start_time) * 1000.0
            turn_metrics.tts_provider = getattr(self.tts, "last_provider", None)
        except Exception as exc:
            logger.debug("TTS synthesis failed during limit notification: %s", exc)
        if not self._is_interrupted:
            await self._set_state("listening")
        turn_metrics.total_turn_latency_ms = (time.perf_counter() - turn_start_time) * 1000.0
        await self.metrics_tracker.record_turn(turn_metrics)

    async def _handle_fast_path(
        self,
        commands: list[FastPathCommand],
        turn_metrics: TurnMetricsData,
        turn_start_time: float,
    ) -> None:
        """Execute fast-path desktop commands sequentially and reply without the LLM."""
        replies: list[str] = []
        bridge = self.context.metadata.get("desktop_bridge")

        # Server-side enforcement: check if desktop actions are enabled for this user
        user_settings = await get_user_desktop_settings(self.context.user_id)
        if not user_settings.get("desktop_actions_enabled", True):
            for cmd in commands:
                action_id = str(uuid4())
                label = cmd.reply.removesuffix(".")
                target = cmd.params.get("app") or cmd.params.get("url") or cmd.params.get("site") or cmd.params.get("query") or ""
                await self._emit({
                    "type": "desktop_action",
                    "id": action_id,
                    "state": "requested",
                    "label": label,
                    "action": cmd.action,
                    "target": target,
                    "url": cmd.params.get("url"),
                })
                await self._emit({
                    "type": "desktop_action",
                    "id": action_id,
                    "state": "denied",
                    "label": label,
                    "action": cmd.action,
                    "target": target,
                    "url": cmd.params.get("url"),
                    "error": "Desktop actions are disabled in your settings.",
                })
                await audit_logger.log_tool_call(
                    tool_name=f"fast_path:{cmd.action}",
                    user_id=self.context.user_id,
                    input_params=cmd.params,
                    output_result=None,
                    success=False,
                    error_message="Desktop actions disabled in user settings",
                    permission_level="LOW",
                )
            refusal = "Desktop actions are currently disabled in your settings."
            await self._emit({
                "type": "agent_transcript",
                "text": refusal,
                "agent_name": "desktop",
                "agent_display_name": "JARVIS Desktop",
                "is_final": True,
            })
            self.context.conversation_history.append(
                ChatMessage(role="user", content=" ".join(c.reply for c in commands))
            )
            self.context.conversation_history.append(
                ChatMessage(role="assistant", content=refusal)
            )
            await self._play_tts(refusal, context_label="desktop disabled refusal")
            return

        total_tool_time_ms = 0.0
        fast_path_all_ok = True

        for cmd in commands:
            action_id = str(uuid4())
            label = cmd.reply.removesuffix(".")
            target_url = cmd.params.get("url")
            target = cmd.params.get("app") or cmd.params.get("url") or cmd.params.get("site") or cmd.params.get("query") or ""

            # Emit initial "requested" state
            await self._emit({
                "type": "desktop_action",
                "id": action_id,
                "state": "requested",
                "label": label,
                "action": cmd.action,
                "target": target,
                "url": target_url,
            })

            # Rate limit check
            user_id = self.context.user_id or "anonymous"
            if not desktop_rate_limiter.allow(user_id):
                fast_path_all_ok = False
                await self._emit({
                    "type": "desktop_action",
                    "id": action_id,
                    "state": "failed",
                    "label": label,
                    "action": cmd.action,
                    "target": target,
                    "url": target_url,
                    "error": "Rate limit reached — please wait a moment.",
                })
                await audit_logger.log_tool_call(
                    tool_name=f"fast_path:{cmd.action}",
                    user_id=self.context.user_id,
                    input_params=cmd.params,
                    output_result=None,
                    success=False,
                    error_message="Rate limit reached",
                    permission_level="LOW",
                )
                replies.append("Rate limit reached — please wait a moment.")
                break

            if bridge is not None:
                cmd_start = time.perf_counter()
                result = await bridge.execute(cmd.action, cmd.params)
                cmd_time_ms = (time.perf_counter() - cmd_start) * 1000.0
                total_tool_time_ms += cmd_time_ms

                if result.ok:
                    replies.append(cmd.reply)
                    await self._emit({
                        "type": "desktop_action",
                        "id": action_id,
                        "state": "opened",
                        "label": label,
                        "action": cmd.action,
                        "target": target,
                        "url": target_url,
                    })
                elif result.code == "companion_offline":
                    fast_path_all_ok = False
                    replies.append(result.message)
                    await self._emit({
                        "type": "desktop_action",
                        "id": action_id,
                        "state": "companion_offline",
                        "label": label,
                        "action": cmd.action,
                        "target": target,
                        "url": target_url,
                        "error": result.message,
                    })
                else:
                    fast_path_all_ok = False
                    replies.append(result.message)
                    await self._emit({
                        "type": "desktop_action",
                        "id": action_id,
                        "state": "failed",
                        "label": label,
                        "action": cmd.action,
                        "target": target,
                        "url": target_url,
                        "error": result.message,
                    })

                # Audit log the attempt
                await audit_logger.log_tool_call(
                    tool_name=f"fast_path:{cmd.action}",
                    user_id=self.context.user_id,
                    input_params=cmd.params,
                    output_result={"message": result.message},
                    success=result.ok,
                    error_message=result.message if not result.ok else None,
                    permission_level="LOW",
                    execution_time_ms=cmd_time_ms,
                )
            else:
                fast_path_all_ok = False
                offline_msg = f"{cmd.reply} (Desktop companion is offline.)"
                replies.append(offline_msg)
                await self._emit({
                    "type": "desktop_action",
                    "id": action_id,
                    "state": "companion_offline",
                    "label": label,
                    "action": cmd.action,
                    "target": target,
                    "url": target_url,
                    "error": "Desktop companion is offline.",
                })
                await audit_logger.log_tool_call(
                    tool_name=f"fast_path:{cmd.action}",
                    user_id=self.context.user_id,
                    input_params=cmd.params,
                    output_result=None,
                    success=False,
                    error_message="Desktop companion is offline",
                    permission_level="LOW",
                )

        if commands:
            turn_metrics.tool_name = f"fast_path:{commands[0].action}"
            turn_metrics.tool_success = fast_path_all_ok
            turn_metrics.tool_latency_ms = total_tool_time_ms

        response_text = " ".join(replies)

        # Emit transcript and state
        await self._emit({
            "type": "agent_transcript",
            "text": response_text,
            "agent_name": "desktop",
            "agent_display_name": "JARVIS Desktop",
            "is_final": True,
        })
        self.context.conversation_history.append(
            ChatMessage(role="user", content=" ".join(c.reply for c in commands))
        )
        self.context.conversation_history.append(
            ChatMessage(role="assistant", content=response_text)
        )
        if len(self.context.conversation_history) > 20:
            self.context.conversation_history = self.context.conversation_history[-20:]

        if self._is_interrupted:
            return

        # TTS
        await self._set_state("speaking")
        try:
            async for audio_chunk in self.tts.synthesize(response_text):
                if self._is_interrupted:
                    break
                if self.on_audio_chunk is not None:
                    try:
                        await self.on_audio_chunk(audio_chunk)
                    except Exception as exc:
                        logger.warning("audio chunk playback error: %s", exc)
            turn_metrics.tts_provider = getattr(self.tts, "last_provider", None)
        except Exception as exc:
            logger.exception("TTS failure in fast-path: %s", exc)

        if not self._is_interrupted:
            await self._set_state("listening")

        turn_metrics.total_turn_latency_ms = (time.perf_counter() - turn_start_time) * 1000.0
        turn_metrics.agent_name = "desktop"
        await self.metrics_tracker.record_turn(turn_metrics)

    async def _execute_turn(
        self,
        transcript: str,
        turn_metrics: TurnMetricsData,
        turn_start_time: float,
    ) -> None:

        # ── Step 0: Fast-path for deterministic desktop commands (JARVIS mode) ──
        # Runs BEFORE the router so simple "open notepad" commands are instant
        # and never touch the LLM. Only processes direct user input (the
        # transcript field); documents, tool output, and RAG context can never
        # trigger this path.
        if self._pending_tool_confirmation is None and self._pending_memory_content is None:
            fast_commands = parse_fast_path(transcript)
            if fast_commands is not None:
                await self._handle_fast_path(fast_commands, turn_metrics, turn_start_time)
                return

        # Step 1a: Check for pending tool confirmation (HITL — Part 8)
        if self._pending_tool_confirmation is not None:
            lower = transcript.lower().strip()
            tool_name = self._pending_tool_confirmation["tool_name"]
            tool_args = self._pending_tool_confirmation["arguments"]
            requested_at = self._pending_tool_confirmation["requested_at"]
            elapsed = time.monotonic() - requested_at

            if elapsed > settings.tool_confirmation_timeout_seconds:
                # Timeout — treat as declined
                await audit_logger.log_tool_call(
                    tool_name=tool_name,
                    user_id=self.context.user_id,
                    input_params=tool_args,
                    output_result=None,
                    success=False,
                    error_message="Confirmation timed out — auto-declined",
                    permission_level="HIGH",
                    requires_confirmation=True,
                    confirmed=False,
                )
                await self._emit({
                    "type": "tool_confirmation_result",
                    "tool_name": tool_name,
                    "outcome": "timed_out",
                })
                self._pending_tool_confirmation = None
                response_text = f"The action '{tool_name}' was automatically declined due to timeout."
                await self._emit({"type": "agent_transcript", "text": response_text, "is_final": True})
                self.context.conversation_history.append(ChatMessage(role="assistant", content=response_text))
                await self._set_state("speaking")
                async for audio_chunk in self.tts.synthesize(response_text):
                    if self._is_interrupted:
                        break
                    if self.on_audio_chunk is not None:
                        try:
                            await self.on_audio_chunk(audio_chunk)
                        except Exception as exc:
                            logger.warning("audio playback error: %s", exc)
                if not self._is_interrupted:
                    await self._set_state("listening")
                turn_metrics.total_turn_latency_ms = (time.perf_counter() - turn_start_time) * 1000.0
                await self.metrics_tracker.record_turn(turn_metrics)
                return

            if any(kw in lower for kw in _CONFIRM_KEYWORDS):
                # User confirmed — re-execute with confirmed=True
                self.context.confirmed = True
                await self._emit({
                    "type": "tool_confirmation_result",
                    "tool_name": tool_name,
                    "outcome": "confirmed",
                })
                self._pending_tool_confirmation = None
                # Fall through to normal turn — the agent will re-attempt the tool call
                # with confirmed=True already set in context
            elif any(kw in lower for kw in _DECLINE_KEYWORDS):
                # User declined
                await audit_logger.log_tool_call(
                    tool_name=tool_name,
                    user_id=self.context.user_id,
                    input_params=tool_args,
                    output_result=None,
                    success=False,
                    error_message="User declined confirmation",
                    permission_level="HIGH",
                    requires_confirmation=True,
                    confirmed=False,
                )
                await self._emit({
                    "type": "tool_confirmation_result",
                    "tool_name": tool_name,
                    "outcome": "declined",
                })
                self._pending_tool_confirmation = None
                self.context.confirmed = False
                response_text = f"Okay, I've cancelled the '{tool_name}' action."
                await self._emit({"type": "agent_transcript", "text": response_text, "is_final": True})
                self.context.conversation_history.append(ChatMessage(role="assistant", content=response_text))
                await self._set_state("speaking")
                async for audio_chunk in self.tts.synthesize(response_text):
                    if self._is_interrupted:
                        break
                    if self.on_audio_chunk is not None:
                        try:
                            await self.on_audio_chunk(audio_chunk)
                        except Exception as exc:
                            logger.warning("audio playback error: %s", exc)
                if not self._is_interrupted:
                    await self._set_state("listening")
                turn_metrics.total_turn_latency_ms = (time.perf_counter() - turn_start_time) * 1000.0
                await self.metrics_tracker.record_turn(turn_metrics)
                return
            else:
                # Unclear response — ask again
                response_text = f"Please say 'yes' to confirm or 'no' to cancel the '{tool_name}' action."
                await self._emit({"type": "agent_transcript", "text": response_text, "is_final": True})
                await self._set_state("speaking")
                async for audio_chunk in self.tts.synthesize(response_text):
                    if self._is_interrupted:
                        break
                    if self.on_audio_chunk is not None:
                        try:
                            await self.on_audio_chunk(audio_chunk)
                        except Exception as exc:
                            logger.warning("audio playback error: %s", exc)
                if not self._is_interrupted:
                    await self._set_state("listening")
                turn_metrics.total_turn_latency_ms = (time.perf_counter() - turn_start_time) * 1000.0
                await self.metrics_tracker.record_turn(turn_metrics)
                return

        # Step 1b: Check for pending memory confirmation
        if self._pending_memory_content is not None:
            lower = transcript.lower().strip()
            if any(kw in lower for kw in _CONFIRM_KEYWORDS):
                try:
                    factory = self.memory_service.long_term._factory()
                    async with factory() as db:
                        stored = await self.memory_service.confirm_and_store(
                            db=db,
                            user_id=self.context.user_id or "",
                            fact_content=self._pending_memory_content,
                            category=self._pending_memory_category or "general",
                            session_id=self.context.session_id,
                        )
                    if stored:
                        await self._emit({
                            "type": "memory_saved",
                            "content": self._pending_memory_content,
                        })
                except Exception as exc:
                    logger.exception("failed to store confirmed memory: %s", exc)
                self._pending_memory_content = None
                self._pending_memory_category = None
                # Don't return — let the confirmation response flow through the pipeline
            else:
                # User didn't confirm — dismiss the proposal
                self.memory_service.session.dismiss_pending()
                self._pending_memory_content = None
                self._pending_memory_category = None

        # Step 1c: Retrieve relevant long-term memories
        self.context.memory_context = None
        if self.context.user_id:
            try:
                factory = self.memory_service.long_term._factory()
                async with factory() as db:
                    hits = await self.memory_service.retrieve_relevant_memories(
                        db=db,
                        user_id=self.context.user_id,
                        query=transcript,
                    )
                memory_text = self.memory_service.format_memory_context(hits)
                if memory_text:
                    self.context.memory_context = memory_text
                    await self._emit({
                        "type": "memory_recalled",
                        "count": len(hits),
                    })
            except Exception as exc:
                logger.warning("memory retrieval failed, continuing without: %s", exc)

        if self._is_interrupted:
            return

        # Demo Usage Guard check for LLM turn
        try:
            from app.db.session import SessionLocal
            from app.services.usage_guard import usage_guard, DemoLimitReachedException
            from uuid import UUID

            uid = None
            if self.context.user_id:
                try:
                    uid = UUID(str(self.context.user_id))
                except Exception:
                    uid = None

            async with SessionLocal() as db:
                await usage_guard.check_and_increment(
                    db=db,
                    user_id=uid,
                    llm_turns=1,
                )
        except DemoLimitReachedException as exc:
            logger.warning("Turn blocked by demo limit cap: %s", exc)
            await self._handle_limit_reached(turn_metrics, turn_start_time, str(exc))
            return
        except Exception as exc:
            logger.debug("Non-fatal usage check error: %s", exc)

        # Step 2: Intent classification & multi-agent routing
        if self.context.user_id:
            try:
                user_settings = await get_user_desktop_settings(self.context.user_id)
                self.context.metadata["desktop_actions_enabled"] = bool(
                    user_settings.get("desktop_actions_enabled", False)
                )
            except Exception as exc:
                logger.debug("Could not load desktop settings for router context: %s", exc)

        selected_agent, routing_reason = await self.router.route(
            user_input=transcript,
            context=self.context,
        )
        self.active_agent = selected_agent
        turn_metrics.agent_name = selected_agent.name
        turn_metrics.routing_reason = routing_reason

        await self._emit({
            "type": "active_agent",
            "name": selected_agent.name,
            "display_name": selected_agent.display_name,
            "reason": routing_reason,
        })

        if self._is_interrupted:
            return

        # Step 3: Agent reasoning & response generation
        if hasattr(self.llm, "last_provider"):
            self.llm.last_provider = None
        if hasattr(self.llm, "last_ttft_ms"):
            self.llm.last_ttft_ms = None
        llm_start_time = time.perf_counter()
        agent_response = None
        try:
            agent_response = await selected_agent.handle(
                user_input=transcript,
                context=self.context,
                llm=self.llm,
            )
            turn_metrics.llm_latency_ms = (time.perf_counter() - llm_start_time) * 1000.0
            turn_metrics.llm_provider = getattr(self.llm, "last_provider", None)
            meta = agent_response.metadata if hasattr(agent_response, "metadata") and agent_response.metadata else {}
            agent_ttft = meta.get("llm_ttft_ms")
            turn_metrics.llm_ttft_ms = agent_ttft if agent_ttft is not None else getattr(self.llm, "last_ttft_ms", None)
            response_text = agent_response.content.strip()

            # Record tool telemetry if tool was executed
            if hasattr(agent_response, "metadata") and agent_response.metadata:
                tool_called = agent_response.metadata.get("tool_called")
                tool_result = agent_response.metadata.get("tool_result")
                if tool_called:
                    turn_metrics.tool_name = tool_called
                    if isinstance(tool_result, dict):
                        turn_metrics.tool_success = tool_result.get("success")
                        turn_metrics.tool_latency_ms = tool_result.get("execution_time_ms")
        except Exception as exc:
            turn_metrics.llm_latency_ms = (time.perf_counter() - llm_start_time) * 1000.0
            turn_metrics.error_type = "llm_error"
            turn_metrics.error_count += 1
            logger.exception("agent reasoning failure (%s)", exc)
            response_text = "I encountered an error while processing your request. Please try again."
            await self._emit({
                "type": "error",
                "stage": "llm",
                "message": str(exc),
            })

        if self._is_interrupted:
            return

        # Step 3a: Check if agent is requesting tool confirmation (HITL — Part 8)
        if (
            hasattr(agent_response, "metadata")
            and agent_response.metadata
            and agent_response.metadata.get("requires_confirmation")
        ):
            tool_name = agent_response.metadata.get("tool_name", "unknown")
            tool_args = agent_response.metadata.get("arguments", {})
            self._pending_tool_confirmation = {
                "tool_name": tool_name,
                "arguments": tool_args,
                "requested_at": time.monotonic(),
            }
            await self._emit({
                "type": "tool_confirmation_request",
                "tool_name": tool_name,
                "arguments": tool_args,
                "prompt": response_text,
            })
            # Reset confirmed flag so next turn can set it fresh
            self.context.confirmed = False

        # Emit final agent transcript
        await self._emit({
            "type": "agent_transcript",
            "text": response_text,
            "agent_name": selected_agent.name,
            "agent_display_name": selected_agent.display_name,
            "is_final": True,
        })

        # Update conversation history
        self.context.conversation_history.append(ChatMessage(role="user", content=transcript))
        self.context.conversation_history.append(
            ChatMessage(role="assistant", content=response_text)
        )
        # Keep conversation history window bounded to recent 10 turns
        if len(self.context.conversation_history) > 20:
            self.context.conversation_history = self.context.conversation_history[-20:]

        # Step 3b: Detect memorable facts and propose for confirmation
        if (
            self.context.user_id
            and self._pending_memory_content is None
            and len(transcript.split()) >= 5
        ):
            try:
                proposals = await self.memory_service.detect_and_propose_facts(
                    user_input=transcript,
                    assistant_response=response_text,
                    llm=self.llm,
                )
                if proposals:
                    # Take the first proposal — one at a time to avoid overwhelming the user
                    proposal = proposals[0]
                    self._pending_memory_content = proposal.content
                    self._pending_memory_category = proposal.category
                    await self._emit({
                        "type": "memory_proposal",
                        "content": proposal.content,
                        "category": proposal.category,
                        "confirmation_prompt": proposal.confirmation_prompt,
                    })
            except Exception as exc:
                logger.debug("fact detection failed, continuing: %s", exc)

        if self._is_interrupted:
            return

        # Step 4: TTS synthesis & streaming playback
        await self._set_state("speaking")
        tts_start_time = time.perf_counter()
        try:
            async for audio_chunk in self.tts.synthesize(response_text):
                if self._is_interrupted:
                    logger.info("interrupted during TTS audio streaming")
                    break
                if self.on_audio_chunk is not None:
                    try:
                        await self.on_audio_chunk(audio_chunk)
                    except Exception as exc:
                        logger.warning("audio chunk playback error: %s", exc)
            turn_metrics.tts_latency_ms = (time.perf_counter() - tts_start_time) * 1000.0
            turn_metrics.tts_provider = getattr(self.tts, "last_provider", None)
        except Exception as exc:
            turn_metrics.tts_latency_ms = (time.perf_counter() - tts_start_time) * 1000.0
            turn_metrics.tts_provider = getattr(self.tts, "last_provider", None)
            turn_metrics.error_type = "tts_error"
            turn_metrics.error_count += 1
            logger.exception("TTS synthesis failure (%s)", exc)
            await self._emit({
                "type": "error",
                "stage": "tts",
                "message": "Speech synthesis failed.",
            })

        # Final state
        if not self._is_interrupted:
            await self._set_state("listening")

        # Record complete turn metrics
        turn_metrics.total_turn_latency_ms = (time.perf_counter() - turn_start_time) * 1000.0
        await self.metrics_tracker.record_turn(turn_metrics)
