"""LiveKit Agents worker integrating STT, intent routing, multi-agent reasoning, and TTS.

Part 4 replaces the simple transport echo with an intelligent multi-agent pipeline:
user speech -> STT -> AgentRouter -> specialized agent -> response -> TTS -> user.
It also supports user interruption and publishes live transcription and agent metadata.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import shutil
import time
from collections import deque
from typing import Any
from uuid import UUID

from livekit import rtc
from livekit.agents import AgentServer, AutoSubscribe, JobContext, JobExecutorType, cli

from app.agents.registry import create_default_registry
from app.agents.router import AgentRouter
from app.core.config import settings
from app.core.sentry import init_sentry
from app.desktop.bridge import DesktopBridge

init_sentry("nova-voice-agent")
from app.voice.pipeline import VoicePipeline
from app.voice.providers.base import LLMProvider, STTProvider, TTSProvider
from app.voice.providers.mock import MockLLM, MockSTT, MockTTS
from app.voice.providers.ollama import OllamaLLM
from app.voice.providers.piper import PiperTTS
from app.voice.providers.whisper import FasterWhisperSTT

logger = logging.getLogger("nova.voice.worker")

SAMPLE_RATE = 48_000
NUM_CHANNELS = 1
RMS_SPEECH_THRESHOLD = 500.0
MIN_SPEECH_SECONDS = 0.15
END_OF_SPEECH_SILENCE_SECONDS = 0.60

EVENT_TOPIC = "nova.voice.events"
ACK_TOPIC = "nova.voice.ack"


def frame_duration(frame: rtc.AudioFrame) -> float:
    return frame.samples_per_channel / frame.sample_rate


def frame_rms(frame: rtc.AudioFrame) -> float:
    samples = frame.data
    if not samples:
        return 0.0
    square_sum = sum(float(sample) * float(sample) for sample in samples)
    return math.sqrt(square_sum / len(samples))


def copy_frame(frame: rtc.AudioFrame) -> rtc.AudioFrame:
    return rtc.AudioFrame(
        data=bytes(frame.data),
        sample_rate=frame.sample_rate,
        num_channels=frame.num_channels,
        samples_per_channel=frame.samples_per_channel,
    )


class SilenceDetector:
    """Detect speech segments with adaptive noise-floor, transient, and speaker-echo gating."""

    def __init__(
        self,
        speech_threshold: float = RMS_SPEECH_THRESHOLD,
        noise_alpha: float = 0.05,
        noise_multiplier: float = 2.5,
        interrupt_multiplier: float = 3.0,
        echo_cooldown_seconds: float = 0.5,
        min_consecutive_speech_seconds: float = 0.06,
        min_utterance_rms_ratio: float = 1.05,
    ) -> None:
        self.speech_threshold = speech_threshold
        self.noise_alpha = noise_alpha
        self.noise_multiplier = noise_multiplier
        self.interrupt_multiplier = interrupt_multiplier
        self.echo_cooldown_seconds = echo_cooldown_seconds
        self.min_consecutive_speech_seconds = min_consecutive_speech_seconds
        self.min_utterance_rms_ratio = min_utterance_rms_ratio
        self.is_speaking = False
        self.speech_duration = 0.0
        self.silence_duration = 0.0
        self._noise_floor = 0.0
        self._barge_in_active = False
        self._consecutive_speech_duration = 0.0
        self._max_consecutive_speech_duration = 0.0
        self._active_rms_sum = 0.0
        self._active_frame_count = 0
        self._frames: deque[rtc.AudioFrame] = deque(maxlen=800)

    def current_threshold(
        self,
        *,
        is_agent_speaking: bool = False,
        in_echo_cooldown: bool = False,
    ) -> float:
        base = max(self.speech_threshold, self._noise_floor * self.noise_multiplier)
        if (is_agent_speaking or in_echo_cooldown) and not self._barge_in_active:
            return base * self.interrupt_multiplier
        return base

    def observe(
        self,
        frame: rtc.AudioFrame,
        *,
        is_agent_speaking: bool = False,
        in_echo_cooldown: bool = False,
    ) -> tuple[bool, list[rtc.AudioFrame] | None]:
        """Observe audio frame.

        Returns:
            tuple (is_speaking_now, completed_frames_if_finished)
        """
        duration = frame_duration(frame)
        rms = frame_rms(frame)
        threshold = self.current_threshold(
            is_agent_speaking=is_agent_speaking,
            in_echo_cooldown=in_echo_cooldown,
        )
        speaking_now = rms >= threshold

        if not self.is_speaking and not speaking_now and not is_agent_speaking:
            bounded_rms = min(rms, 2000.0)
            if self._noise_floor == 0.0:
                self._noise_floor = bounded_rms
            else:
                self._noise_floor = (
                    (1.0 - self.noise_alpha) * self._noise_floor
                    + self.noise_alpha * bounded_rms
                )

        if (is_agent_speaking or in_echo_cooldown) and not speaking_now and not self._barge_in_active:
            if self.is_speaking:
                self.reset()
            return False, None

        if speaking_now:
            if not self.is_speaking:
                self._frames.clear()
            if is_agent_speaking or in_echo_cooldown:
                self._barge_in_active = True
            self.is_speaking = True
            self.speech_duration += duration
            self.silence_duration = 0.0
            self._consecutive_speech_duration += duration
            if self._consecutive_speech_duration > self._max_consecutive_speech_duration:
                self._max_consecutive_speech_duration = self._consecutive_speech_duration
            self._active_rms_sum += rms
            self._active_frame_count += 1
            self._frames.append(copy_frame(frame))
            return True, None

        if not self.is_speaking:
            return False, None

        self._consecutive_speech_duration = 0.0
        self.silence_duration += duration
        self._frames.append(copy_frame(frame))
        if self.silence_duration >= END_OF_SPEECH_SILENCE_SECONDS:
            mean_active_rms = (
                self._active_rms_sum / self._active_frame_count
                if self._active_frame_count > 0
                else 0.0
            )
            min_mean_rms = self.current_threshold() * self.min_utterance_rms_ratio
            if (
                self.speech_duration >= MIN_SPEECH_SECONDS
                and self._max_consecutive_speech_duration >= self.min_consecutive_speech_seconds
                and mean_active_rms >= min_mean_rms
            ):
                completed_frames = list(self._frames)
                self.reset()
                return False, completed_frames
            # Drop brief transient clicks/pops rather than stalling or hallucinating on STT
            self.reset()
            return False, None

        return True, None

    def reset(self) -> None:
        self.is_speaking = False
        self.speech_duration = 0.0
        self.silence_duration = 0.0
        self._barge_in_active = False
        self._consecutive_speech_duration = 0.0
        self._max_consecutive_speech_duration = 0.0
        self._active_rms_sum = 0.0
        self._active_frame_count = 0
        self._frames.clear()


def create_default_providers() -> tuple[STTProvider, LLMProvider, TTSProvider]:
    """Instantiate resilient ProviderChains (Groq, Gemini, Deepgram, Piper, Ollama) with circuit breaker."""
    from app.voice.providers.chain import build_llm_chain, build_stt_chain, build_tts_chain

    stt = build_stt_chain()
    llm = build_llm_chain()
    tts = build_tts_chain()
    return stt, llm, tts


def _prewarm_worker(_proc: Any) -> None:
    """Preload local Piper TTS model during worker process init before jobs arrive."""
    if "piper" in settings.parsed_tts_providers:
        PiperTTS().warm_up_sync()


server = AgentServer(
    job_executor_type=JobExecutorType.THREAD,
    setup_fnc=_prewarm_worker,
    num_idle_processes=1,
    initialize_process_timeout=60.0,
    load_threshold=0.9,
)


def _livekit_identity_to_user_id(identity: str) -> str | None:
    """Derive the authenticated UUID embedded in NOVA's private room identity."""
    raw_identity = identity.removeprefix("nova-user-")
    try:
        return str(UUID(raw_identity))
    except ValueError:
        logger.warning("LiveKit identity is not a NOVA user identity: %s", identity)
        return None


