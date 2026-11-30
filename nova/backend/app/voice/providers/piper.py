"""Piper local TTS provider implementation with in-process voice caching and resampling."""

from __future__ import annotations

from array import array
import asyncio
from collections.abc import AsyncIterator
import json
import logging
import os
from pathlib import Path
import shutil
import threading
from typing import Any
import warnings

from app.core.config import settings
from app.voice.providers.base import ProviderError, TTSProvider

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    try:
        import audioop  # type: ignore[import-not-found]
    except ImportError:
        audioop = None

logger = logging.getLogger("nova.voice.providers.piper")

_VOICE_CACHE: dict[str, Any] = {}
_VOICE_CACHE_LOCK = threading.Lock()


def resample_pcm16(
    pcm_bytes: bytes,
    src_rate: int,
    dst_rate: int,
    state: Any = None,
) -> tuple[bytes, Any]:
    """Resample 16-bit signed mono PCM bytes from src_rate to dst_rate."""
    if not pcm_bytes or src_rate <= 0 or dst_rate <= 0 or src_rate == dst_rate:
        return pcm_bytes, state

    usable_len = len(pcm_bytes) - (len(pcm_bytes) % 2)
    if usable_len <= 0:
        return b"", state
    aligned = pcm_bytes[:usable_len]

    if audioop is not None:
        return audioop.ratecv(aligned, 2, 1, src_rate, dst_rate, state)

    # Pure-Python linear interpolation fallback for Python 3.13+
    samples = array("h")
    samples.frombytes(aligned)
    in_len = len(samples)
    if in_len == 0:
        return b"", None
    out_len = max(1, int(round(in_len * dst_rate / src_rate)))
    if in_len == 1:
        out_samples = array("h", [samples[0]] * out_len)
        return out_samples.tobytes(), None

    out_samples = array("h")
    ratio = (in_len - 1) / max(1, out_len - 1) if out_len > 1 else 0.0
    for idx in range(out_len):
        pos = idx * ratio
        left = int(pos)
        right = min(left + 1, in_len - 1)
        frac = pos - left
        interpolated = int(round(samples[left] * (1.0 - frac) + samples[right] * frac))
        out_samples.append(max(-32768, min(32767, interpolated)))
    return out_samples.tobytes(), None


def _resolve_model_paths(voice: str) -> tuple[Path | None, Path | None]:
    """Locate local Piper .onnx voice model and optional .onnx.json config."""
    candidates: list[Path] = []
    raw = Path(voice)
    candidates.append(raw)
    if raw.suffix != ".onnx":
        candidates.append(Path(f"{voice}.onnx"))

    filename = raw.name if raw.suffix == ".onnx" else f"{raw.name}.onnx"
    search_dirs: list[Path] = []
    env_dir = os.getenv("PIPER_MODEL_DIR")
    if env_dir:
        search_dirs.append(Path(env_dir))
    search_dirs.extend([Path("/app"), Path.cwd(), Path(__file__).resolve().parents[3]])
    for directory in search_dirs:
        candidates.append(directory / filename)

    for onnx_path in candidates:
        if onnx_path.is_file():
            cfg = Path(f"{onnx_path}.json")
            return onnx_path, (cfg if cfg.is_file() else None)
    return None, None


def _read_config_sample_rate(config_path: Path | None, default: int = 22050) -> int:
    if config_path is None or not config_path.is_file():
        return default
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
        rate = int(data.get("audio", {}).get("sample_rate", default))
        return rate if rate > 0 else default
    except Exception:
        return default


def _load_piper_voice_cls() -> Any | None:
    try:
        from piper import PiperVoice  # type: ignore[import-not-found]

        return PiperVoice
    except ImportError:
        try:
            from piper.voice import PiperVoice  # type: ignore[import-not-found]

            return PiperVoice
        except ImportError:
            return None


def _get_cached_piper_voice(onnx_path: Path, config_path: Path | None) -> Any:
    """Load and cache a PiperVoice instance once per resolved ONNX model path."""
    key = str(onnx_path.resolve())
    with _VOICE_CACHE_LOCK:
        cached = _VOICE_CACHE.get(key)
        if cached is not None:
            return cached
        piper_cls = _load_piper_voice_cls()
        if piper_cls is None:
            raise ImportError("piper-tts Python package is not installed")
        logger.info("loading in-process PiperVoice model %s", key)
        voice_obj = piper_cls.load(
            str(onnx_path),
            config_path=str(config_path) if config_path is not None else None,
        )
        _VOICE_CACHE[key] = voice_obj
        return voice_obj


