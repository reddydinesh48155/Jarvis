from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.admin import router as admin_router
from app.api.analytics import router as analytics_router
from app.api.auth import router as auth_router
from app.api.documents import router as documents_router
from app.api.desktop import router as desktop_router
from app.api.health import router as health_router
from app.api.memory import router as memory_router
from app.api.voice import router as voice_router
from app.core.config import settings
from app.core.logging import setup_logging
from app.core.sentry import init_sentry
from app.core.validator import enforce_startup_validation, validate_configured_models
from app.middleware.correlation import CorrelationIdMiddleware
from app.middleware.security import RateLimitMiddleware, SecureHeadersMiddleware

# Initialize structured logging and Sentry monitoring
setup_logging(json_format=settings.is_production)
init_sentry("nova-backend")


@asynccontextmanager
async def lifespan(app: FastAPI):
    enforce_startup_validation(settings)
    await validate_configured_models(settings)
    yield


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

# Security and correlation middleware (outermost first — order matters)
app.add_middleware(CorrelationIdMiddleware)
app.add_middleware(SecureHeadersMiddleware)
app.add_middleware(RateLimitMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Session-ID", "X-Conversation-ID", "X-CSRF-Token"],
    expose_headers=["X-Request-ID"],
    max_age=600,
)

app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(analytics_router)
app.include_router(documents_router)
app.include_router(desktop_router)
app.include_router(memory_router)
app.include_router(voice_router)
app.include_router(health_router)