@server.rtc_session(agent_name=settings.livekit_agent_name)
async def entrypoint(ctx: JobContext) -> None:
    logger.info("connecting NOVA voice worker to room %s", ctx.room.name)
    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)

    # Prewarm provider HTTP connections and in-process Piper model as early as possible
    stt_provider, llm_provider, tts_provider = create_default_providers()
    warm_up_tasks: list[asyncio.Task[None]] = []
    for _prov in (stt_provider, llm_provider, tts_provider):
        warm_up = getattr(_prov, "warm_up", None)
        if callable(warm_up):
            warm_up_tasks.append(asyncio.create_task(warm_up()))

    stream: rtc.AudioStream | None = None
    source: rtc.AudioSource | None = None
    audio_source_lock = asyncio.Lock()
    room_closing = asyncio.Event()
    rtc_error_cls = getattr(rtc, "RtcError", Exception)
    text_turn_tasks: set[asyncio.Task[None]] = set()
    pipeline: VoicePipeline | None = None
    watchdog_task: asyncio.Task[None] | None = None
    pipeline_task: asyncio.Task[None] | None = None

    def _clear_audio_queue() -> None:
        if source is None:
            return
        try:
            source.clear_queue()
        except Exception as exc:
            logger.debug("audio source clear_queue ignored: %s", exc)

    async def _close_stream_safely() -> None:
        if stream is None:
            return
        try:
            await stream.aclose()
        except Exception as exc:
            logger.debug("audio stream close ignored: %s", exc)

    try:
        # Wait specifically for the human user participant, ignoring the companion
        user_identity = ctx.room.name if ctx.room.name.startswith("nova-user-") else None
        participant = await ctx.wait_for_participant(identity=user_identity)
        stream = rtc.AudioStream.from_participant(
            participant=participant,
            track_source=rtc.TrackSource.SOURCE_MICROPHONE,
            sample_rate=SAMPLE_RATE,
            num_channels=NUM_CHANNELS,
        )
        source = rtc.AudioSource(SAMPLE_RATE, NUM_CHANNELS, queue_size_ms=200)
        track = rtc.LocalAudioTrack.create_audio_track("nova-voice-agent", source)

        # Prepare event dispatcher
        async def publish_event(event: dict[str, Any]) -> None:
            try:
                payload_str = json.dumps(event)
                payload_bytes = payload_str.encode("utf-8")
                # Publish structured event on nova.voice.events
                await ctx.room.local_participant.publish_data(
                    payload_bytes,
                    reliable=True,
                    destination_identities=[participant.identity],
                    topic=EVENT_TOPIC,
                )
                # If agent response is final, also publish on ACK_TOPIC for Part 2 backwards compatibility
                if event.get("type") == "agent_transcript" and event.get("text"):
                    await ctx.room.local_participant.publish_data(
                        event["text"].encode("utf-8"),
                        reliable=True,
                        destination_identities=[participant.identity],
                        topic=ACK_TOPIC,
                    )
                # Update LiveKit participant attributes on state changes
                if event.get("type") == "agent_state":
                    state = event.get("state", "listening")
                    agent_name = event.get("agent_name", "main_assistant")
                    agent_display = event.get("agent_display_name", "Main Assistant")
                    await ctx.room.local_participant.set_attributes({
                        "lk.agent.state": state,
                        "nova.agent.name": agent_name,
                        "nova.agent.display_name": agent_display,
                    })
            except Exception:
                logger.exception("failed to publish voice event to room")

        # Audio playback callback serialized with asyncio.Lock and guarded against disconnect races
        async def play_audio_chunk(chunk: bytes) -> None:
            if not chunk or room_closing.is_set() or source is None:
                return
            usable_len = len(chunk) - (len(chunk) % 2)
            if usable_len <= 0:
                return
            pcm_data = chunk[:usable_len] if usable_len != len(chunk) else chunk
            frame = rtc.AudioFrame(
                data=pcm_data,
                sample_rate=SAMPLE_RATE,
                num_channels=NUM_CHANNELS,
                samples_per_channel=usable_len // 2,
            )
            async with audio_source_lock:
                if room_closing.is_set():
                    return
                try:
                    await source.capture_frame(frame)
                except rtc_error_cls as exc:
                    if room_closing.is_set() or "InvalidState" in str(exc):
                        logger.debug("ignoring AudioSource capture_frame after disconnect/close: %s", exc)
                        return
                    raise

        registry = create_default_registry()
        router = AgentRouter(registry=registry, llm=llm_provider)
        pipeline = VoicePipeline(
            stt=stt_provider,
            llm=llm_provider,
            tts=tts_provider,
            router=router,
            on_event=publish_event,
            on_audio_chunk=play_audio_chunk,
            user_id=_livekit_identity_to_user_id(participant.identity),
            session_id=ctx.room.name,
        )

        # Inject DesktopBridge so fast-path and desktop tools can reach the companion.
        user_id_str = _livekit_identity_to_user_id(participant.identity)
        if user_id_str:
            bridge = DesktopBridge(room=ctx.room, user_id=user_id_str)
            pipeline.context.metadata["desktop_bridge"] = bridge

        session_start_time = time.monotonic()
        last_activity_time = time.monotonic()

        @ctx.room.on("disconnected")
        def on_room_disconnected(*_args: Any) -> None:
            room_closing.set()
            asyncio.create_task(_close_stream_safely())

        @ctx.room.on("data_received")
        def on_data_received(data_packet: rtc.DataPacket) -> None:
            nonlocal last_activity_time
            if room_closing.is_set():
                return
            last_activity_time = time.monotonic()
            try:
                raw_text = data_packet.data.decode("utf-8")
                payload = json.loads(raw_text)
                if payload.get("type") == "user_chat" and payload.get("text"):
                    text = str(payload["text"])
                    logger.info("received typed input via data channel: %s", text[:60])
                    if pipeline is not None:
                        task = asyncio.create_task(pipeline.process_text_turn(text))
                        text_turn_tasks.add(task)
                        task.add_done_callback(text_turn_tasks.discard)
            except Exception:
                logger.warning("failed to process incoming room data packet")

        # Publish agent audio track and initial attributes only after data/pipeline handlers are ready
        await ctx.room.local_participant.publish_track(
            track,
            rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_UNKNOWN),
        )
        await ctx.room.local_participant.set_attributes({
            "lk.agent.state": "listening",
            "nova.agent.name": "main_assistant",
            "nova.agent.display_name": "Main Assistant",
        })

        async def _shutdown_session(reason: str, limit_seconds: int) -> None:
            room_closing.set()
            try:
                await publish_event({
                    "type": "session_terminated",
                    "reason": reason,
                    "limit_seconds": limit_seconds,
                })
            except Exception:
                pass
            try:
                await ctx.room.disconnect()
            except Exception:
                pass
            await _close_stream_safely()

        async def session_watchdog() -> None:
            """Enforces idle timeout and maximum session length to conserve LiveKit minutes."""
            while not room_closing.is_set():
                await asyncio.sleep(5)
                if room_closing.is_set():
                    break
                now = time.monotonic()
                if settings.livekit_max_session_seconds > 0 and (now - session_start_time) > settings.livekit_max_session_seconds:
                    logger.warning(
                        "LiveKit room %s exceeded MAX session duration (%ds); disconnecting.",
                        ctx.room.name,
                        settings.livekit_max_session_seconds,
                    )
                    await _shutdown_session("max_session_duration_exceeded", settings.livekit_max_session_seconds)
                    break

                if settings.livekit_idle_timeout_seconds > 0 and (now - last_activity_time) > settings.livekit_idle_timeout_seconds:
                    logger.warning(
                        "LiveKit room %s reached IDLE timeout (%ds); disconnecting.",
                        ctx.room.name,
                        settings.livekit_idle_timeout_seconds,
                    )
                    await _shutdown_session("idle_timeout", settings.livekit_idle_timeout_seconds)
                    break

        watchdog_task = asyncio.create_task(session_watchdog())
        detector = SilenceDetector()

        async for audio_event in stream:
            if room_closing.is_set():
                break
            pipeline_state = getattr(pipeline, "state", "listening")
            is_agent_speaking = pipeline_state == "speaking"
            last_ended = getattr(pipeline, "_last_speaking_ended_at", 0.0)
            in_echo_cooldown = (
                not is_agent_speaking
                and last_ended > 0.0
                and (time.monotonic() - last_ended) < detector.echo_cooldown_seconds
            )
            speaking_now, completed_frames = detector.observe(
                audio_event.frame,
                is_agent_speaking=is_agent_speaking,
                in_echo_cooldown=in_echo_cooldown,
            )
            if speaking_now or completed_frames is not None or pipeline_state != "listening":
                last_activity_time = time.monotonic()

            # User Interruption: if user begins speaking while agent is actively speaking, interrupt!
            if speaking_now and pipeline_task is not None and not pipeline_task.done() and is_agent_speaking:
                logger.info("user started speaking; interrupting agent")
                pipeline.interrupt()
                _clear_audio_queue()
                try:
                    await pipeline_task
                except (asyncio.CancelledError, Exception):
                    pass
                pipeline_task = None
                try:
                    await ctx.room.local_participant.set_attributes({"lk.agent.state": "listening"})
                except Exception:
                    pass

            if completed_frames is None:
                continue

            # Convert frames to raw 16-bit PCM bytes
            raw_pcm = b"".join(bytes(f.data) for f in completed_frames)

            # Trigger pipeline turn in background task (await prior turn cancellation inside pipeline)
            if pipeline_task is not None and not pipeline_task.done():
                pipeline.interrupt()
                _clear_audio_queue()
                try:
                    await pipeline_task
                except (asyncio.CancelledError, Exception):
                    pass
            pipeline_task = asyncio.create_task(
                pipeline.process_audio_turn(raw_pcm, sample_rate=SAMPLE_RATE)
            )

    finally:
        room_closing.set()
        for warm_task in warm_up_tasks:
            if not warm_task.done():
                warm_task.cancel()
        if warm_up_tasks:
            await asyncio.gather(*warm_up_tasks, return_exceptions=True)
        if watchdog_task is not None:
            if not watchdog_task.done():
                watchdog_task.cancel()
            await asyncio.gather(watchdog_task, return_exceptions=True)
        for text_task in list(text_turn_tasks):
            if not text_task.done():
                text_task.cancel()
        if text_turn_tasks:
            await asyncio.gather(*text_turn_tasks, return_exceptions=True)
        if pipeline is not None:
            pipeline.interrupt()
        _clear_audio_queue()
        if pipeline_task is not None and not pipeline_task.done():
            try:
                await asyncio.wait_for(pipeline_task, timeout=3.0)
            except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
                pipeline_task.cancel()
                await asyncio.gather(pipeline_task, return_exceptions=True)
        await _close_stream_safely()
        if source is not None:
            try:
                await source.aclose()
            except Exception as exc:
                logger.debug("audio source close ignored: %s", exc)
        for _prov in (stt_provider, llm_provider, tts_provider):
            aclose = getattr(_prov, "aclose", None)
            if callable(aclose):
                try:
                    await aclose()
                except Exception:
                    logger.warning("failed to close provider cleanly", exc_info=True)
        logger.info("NOVA voice worker stopped for room %s", ctx.room.name)


if __name__ == "__main__":
    cli.run_app(server)
