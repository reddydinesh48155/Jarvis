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
from livekit.agents import AgentServer, AutoSubscribe, JobContext, cli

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
    """Detect speech segments and track real-time speech activity for interruption."""

    def __init__(self) -> None:
        self.is_speaking = False
        self.speech_duration = 0.0
        self.silence_duration = 0.0
        self._frames: deque[rtc.AudioFrame] = deque(maxlen=800)

    def observe(self, frame: rtc.AudioFrame) -> tuple[bool, list[rtc.AudioFrame] | None]:
        """Observe audio frame.

        Returns:
            tuple (is_speaking_now, completed_frames_if_finished)
        """
        duration = frame_duration(frame)
        speaking_now = frame_rms(frame) >= RMS_SPEECH_THRESHOLD

        if speaking_now:
            if not self.is_speaking:
                self._frames.clear()
            self.is_speaking = True
            self.speech_duration += duration
            self.silence_duration = 0.0
            self._frames.append(copy_frame(frame))
            return True, None

        if not self.is_speaking:
            return False, None

        self.silence_duration += duration
        self._frames.append(copy_frame(frame))
        if (
            self.speech_duration >= MIN_SPEECH_SECONDS
            and self.silence_duration >= END_OF_SPEECH_SILENCE_SECONDS
        ):
            completed_frames = list(self._frames)
            self.reset()
            return False, completed_frames

        return True, None

    def reset(self) -> None:
        self.is_speaking = False
        self.speech_duration = 0.0
        self.silence_duration = 0.0
        self._frames.clear()


def create_default_providers() -> tuple[STTProvider, LLMProvider, TTSProvider]:
    """Instantiate resilient ProviderChains (Groq, Gemini, Deepgram, Piper, Ollama) with circuit breaker."""
    from app.voice.providers.chain import build_llm_chain, build_stt_chain, build_tts_chain

    stt = build_stt_chain()
    llm = build_llm_chain()
    tts = build_tts_chain()
    return stt, llm, tts


server = AgentServer()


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
    await ctx.room.local_participant.publish_track(
        track,
        rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_UNKNOWN),
    )
    await ctx.room.local_participant.set_attributes({
        "lk.agent.state": "listening",
        "nova.agent.name": "main_assistant",
        "nova.agent.display_name": "Main Assistant",
    })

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

    # Audio playback callback
    async def play_audio_chunk(chunk: bytes) -> None:
        if not chunk:
            return
        frame = rtc.AudioFrame(
            data=chunk,
            sample_rate=SAMPLE_RATE,
            num_channels=NUM_CHANNELS,
            samples_per_channel=len(chunk) // 2,
        )
        await source.capture_frame(frame)

    # Initialize providers and pipeline
    stt_provider, llm_provider, tts_provider = create_default_providers()
    warm_up_tasks: list[asyncio.Task[None]] = []
    pipeline: VoicePipeline | None = None
    watchdog_task: asyncio.Task[None] | None = None
    pipeline_task: asyncio.Task[None] | None = None

    try:
        for _prov in (stt_provider, llm_provider, tts_provider):
            warm_up = getattr(_prov, "warm_up", None)
            if callable(warm_up):
                warm_up_tasks.append(asyncio.create_task(warm_up()))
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

        @ctx.room.on("data_received")
        def on_data_received(data_packet: rtc.DataPacket) -> None:
            nonlocal last_activity_time
            last_activity_time = time.monotonic()
            try:
                raw_text = data_packet.data.decode("utf-8")
                payload = json.loads(raw_text)
                if payload.get("type") == "user_chat" and payload.get("text"):
                    text = str(payload["text"])
                    logger.info("received typed input via data channel: %s", text[:60])
                    if pipeline is not None:
                        asyncio.create_task(pipeline.process_text_turn(text))
            except Exception:
                logger.warning("failed to process incoming room data packet")

        async def session_watchdog() -> None:
            """Enforces idle timeout and maximum session length to conserve LiveKit minutes."""
            while True:
                await asyncio.sleep(5)
                now = time.monotonic()
                if settings.livekit_max_session_seconds > 0 and (now - session_start_time) > settings.livekit_max_session_seconds:
                    logger.warning(
                        "LiveKit room %s exceeded MAX session duration (%ds); disconnecting.",
                        ctx.room.name,
                        settings.livekit_max_session_seconds,
                    )
                    try:
                        await publish_event({
                            "type": "session_terminated",
                            "reason": "max_session_duration_exceeded",
                            "limit_seconds": settings.livekit_max_session_seconds,
                        })
                        await ctx.room.disconnect()
                    except Exception:
                        pass
                    break

                if settings.livekit_idle_timeout_seconds > 0 and (now - last_activity_time) > settings.livekit_idle_timeout_seconds:
                    logger.warning(
                        "LiveKit room %s reached IDLE timeout (%ds); disconnecting.",
                        ctx.room.name,
                        settings.livekit_idle_timeout_seconds,
                    )
                    try:
                        await publish_event({
                            "type": "session_terminated",
                            "reason": "idle_timeout",
                            "limit_seconds": settings.livekit_idle_timeout_seconds,
                        })
                        await ctx.room.disconnect()
                    except Exception:
                        pass
                    break

        watchdog_task = asyncio.create_task(session_watchdog())
        detector = SilenceDetector()

        async for audio_event in stream:
            last_activity_time = time.monotonic()
            speaking_now, completed_frames = detector.observe(audio_event.frame)

            # User Interruption: if user begins speaking while agent is actively speaking, interrupt!
            if speaking_now and pipeline_task is not None and not pipeline_task.done() and getattr(pipeline, "state", None) == "speaking":
                logger.info("user started speaking; interrupting agent")
                pipeline.interrupt()
                try:
                    await pipeline_task
                except (asyncio.CancelledError, Exception):
                    pass
                pipeline_task = None
                await ctx.room.local_participant.set_attributes({"lk.agent.state": "listening"})

            if completed_frames is None:
                continue

            # Convert frames to raw 16-bit PCM bytes
            raw_pcm = b"".join(bytes(f.data) for f in completed_frames)

            # Trigger pipeline turn in background task
            pipeline_task = asyncio.create_task(
                pipeline.process_audio_turn(raw_pcm, sample_rate=SAMPLE_RATE)
            )

    finally:
        for warm_task in warm_up_tasks:
            if not warm_task.done():
                warm_task.cancel()
        if warm_up_tasks:
            await asyncio.gather(*warm_up_tasks, return_exceptions=True)
        if watchdog_task is not None and not watchdog_task.done():
            watchdog_task.cancel()
        if pipeline_task is not None and pipeline is not None:
            pipeline.interrupt()
            try:
                await pipeline_task
            except (asyncio.CancelledError, Exception):
                pass
        await stream.aclose()
        await source.aclose()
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
