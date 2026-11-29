"""Production readiness validator and startup sanity checks."""

from __future__ import annotations

import logging
import httpx
from app.core.config import Settings
from app.voice.providers.base import sanitize_httpx_error

logger = logging.getLogger("nova.core.validator")

KNOWN_INSECURE_SECRETS = {
    "test-secret-key-that-is-at-least-32-bytes-long",
    "secret",
    "changeme",
    "password",
    "default-secret-key-do-not-use-in-prod",
    "0123456789abcdef0123456789abcdef",
    "",
}

KNOWN_INSECURE_CSRF_SECRETS = {
    "secret",
    "changeme",
    "csrf-secret",
    "csrf-token",
    "test",
}

KNOWN_SHUTDOWN_MODELS = {
    "gemini-2.0-flash",
    "gemini-2.0-flash-001",
    "gemini-1.5-flash",
    "gemini-1.5-flash-001",
    "gemini-1.0-pro",
    "text-embedding-004",
}


def validate_production_config(settings: Settings) -> list[str]:
    """Validate settings against production security hardening requirements.

    Returns a list of violation error strings (empty if valid).
    """
    errors: list[str] = []

    # Embedding dimension constraint
    if settings.rag_embedding_dimension != 768:
        errors.append(
            f"RAG embedding dimension is {settings.rag_embedding_dimension}, but pgvector column requires 768."
        )

    # Only enforce strict production rules when in production environment
    if not settings.is_production:
        return errors

    # 1. JWT Secret Key
    if not settings.jwt_secret_key or len(settings.jwt_secret_key) < 32:
        errors.append("Production requires a JWT secret key with at least 32 characters.")
    elif settings.jwt_secret_key.lower() in KNOWN_INSECURE_SECRETS:
        errors.append("Production refuses to boot with known default/test JWT secret key.")

    # 2. CORS and Origin restrictions
    for origin in settings.cors_origins:
        if origin == "*":
            errors.append("Production refuses wildcard '*' in CORS allow_origins.")
        if "localhost" in origin.lower() or "127.0.0.1" in origin:
            errors.append(f"Production refuses localhost CORS origin: '{origin}'. Use your production domain.")
        if origin.startswith("http://"):
            errors.append(f"Production requires HTTPS for CORS origin: '{origin}'.")

    # 3. Secure Cookie flags
    if not settings.secure_cookies:
        errors.append("Production requires SECURE_COOKIES=true.")

    # 4. Database URL
    if "sqlite" in settings.database_url.lower():
        errors.append("Production refuses SQLite DATABASE_URL. PostgreSQL is required.")
    if "nova:nova@localhost" in settings.database_url.lower():
        errors.append("Production refuses default local credentials in DATABASE_URL.")

    # 5. CSRF Secret Key
    if not settings.csrf_secret_key:
        errors.append("Production requires CSRF_SECRET_KEY to be set (minimum 16 characters).")
    elif settings.csrf_secret_key.lower() in KNOWN_INSECURE_CSRF_SECRETS:
        errors.append("Production refuses CSRF_SECRET_KEY with known insecure values.")
    elif len(settings.csrf_secret_key) < 16:
        errors.append("Production requires CSRF_SECRET_KEY with at least 16 characters.")

    # 6. Password Hash Rounds
    if settings.password_hash_rounds < 12:
        errors.append("Production requires PASSWORD_HASH_ROUNDS of at least 12 for bcrypt security.")

    # 7. Required Provider Keys
    if "groq" in settings.parsed_llm_providers or "groq" in settings.parsed_stt_providers:
        if not settings.groq_api_key or "your_" in settings.groq_api_key:
            errors.append("Groq is selected in providers, but GROQ_API_KEY is missing or a placeholder.")

    if "gemini" in settings.parsed_llm_providers or "gemini" in settings.parsed_embedding_providers:
        if not settings.gemini_api_key or "your_" in settings.gemini_api_key:
            errors.append("Gemini is selected in providers, but GEMINI_API_KEY is missing or a placeholder.")

    if "deepgram" in settings.parsed_stt_providers or "deepgram" in settings.parsed_tts_providers:
        if not settings.deepgram_api_key or "your_" in settings.deepgram_api_key:
            errors.append("Deepgram is selected in providers, but DEEPGRAM_API_KEY is missing or a placeholder.")

    return errors


