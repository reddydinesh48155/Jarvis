"""Manual smoke test script measuring live latency for each configured hosted provider.

Usage:
  python nova/scripts/provider_smoke.py
"""

from __future__ import annotations

import asyncio
import io
import os
import sys
import time
import wave
from pathlib import Path

# Ensure backend app is on sys.path
nova_root = Path(__file__).resolve().parent.parent
backend_path = nova_root / "backend"
if str(backend_path) not in sys.path:
    sys.path.insert(0, str(backend_path))

# Load nova/.env if exists
env_path = nova_root / ".env"
if env_path.exists():
    try:
        from dotenv import load_dotenv
        load_dotenv(env_path, override=True)
    except ImportError:
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                val = v.strip().strip("'\"")
                os.environ.setdefault(k.strip(), val)

os.environ.setdefault("JWT_SECRET_KEY", "temporary-smoke-test-secret-key-32-chars-long")

from app.core.config import settings
from app.voice.providers.base import ChatMessage


def make_silent_wav(duration_s: float = 0.5, sample_rate: int = 16000) -> bytes:
    """Generate a tiny 16-bit mono PCM WAV buffer for STT smoke testing."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        num_frames = int(duration_s * sample_rate)
        wf.writeframes(b"\x00\x00" * num_frames)
    return buf.getvalue()


async def smoke_groq_llm() -> None:
    if not settings.groq_api_key or settings.groq_api_key.startswith("your_"):
        print("[-] Groq LLM: SKIPPED (GROQ_API_KEY not configured)")
        return
    from app.voice.providers.groq import GroqLLM

    provider = GroqLLM()
    start = time.perf_counter()
    ttft_ms: float | None = None
    chunks: list[str] = []
    try:
        async for tok in provider.stream_response([ChatMessage(role="user", content="Ping")]):
            if ttft_ms is None and tok:
                ttft_ms = (time.perf_counter() - start) * 1000.0
            chunks.append(tok)
        ms = (time.perf_counter() - start) * 1000.0
        reply = "".join(chunks).strip()
        print(f"[+] Groq LLM ({provider.model}): PASS (ttft={ttft_ms or ms:.1f}ms, total={ms:.1f}ms) -> {reply[:40]}...")
    except Exception as exc:
        ms = (time.perf_counter() - start) * 1000.0
        print(f"[!] Groq LLM FAIL ({ms:.1f}ms): {exc}")


async def smoke_groq_stt() -> None:
    if not settings.groq_api_key or settings.groq_api_key.startswith("your_"):
        print("[-] Groq STT: SKIPPED (GROQ_API_KEY not configured)")
        return
    from app.voice.providers.groq import GroqSTT

    provider = GroqSTT()
    wav_bytes = make_silent_wav()
    start = time.perf_counter()
    try:
        text = await provider.transcribe(wav_bytes)
        ms = (time.perf_counter() - start) * 1000.0
        print(f"[+] Groq STT ({provider.model}): PASS ({ms:.1f}ms) -> '{text}'")
    except Exception as exc:
        ms = (time.perf_counter() - start) * 1000.0
        print(f"[!] Groq STT FAIL ({ms:.1f}ms): {exc}")


async def smoke_gemini_llm() -> None:
    if not settings.gemini_api_key or settings.gemini_api_key.startswith("your_"):
        print("[-] Gemini LLM: SKIPPED (GEMINI_API_KEY not configured)")
        return
    from app.voice.providers.gemini import GeminiLLM

    provider = GeminiLLM()
    start = time.perf_counter()
    ttft_ms: float | None = None
    chunks: list[str] = []
    try:
        async for tok in provider.stream_response([ChatMessage(role="user", content="Ping")]):
            if ttft_ms is None and tok:
                ttft_ms = (time.perf_counter() - start) * 1000.0
            chunks.append(tok)
        ms = (time.perf_counter() - start) * 1000.0
        reply = "".join(chunks).strip()
        print(f"[+] Gemini LLM ({provider.model}): PASS (ttft={ttft_ms or ms:.1f}ms, total={ms:.1f}ms) -> {reply[:40]}...")
    except Exception as exc:
        ms = (time.perf_counter() - start) * 1000.0
        print(f"[!] Gemini LLM FAIL ({ms:.1f}ms): {exc}")


async def smoke_gemini_embeddings() -> None:
    if not settings.gemini_api_key or settings.gemini_api_key.startswith("your_"):
        print("[-] Gemini Embeddings: SKIPPED (GEMINI_API_KEY not configured)")
        return
    from app.rag.embeddings import GeminiEmbeddingProvider

    provider = GeminiEmbeddingProvider()
    start = time.perf_counter()
    try:
        vectors = await provider.embed(["Nova voice assistant system test"])
        ms = (time.perf_counter() - start) * 1000.0
        dim = len(vectors[0]) if vectors else 0
        print(f"[+] Gemini Embedding ({provider.model}): PASS ({ms:.1f}ms) -> dimension {dim}")
    except Exception as exc:
        ms = (time.perf_counter() - start) * 1000.0
        print(f"[!] Gemini Embedding FAIL ({ms:.1f}ms): {exc}")


async def smoke_deepgram() -> None:
    if not settings.deepgram_api_key or settings.deepgram_api_key.startswith("your_"):
        print("[-] Deepgram STT/TTS: SKIPPED (DEEPGRAM_API_KEY not configured)")
        return
    from app.voice.providers.deepgram import DeepgramSTT, DeepgramTTS

    stt = DeepgramSTT()
    wav_bytes = make_silent_wav()
    start = time.perf_counter()
    try:
        res = await stt.transcribe(wav_bytes)
        ms = (time.perf_counter() - start) * 1000.0
        print(f"[+] Deepgram STT ({stt.model}): PASS ({ms:.1f}ms)")
    except Exception as exc:
        ms = (time.perf_counter() - start) * 1000.0
        print(f"[!] Deepgram STT FAIL ({ms:.1f}ms): {exc}")

    tts = DeepgramTTS()
    start = time.perf_counter()
    try:
        audio_chunks = []
        async for chunk in tts.synthesize("System online."):
            audio_chunks.append(chunk)
        ms = (time.perf_counter() - start) * 1000.0
        total_bytes = sum(len(c) for c in audio_chunks)
        print(f"[+] Deepgram TTS ({tts.model}): PASS ({ms:.1f}ms) -> {total_bytes} bytes")
    except Exception as exc:
        ms = (time.perf_counter() - start) * 1000.0
        print(f"[!] Deepgram TTS FAIL ({ms:.1f}ms): {exc}")


async def smoke_piper_tts() -> None:
    import shutil
    if not shutil.which(settings.piper_binary_path):
        print("[-] Piper TTS: SKIPPED (binary not on PATH)")
        return
    from app.voice.providers.piper import PiperTTS

    tts = PiperTTS()
    start = time.perf_counter()
    try:
        chunks = []
        async for chunk in tts.synthesize("System check complete."):
            chunks.append(chunk)
        ms = (time.perf_counter() - start) * 1000.0
        total_bytes = sum(len(c) for c in chunks)
        print(f"[+] Piper TTS: PASS ({ms:.1f}ms) -> {total_bytes} bytes")
    except Exception as exc:
        ms = (time.perf_counter() - start) * 1000.0
        print(f"[!] Piper TTS FAIL ({ms:.1f}ms): {exc}")


async def main() -> None:
    print("\n=======================================================")
    print("        NOVA Live Hosted Provider Smoke Test           ")
    print("=======================================================\n")
    print(f"Configured LLM providers: {settings.parsed_llm_providers}")
    print(f"Configured STT providers: {settings.parsed_stt_providers}")
    print(f"Configured TTS providers: {settings.parsed_tts_providers}")
    print(f"Configured Embedding providers: {settings.parsed_embedding_providers}\n")

    await smoke_groq_llm()
    await smoke_groq_stt()
    await smoke_gemini_llm()
    await smoke_gemini_embeddings()
    await smoke_deepgram()
    await smoke_piper_tts()
    print("\nSmoke test run completed.\n")


if __name__ == "__main__":
    asyncio.run(main())
