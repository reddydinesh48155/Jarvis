from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "NOVA API"
    environment: str = "development"
    app_env: str = "development"
    database_url: str = "postgresql+asyncpg://nova:nova@localhost:5432/nova"
    supabase_url: str = ""
    supabase_key: str = ""
    jwt_secret_key: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=15, ge=1, le=1440)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=365)
    refresh_cookie_name: str = "refresh_token"
    secure_cookies: bool = False
    cookie_samesite: str = "lax"
    frontend_origin: str = "http://localhost:3000"
    livekit_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    livekit_agent_name: str = "nova-voice"
    livekit_token_ttl_seconds: int = Field(default=3600, ge=60, le=86400)

    # Hosted Providers & Models (Task 1)
    groq_api_key: str = ""
    groq_llm_model: str = "qwen/qwen3.8-27b"
    groq_stt_model: str = "whisper-large-v3-turbo"
    groq_stt_language: str = "en"

    gemini_api_key: str = ""
    gemini_llm_model: str = "gemini-3.5-flash-lite"
    gemini_embedding_model: str = "gemini-embedding-2"

    deepgram_api_key: str = ""
    deepgram_stt_model: str = "nova-3"
    deepgram_tts_model: str = "aura-asteria-en"

    # Provider Chains & Selection (Task 2)
    llm_providers: str = "groq,gemini,ollama"
    stt_providers: str = "groq,deepgram,whisper"
    tts_providers: str = "piper,deepgram"
    embedding_providers: str = "gemini,ollama,hash"
    provider_timeout_seconds: float = Field(default=30.0, ge=1.0, le=300.0)
    circuit_breaker_failure_threshold: int = Field(default=3, ge=1, le=20)
    circuit_breaker_recovery_seconds: float = Field(default=30.0, ge=5.0, le=3600.0)

    # Demo Usage Caps & Session Guards (Task 4)
    daily_voice_seconds_per_user: int = Field(default=600, ge=0)
    daily_llm_turns_per_user: int = Field(default=50, ge=0)
    daily_tokens_per_user: int = Field(default=100_000, ge=0)
    daily_global_voice_seconds: int = Field(default=7200, ge=0)
    daily_global_llm_turns: int = Field(default=500, ge=0)
    daily_global_tokens: int = Field(default=1_000_000, ge=0)
    livekit_idle_timeout_seconds: int = Field(default=300, ge=30, le=7200)
    livekit_max_session_seconds: int = Field(default=1800, ge=60, le=28800)

    # Registration & Production Safety (Task 5)
    registration_mode: str = "open"  # open, invite, closed
    account_lockout_max_attempts: int = Field(default=5, ge=1, le=50)
    account_lockout_duration_minutes: int = Field(default=15, ge=1, le=1440)
    csrf_secret_key: str = ""
    password_hash_rounds: int = Field(default=12, ge=12, le=31)
    redis_url: str = ""

    # Observability (Task 6)
    sentry_dsn: str = ""
    sentry_traces_sample_rate: float = Field(default=0.1, ge=0.0, le=1.0)
    sentry_environment: str = ""

    # Voice pipeline & agent settings (Part 3 & 4)
    whisper_model_size: str = "base.en"
    whisper_device: str = "cpu"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1"
    ollama_timeout_seconds: float = 90.0
    piper_voice: str = "en_US-lessac-medium"
    piper_binary_path: str = "piper"
    voice_sample_rate: int = 48000

    # Tool & MCP Settings (Part 5)
    allowed_tools_dir: str = "storage"
    reports_dir: str = "storage/reports"
    tool_default_timeout_seconds: float = 10.0

    # Enterprise RAG settings (Part 6). 768 matches Ollama's nomic-embed-text.
    rag_embedding_provider: str = "ollama"
    rag_embedding_model: str = "nomic-embed-text"
    rag_embedding_dimension: int = Field(default=768, ge=16, le=4096)
    rag_embedding_timeout_seconds: float = Field(default=30.0, ge=1.0, le=300.0)
    rag_chunk_size: int = Field(default=900, ge=200, le=4000)
    rag_chunk_overlap: int = Field(default=120, ge=0, le=1000)
    rag_max_file_size_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=100 * 1024 * 1024)
    rag_min_relevance: float = Field(default=0.20, ge=0.0, le=1.0)
    rag_candidate_limit: int = Field(default=200, ge=10, le=2000)

    # Memory System (Part 7)
    memory_fact_detection_enabled: bool = True
    memory_max_long_term_per_user: int = Field(default=500, ge=10, le=5000)
    memory_relevance_threshold: float = Field(default=0.30, ge=0.0, le=1.0)

    # Security & Hardening (Part 8)
    rate_limit_auth_per_minute: int = Field(default=10, ge=1, le=100)
    rate_limit_api_per_minute: int = Field(default=60, ge=1, le=600)
    tool_confirmation_timeout_seconds: int = Field(default=30, ge=5, le=120)
    admin_emails: str = ""  # comma-separated list of emails auto-promoted to admin

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.frontend_origin.split(",") if origin.strip()]

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production" or self.app_env.lower() == "production"

    @property
    def parsed_llm_providers(self) -> list[str]:
        return [p.strip().lower() for p in self.llm_providers.split(",") if p.strip()]

    @property
    def parsed_stt_providers(self) -> list[str]:
        return [p.strip().lower() for p in self.stt_providers.split(",") if p.strip()]

    @property
    def parsed_tts_providers(self) -> list[str]:
        return [p.strip().lower() for p in self.tts_providers.split(",") if p.strip()]

    @property
    def parsed_embedding_providers(self) -> list[str]:
        return [p.strip().lower() for p in self.embedding_providers.split(",") if p.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