class PiperTTS(TTSProvider):
    """Local fast TTS provider using cached in-process PiperVoice with subprocess fallback."""

    def __init__(
        self,
        voice: str | None = None,
        binary_path: str | None = None,
        chunk_size: int = 4096,
        target_sample_rate: int | None = None,
    ) -> None:
        self.voice = voice or settings.piper_voice
        self.binary_path = binary_path or settings.piper_binary_path
        self.chunk_size = max(2, chunk_size - (chunk_size % 2))
        self.target_sample_rate = target_sample_rate or settings.voice_sample_rate

    def _check_binary(self) -> None:
        if not shutil.which(self.binary_path):
            raise ProviderError(
                f"Piper binary '{self.binary_path}' not found on PATH. "
                "Download Piper from https://github.com/rhasspy/piper/releases."
            )

    def warm_up_sync(self) -> None:
        """Synchronously preload and cache the in-process PiperVoice model."""
        if self.binary_path != settings.piper_binary_path or _load_piper_voice_cls() is None:
            return
        onnx_path, config_path = _resolve_model_paths(self.voice)
        if onnx_path is None:
            return
        try:
            _get_cached_piper_voice(onnx_path, config_path)
        except Exception as exc:
            logger.debug("PiperTTS warm_up skipped: %s", exc)

    async def warm_up(self) -> None:
        """Preload the in-process PiperVoice model once to eliminate cold Turn-1 latency."""
        await asyncio.to_thread(self.warm_up_sync)

    def _emit_sliced_resampled(
        self,
        pcm: bytes,
        src_rate: int,
        ratecv_state: Any,
    ) -> tuple[list[bytes], Any]:
        resampled, next_state = resample_pcm16(pcm, src_rate, self.target_sample_rate, ratecv_state)
        if not resampled:
            return [], next_state
        slices = [
            resampled[offset : offset + self.chunk_size]
            for offset in range(0, len(resampled), self.chunk_size)
        ]
        return [s for s in slices if s], next_state

    async def _synthesize_in_process(
        self,
        clean_text: str,
        onnx_path: Path,
        config_path: Path | None,
    ) -> AsyncIterator[bytes]:
        voice_obj = await asyncio.to_thread(_get_cached_piper_voice, onnx_path, config_path)
        default_rate = getattr(getattr(voice_obj, "config", None), "sample_rate", None)
        fallback_rate = int(default_rate) if default_rate else _read_config_sample_rate(config_path)

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        stop_event = threading.Event()

        def _worker() -> None:
            ratecv_state: Any = None
            try:
                if hasattr(voice_obj, "synthesize"):
                    for chunk_obj in voice_obj.synthesize(clean_text):
                        if stop_event.is_set():
                            break
                        if isinstance(chunk_obj, (bytes, bytearray)):
                            raw_pcm = bytes(chunk_obj)
                            src_rate = fallback_rate
                        else:
                            raw_pcm = bytes(getattr(chunk_obj, "audio_int16_bytes", b""))
                            src_rate = int(getattr(chunk_obj, "sample_rate", fallback_rate) or fallback_rate)
                        if not raw_pcm:
                            continue
                        slices, ratecv_state = self._emit_sliced_resampled(raw_pcm, src_rate, ratecv_state)
                        for part in slices:
                            loop.call_soon_threadsafe(queue.put_nowait, ("chunk", part))
                elif hasattr(voice_obj, "synthesize_stream_raw"):
                    for raw_pcm in voice_obj.synthesize_stream_raw(clean_text):
                        if stop_event.is_set():
                            break
                        if not raw_pcm:
                            continue
                        slices, ratecv_state = self._emit_sliced_resampled(
                            bytes(raw_pcm), fallback_rate, ratecv_state
                        )
                        for part in slices:
                            loop.call_soon_threadsafe(queue.put_nowait, ("chunk", part))
                else:
                    raise ProviderError("Installed PiperVoice lacks synthesize method")
                loop.call_soon_threadsafe(queue.put_nowait, ("done", None))
            except Exception as exc:
                loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))

        worker_thread = threading.Thread(target=_worker, name="nova-piper-tts", daemon=True)
        worker_thread.start()
        try:
            while True:
                kind, payload = await queue.get()
                if kind == "chunk":
                    yield payload
                elif kind == "done":
                    break
                elif kind == "error":
                    raise ProviderError(f"In-process Piper TTS failed: {payload}") from payload
        finally:
            stop_event.set()

    async def synthesize(self, text: str) -> AsyncIterator[bytes]:
        clean_text = text.strip()
        if not clean_text:
            return

        # Prefer cached in-process PiperVoice when piper-tts package & .onnx model are available
        if self.binary_path == settings.piper_binary_path and _load_piper_voice_cls() is not None:
            onnx_path, config_path = _resolve_model_paths(self.voice)
            if onnx_path is not None:
                logger.debug("running cached in-process Piper TTS for text: %s", clean_text[:40])
                async for chunk in self._synthesize_in_process(clean_text, onnx_path, config_path):
                    yield chunk
                return

        self._check_binary()
        _, config_path = _resolve_model_paths(self.voice)
        src_rate = _read_config_sample_rate(config_path, default=22050)

        cmd = [
            self.binary_path,
            "--model",
            self.voice,
            "--output-raw",
        ]

        logger.debug("running Piper TTS subprocess for text: %s", clean_text[:40])
        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except Exception as exc:
            logger.exception("failed to spawn piper process")
            raise ProviderError(f"Failed to start Piper TTS: {exc}") from exc

        ratecv_state: Any = None
        try:
            if process.stdin:
                process.stdin.write(clean_text.encode("utf-8"))
                await process.stdin.drain()
                process.stdin.close()

            if process.stdout:
                pending = b""
                while True:
                    chunk = await process.stdout.read(self.chunk_size)
                    if not chunk:
                        break
                    combined = pending + chunk
                    usable_len = len(combined) - (len(combined) % 2)
                    pending = combined[usable_len:]
                    if usable_len <= 0:
                        continue
                    slices, ratecv_state = self._emit_sliced_resampled(
                        combined[:usable_len], src_rate, ratecv_state
                    )
                    for part in slices:
                        yield part

            await process.wait()
            if process.returncode != 0:
                stderr_output = ""
                if process.stderr:
                    stderr_output = (await process.stderr.read()).decode(errors="ignore")
                logger.warning("Piper exited with code %s: %s", process.returncode, stderr_output)
                raise ProviderError(f"Piper TTS synthesis failed: {stderr_output}")

        except asyncio.CancelledError:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            raise
        except ProviderError:
            raise
        except Exception as exc:
            logger.exception("unexpected error during Piper TTS streaming")
            raise ProviderError(f"TTS streaming error: {exc}") from exc