def enforce_startup_validation(settings: Settings) -> None:
    """Run validator on startup. Raises RuntimeError if production config is invalid."""
    errors = validate_production_config(settings)
    if errors:
        bullet_list = "\n - ".join(errors)
        error_msg = f"Fatal production configuration error(s):\n - {bullet_list}"
        logger.critical(error_msg)
        raise RuntimeError(error_msg)


async def validate_configured_models(settings: Settings) -> list[str]:
    """Validate configured model IDs against known shutdown models and provider APIs.

    Logs a clear WARNING for any stale, unknown, or shut down model ID.
    Returns a list of warning messages generated.
    """
    warnings: list[str] = []

    # 1. Check statically against known shut down / deprecated models
    configured_models = [
        ("Gemini LLM", settings.gemini_llm_model),
        ("Gemini Embeddings", settings.gemini_embedding_model),
        ("Groq LLM", settings.groq_llm_model),
        ("Groq STT", settings.groq_stt_model),
        ("Deepgram STT", settings.deepgram_stt_model),
        ("Deepgram TTS", settings.deepgram_tts_model),
    ]

    for label, model_id in configured_models:
        if model_id and model_id.lower() in KNOWN_SHUTDOWN_MODELS:
            msg = (
                f"[STALE/SHUTDOWN MODEL] {label} model '{model_id}' has been shut down or deprecated. "
                "Update your configuration or .env to an active model ID."
            )
            logger.warning(msg)
            warnings.append(msg)
        elif model_id and "preview" in model_id.lower():
            msg = (
                f"[PREVIEW MODEL] {label} model '{model_id}' is a preview release that may be "
                "retired or rate-limited without notice. Switch to a stable model ID."
            )
            logger.warning(msg)
            warnings.append(msg)

    # 2. If provider keys are configured, perform a lightweight check (timeout 3.0s)
    # Gemini check
    if settings.gemini_api_key and not settings.gemini_api_key.startswith("your_"):
        for model in (settings.gemini_llm_model, settings.gemini_embedding_model):
            if not model or model.lower() in KNOWN_SHUTDOWN_MODELS:
                continue
            try:
                async with httpx.AsyncClient(timeout=3.0) as client:
                    resp = await client.get(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{model}",
                        headers={"x-goog-api-key": settings.gemini_api_key},
                    )
                    if resp.status_code in {404, 400}:
                        msg = (
                            f"[UNKNOWN/DEPRECATED MODEL] Configured Gemini model '{model}' returned HTTP {resp.status_code}. "
                            "It may be deprecated or shut down."
                        )
                        logger.warning(msg)
                        warnings.append(msg)
            except Exception as exc:
                logger.debug(
                    "Failed online check for Gemini model %s: %s",
                    model,
                    sanitize_httpx_error(exc, settings.gemini_api_key),
                )

    # Groq check
    if settings.groq_api_key and not settings.groq_api_key.startswith("your_"):
        for model in (settings.groq_llm_model, settings.groq_stt_model):
            if not model:
                continue
            try:
                async with httpx.AsyncClient(timeout=3.0) as client:
                    resp = await client.get(
                        f"https://api.groq.com/openai/v1/models/{model}",
                        headers={"Authorization": f"Bearer {settings.groq_api_key}"},
                    )
                    if resp.status_code in {404, 400}:
                        msg = (
                            f"[UNKNOWN/DEPRECATED MODEL] Configured Groq model '{model}' returned HTTP {resp.status_code}. "
                            "It may be deprecated or unknown."
                        )
                        logger.warning(msg)
                        warnings.append(msg)
            except Exception as exc:
                logger.debug(
                    "Failed online check for Groq model %s: %s",
                    model,
                    sanitize_httpx_error(exc, settings.groq_api_key),
                )

    return warnings

