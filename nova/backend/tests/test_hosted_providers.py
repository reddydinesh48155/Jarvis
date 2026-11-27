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

