"""Mocked HTTP tests for Groq, Gemini, Deepgram adapters across success, 429, 500, timeout."""

from __future__ import annotations

import httpx
import pytest
import pytest_asyncio

from app.voice.providers.base import ChatMessage, ProviderError
from app.voice.providers.deepgram import DeepgramSTT, DeepgramTTS
from app.voice.providers.gemini import GeminiLLM
from app.voice.providers.groq import GroqLLM, GroqSTT
from app.rag.embeddings import GeminiEmbeddingProvider


@pytest.mark.asyncio
async def test_groq_llm_success(monkeypatch):
    async def mock_post(self, url, *args, **kwargs):
        assert "chat/completions" in str(url)
        return httpx.Response(
            status_code=200,
            json={"choices": [{"message": {"content": "Hello from Groq!"}}]},
            request=httpx.Request("POST", str(url)),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    provider = GroqLLM(api_key="gsk_test123", model="llama-3.3-70b-versatile")
    reply = await provider.generate_response([ChatMessage(role="user", content="Hi")])
    assert reply == "Hello from Groq!"


@pytest.mark.asyncio
async def test_groq_llm_rate_limit_429(monkeypatch):
    async def mock_post(self, url, *args, **kwargs):
        return httpx.Response(
            status_code=429,
            json={"error": "Rate limit reached"},
            request=httpx.Request("POST", str(url)),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    provider = GroqLLM(api_key="gsk_test123")
    with pytest.raises(ProviderError, match="429"):
        await provider.generate_response([ChatMessage(role="user", content="Hi")])


@pytest.mark.asyncio
async def test_groq_llm_server_error_500(monkeypatch):
    async def mock_post(self, url, *args, **kwargs):
        return httpx.Response(
            status_code=500,
            text="Internal Server Error",
            request=httpx.Request("POST", str(url)),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    provider = GroqLLM(api_key="gsk_test123")
    with pytest.raises(ProviderError, match="HTTP error 500"):
        await provider.generate_response([ChatMessage(role="user", content="Hi")])


@pytest.mark.asyncio
async def test_groq_stt_transcription(monkeypatch):
    async def mock_post(self, url, *args, **kwargs):
        assert "audio/transcriptions" in str(url)
        return httpx.Response(
            status_code=200,
            json={"text": "Recognized speech from Groq"},
            request=httpx.Request("POST", str(url)),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    provider = GroqSTT(api_key="gsk_test123")
    transcript = await provider.transcribe(b"\x00\x00" * 1600, sample_rate=16000)
    assert transcript == "Recognized speech from Groq"


@pytest.mark.asyncio
async def test_gemini_llm_success(monkeypatch):
    async def mock_post(self, url, *args, **kwargs):
        assert "generativelanguage.googleapis.com" in str(url)
        assert "key=" not in str(url)
        assert kwargs["headers"]["x-goog-api-key"] == "AIza_test_key"
        assert kwargs["headers"]["Content-Type"] == "application/json"
        return httpx.Response(
            status_code=200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [{"text": "Hello from Gemini!"}]
                        }
                    }
                ]
            },
            request=httpx.Request("POST", str(url)),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    provider = GeminiLLM(api_key="AIza_test_key", model="gemini-3.8-flash")
    reply = await provider.generate_response([ChatMessage(role="user", content="Hello")])
    assert reply == "Hello from Gemini!"


@pytest.mark.asyncio
async def test_gemini_embedding_provider_success(monkeypatch):
    async def mock_post(self, url, *args, **kwargs):
        assert "batchEmbedContents" in str(url)
        assert "key=" not in str(url)
        assert kwargs["headers"]["x-goog-api-key"] == "AIza_test_key"
        return httpx.Response(
            status_code=200,
            json={
                "embeddings": [
                    {"values": [0.1] * 768}
                ]
            },
            request=httpx.Request("POST", str(url)),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    provider = GeminiEmbeddingProvider(api_key="AIza_test_key", dimension=768)
    vectors = await provider.embed(["Test text for embedding"])
    assert len(vectors) == 1
    assert len(vectors[0]) == 768


@pytest.mark.asyncio
async def test_deepgram_stt_transcription(monkeypatch):
    async def mock_post(self, url, *args, **kwargs):
        assert "api.deepgram.com" in str(url)
        return httpx.Response(
            status_code=200,
            json={
                "results": {
                    "channels": [
                        {"alternatives": [{"transcript": "Deepgram transcript"}]}
                    ]
                }
            },
            request=httpx.Request("POST", str(url)),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    provider = DeepgramSTT(api_key="dg_test123")
    res = await provider.transcribe(b"\x00\x00" * 800)
    assert res == "Deepgram transcript"


def test_gemini_payload_sets_minimal_thinking_for_gemini_3():
    provider = GeminiLLM(api_key="AIza_test_key", model="gemini-3.5-flash-lite")
    payload = provider._format_payload([ChatMessage(role="user", content="Hi")])
    assert payload["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "MINIMAL"}


@pytest.mark.asyncio
async def test_gemini_stream_and_error_sanitization(monkeypatch):
    secret = "AIza_secret_never_leak"

    class _StreamCtx:
        def __init__(self, url: str, headers: dict[str, str]):
            self.url = url
            self.headers = headers
            self.status_code = 200

        async def __aenter__(self):
            assert "streamGenerateContent?alt=sse" in self.url
            assert "key=" not in self.url
            assert self.headers["x-goog-api-key"] == secret
            assert self.headers["Content-Type"] == "application/json"
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aiter_lines(self):
            yield 'data: {"candidates":[{"content":{"parts":[{"text":"Streamed"}]}}]}'

    def mock_stream(self, method, url, *args, **kwargs):
        return _StreamCtx(str(url), kwargs["headers"])

    monkeypatch.setattr(httpx.AsyncClient, "stream", mock_stream)
    provider = GeminiLLM(api_key=secret, model="gemini-3.5-flash-lite")
    chunks = [c async for c in provider.stream_response([ChatMessage(role="user", content="Hi")])]
    assert "".join(chunks) == "Streamed"

    async def mock_post_fail(self, url, *args, **kwargs):
        req = httpx.Request("POST", f"https://generativelanguage.googleapis.com/v1beta/test?key={secret}")
        raise httpx.ConnectError(f"Failed connecting to {req.url} with {secret}", request=req)

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post_fail)
    with pytest.raises(ProviderError) as exc_info:
        await provider.generate_response([ChatMessage(role="user", content="Hi")])
    assert secret not in str(exc_info.value)
    assert "https://" not in str(exc_info.value)

    emb = GeminiEmbeddingProvider(api_key=secret, dimension=768)
    with pytest.raises(RuntimeError) as emb_exc:
        await emb.embed(["hello"])
    assert secret not in str(emb_exc.value)
    assert "https://" not in str(emb_exc.value)


@pytest.mark.asyncio
async def test_deepgram_tts_requests_48khz_sample_rate(monkeypatch):
    captured_urls: list[str] = []
    secret = "dg_secret_never_leak"

    class _StreamCtx:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def aiter_bytes(self, chunk_size: int = 4096):
            yield b"\x01\x02\x03"
            yield b"\x04\x05\x06\x07\x08"

    def mock_stream(self, method, url, *args, **kwargs):
        captured_urls.append(str(url))
        return _StreamCtx()

    monkeypatch.setattr(httpx.AsyncClient, "stream", mock_stream)
    tts = DeepgramTTS(api_key=secret)
    audio = [c async for c in tts.synthesize("Hello")]
    assert audio == [b"\x01\x02", b"\x03\x04\x05\x06\x07\x08"]
    assert captured_urls and "sample_rate=48000" in captured_urls[0]
    assert "container=none" in captured_urls[0]

    def mock_stream_fail(self, method, url, *args, **kwargs):
        raise httpx.ConnectError(f"Connection to https://api.deepgram.com/v1/speak?token={secret} failed")

    monkeypatch.setattr(httpx.AsyncClient, "stream", mock_stream_fail)
    with pytest.raises(ProviderError) as exc_info:
        async for _ in tts.synthesize("Hello"):
            pass
    assert secret not in str(exc_info.value)
    assert "https://" not in str(exc_info.value)

    async def mock_stt_fail(self, url, *args, **kwargs):
        raise httpx.ConnectError(f"Bad URL https://api.deepgram.com/v1/listen key={secret}")

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_stt_fail)
    stt = DeepgramSTT(api_key=secret)
    with pytest.raises(ProviderError) as stt_exc:
        await stt.transcribe(b"\x00\x00" * 100)
    assert secret not in str(stt_exc.value)
    assert "https://" not in str(stt_exc.value)


@pytest.mark.asyncio
async def test_groq_stt_passes_language_and_zero_temperature(monkeypatch):
    captured_data: list[dict[str, str]] = []

    async def mock_post(self, url, *args, **kwargs):
        captured_data.append(dict(kwargs.get("data") or {}))
        return httpx.Response(
            status_code=200,
            json={"text": "Clean English transcription"},
            request=httpx.Request("POST", str(url)),
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    provider = GroqSTT(api_key="gsk_test123", language="en")
    transcript = await provider.transcribe(b"\x00\x00" * 800, sample_rate=16000)
    assert transcript == "Clean English transcription"
    assert captured_data[0]["language"] == "en"
    assert captured_data[0]["temperature"] == "0.0"

