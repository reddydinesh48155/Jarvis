# NOVA — Autonomous AI Voice Assistant

NOVA is a full-stack, privacy-first AI voice assistant with real-time voice
interaction, multi-agent reasoning, enterprise RAG, persistent memory,
human-in-the-loop safety, and production observability.

## Architecture Overview

```
┌─────────────┐     WebSocket/HTTP      ┌──────────────────┐
│   Next.js   │ ◄──────────────────────► │   FastAPI API    │
│  Frontend   │       REST + CORS       │    (Backend)     │
│  :3000      │                         │    :8000         │
└──────┬──────┘                         └──────┬───────────┘
       │ LiveKit Client SDK                    │
       │                                       │
       ▼                                       ▼
┌─────────────┐                         ┌──────────────────┐
│  LiveKit    │ ◄─── Agent Protocol ──► │  Voice Agent     │
│  Cloud      │     (audio stream)      │  Worker          │
└─────────────┘                         └──────┬───────────┘
                                               │
                              ┌────────────────┼────────────────┐
                              ▼                ▼                ▼
                        ┌──────────┐    ┌──────────┐    ┌──────────┐
                        │ STT      │    │ LLM      │    │ TTS      │
                        │ Whisper  │    │ Ollama   │    │ Piper    │
                        └──────────┘    └──────────┘    └──────────┘
                                               │
                              ┌────────────────┼────────────────┐
                              ▼                ▼                ▼
                        ┌──────────┐    ┌──────────┐    ┌──────────┐
                        │ Agent    │    │ Tools &  │    │ RAG &    │
                        │ Router   │    │ MCP      │    │ Memory   │
                        └──────────┘    └──────────┘    └──────────┘
                                                               │
                                                        ┌──────┴──────┐
                                                        │  PostgreSQL │
                                                        │  + pgvector │
                                                        │  + Redis    │
                                                        └─────────────┘
```

### Implemented Parts (1–10)

| Part | Feature | Key Modules |
|------|---------|-------------|
| 1 | Auth & Foundation | JWT, bcrypt, refresh cookies, Alembic, RBAC |
| 2 | LiveKit Voice Transport | WebSocket rooms, audio streaming, reconnection |
| 3 | STT / LLM / TTS Pipeline | Whisper, Ollama, Piper with mock fallbacks |
| 4 | Multi-Agent System | Agent router, specialized agents, interruption |
| 5 | Tools & MCP | Tool registry, MCP adapter, file/web/report tools |
| 6 | Enterprise RAG | Document upload, chunking, pgvector embeddings |
| 7 | Persistent Memory | Short-term session + long-term vector memory |
| 8 | Security & HITL | Rate limiting, RBAC, audit logging, confirmation |
| 9 | Observability | Analytics dashboard, turn metrics, structured logging |
| 10 | Docker, CI/CD & Deployment | Multi-stage Dockerfiles, Compose, GitHub Actions |
| JARVIS | Desktop Automation | LiveKit RPC, double allow-list, desktop companion daemon |

---

## JARVIS Mode — Desktop Automation

JARVIS Mode bridges NOVA's cloud/server voice agent with the user's local operating system using low-latency **LiveKit RPC**, allowing voice-activated desktop tasks (launching applications, searching the web, opening approved sites) with zero arbitrary command execution.

### Architecture

```
┌─────────────────┐           LiveKit Cloud Room             ┌──────────────────┐
│  User (Browser) │ ◄──────────────────────────────────────► │  Voice Agent     │
│  :3000/voice    │        Data: nova.voice.events           │  Worker          │
└─────────────────┘                                          └────────┬─────────┘
                                                                      │ LiveKit RPC
                                                                      │ (desktop_action)
                                                             ┌────────▼─────────┐
                                                             │ JARVIS Companion │
                                                             │ (Local Host PC)  │
                                                             └────────┬─────────┘
                                                                      │ Subprocess / Browser
                                                             ┌────────▼─────────┐
                                                             │ Native Desktop   │
                                                             │ (Notepad, Code)  │
                                                             └──────────────────┘
```

### Key Capabilities
- **Real-Time Presence**: The voice workspace displays a live companion status badge (`Online` / `Offline`, version, OS) driven by LiveKit participant attributes without polling.
- **Fast-Path Command Routing**: Pre-parsed regex fast-path routes allow-listed actions in `<5ms` before hitting the LLM router, RAG retriever, or memory layers.
- **Safe Browser Fallback**: When the companion is offline, requests to open websites generate safe, clickable link cards with `rel="noopener noreferrer"`.
- **Wake Word (Optional, Default Off)**: Spoken commands require the wake word (e.g., *"jarvis"*); utterances without the wake word are ignored with a subtle UI notice. Typed commands automatically bypass wake word filtering.
- **Human-in-the-Loop (HITL)**: Non-allow-listed destinations (e.g. `github.com`) require explicit user confirmation before opening.

### Security Model
1. **Double Independent Allow-Lists**: Both the backend (`backend/app/desktop/allowlist.json`) and the desktop companion (`desktop-companion/allowlist.json`) independently enforce strict allow-lists. The companion rejects any unknown application or host.
2. **Caller-Kind Authorization**: The companion only executes RPC calls originating from authorized agents (`rtc.ParticipantKind.PARTICIPANT_KIND_AGENT` or verified `nova.agent.name` attribute).
3. **Server-Side Kill Switch**: The per-user toggle `Enable desktop actions` is enforced server-side in both the fast-path parser and tool execution layers; when disabled, actions are rejected and audited.
4. **Scheme Isolation**: Only `https://` is permitted. Dangerous URI schemes (`file://`, `javascript:`, `data:`, `search:`) are strictly blocked.
5. **Rate Limiting**: Capped at 10 desktop actions per minute per user.
6. **Zero Credential Storage**: Passwords and tokens are never logged or stored to disk.

### Companion Setup & Execution

#### Option A: Run via Batch Script (Windows)
```cmd
cd desktop-companion
run_companion.bat
```

#### Option B: Run via Python CLI
```bash
cd desktop-companion
python -m venv .venv

# On Windows:
.\.venv\Scripts\Activate.ps1
# On Linux/macOS:
source .venv/bin/activate

pip install -e .
jarvis-companion --api-url http://localhost:8000
```

When prompted, enter your account email and password. The companion will fetch an ephemeral token and connect to your LiveKit room.

### 6-Command Demo Script

Try these voice or typed commands in the Voice Workspace:
1. `open notepad` ➔ Opens Windows Notepad; companion confirms `Opened Notepad.`
2. `open vs code` ➔ Launches Visual Studio Code via `code`.
3. `open youtube` ➔ Opens `https://www.youtube.com` in your default browser.
4. `search google for livekit agents` ➔ Opens Google search results.
5. `open github.com` ➔ Triggers HITL confirmation dialog; click **Approve** to open.
6. `open file:///C:/Windows/System32/cmd.exe` ➔ Rejected by security validation (unsafe scheme).

---

## Local Development Setup

### Prerequisites

- **Docker Desktop** with Compose v2
- Ports `3000`, `5432`, `6379`, and `8000` available
- A **LiveKit Cloud** project (WebSocket URL, API key, API secret)
- **Ollama** running locally (for LLM + embeddings): `ollama pull llama3.1 && ollama pull nomic-embed-text`

### Quick Start with Docker Compose

**Local AI stack (Ollama + Whisper + Piper):**

```powershell
# From the nova/ directory:
Copy-Item .env.example .env
# Edit .env — fill in LiveKit credentials, change default passwords, and add CSRF_SECRET_KEY (>=16 chars)
docker compose up --build
```

**Hosted AI stack (Groq + Gemini + Piper, no Ollama/Whisper required):**

```powershell
# From the nova/ directory:
Copy-Item .env.hosted.example .env
# Edit .env — fill in GROQ_API_KEY, GEMINI_API_KEY, LiveKit credentials, and secrets
docker compose -f docker-compose.hosted.yml up --build
```

| Service | URL |
|---------|-----|
| Frontend | http://localhost:3000 |
| Backend API | http://localhost:8000 |
| API Docs | http://localhost:8000/docs |
| Health Check | http://localhost:8000/health |
| Readiness Probe | http://localhost:8000/health/ready |

The backend container automatically runs `alembic upgrade head` before starting.
PostgreSQL data is persisted in the `postgres_data` (or `postgres_hosted_data`) Docker volume.

### Run Without Docker

**Backend:**

```powershell
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"

# Start PostgreSQL separately, then:
Copy-Item ..\.env.example .env
# Edit .env: change postgres hostname to localhost and set CSRF_SECRET_KEY (>=16 chars)
alembic upgrade head
uvicorn app.main:app --reload
```

**Voice Agent Worker** (separate terminal):

```powershell
python -m app.voice.worker start
```

**Frontend:**

```powershell
cd frontend
npm ci
npm run dev
```

**Run Tests:**

```powershell
# Backend suite
cd backend
python -m pytest -v   # 237 tests, uses in-memory SQLite

# Desktop companion suite
cd ..\desktop-companion
python -m pytest -v   # 14 tests
```

---

## Required Environment Variables

See [`.env.example`](.env.example) (local Ollama/Whisper) and [`.env.hosted.example`](.env.hosted.example) (hosted Groq/Gemini) for complete templates. Variables match [`backend/app/core/config.py`](backend/app/core/config.py) and the Next.js frontend proxy/observability configuration:

### Core, Security & Frontend Proxy

| Variable | Description | Required / Default |
|----------|-------------|--------------------|
| `POSTGRES_DB` | PostgreSQL database name | ✓ (`nova` in hosted compose) |
| `POSTGRES_USER` | PostgreSQL username | ✓ (`nova` in hosted compose) |
| `POSTGRES_PASSWORD` | PostgreSQL password | ✓ (`nova` in hosted compose) |
| `DATABASE_URL` | SQLAlchemy async connection string | ✓ |
| `REDIS_URL` | Redis URL for distributed rate limiting (in-memory fallback if unset) | optional (`redis://redis:6379/0` in hosted compose) |
| `JWT_SECRET_KEY` | ≥32 char random secret for JWT signing | ✓ |
| `CSRF_SECRET_KEY` | ≥16 char secret for CSRF validation (optional in dev; enforced in production validator) | `""` (required in production) |
| `PASSWORD_HASH_ROUNDS` | Bcrypt cost factor (min `12`) | `12` |
| `SECURE_COOKIES` | Mark refresh & CSRF cookies `Secure` (set `true` behind HTTPS) | `false` |
| `COOKIE_SAMESITE` | Cookie `SameSite` policy | `lax` |
| `ENVIRONMENT` / `APP_ENV` | Runtime environment (`development` or `production`) | `development` |
| `FRONTEND_ORIGIN` | Comma-separated allowed CORS origins for backend | `http://localhost:3000` |
| `BACKEND_INTERNAL_URL` | Backend URL used server-side by Next.js `/api/backend/*` proxy (`BACKEND_URL` fallback) | `http://backend:8000` (route handler) / `http://localhost:8000` (`next.config.mjs`) |
| `NEXT_PUBLIC_API_URL` | Legacy Compose variable; browser requests now use same-origin `/api/backend` | `http://localhost:8000` |
| `REGISTRATION_MODE` | User signup policy (`open`, `invite`, or `closed`) | `open` |
| `ACCOUNT_LOCKOUT_MAX_ATTEMPTS` | Failed logins before temporary lockout | `5` |
| `ACCOUNT_LOCKOUT_DURATION_MINUTES` | Temporary account lockout duration in minutes | `15` |
| `RATE_LIMIT_AUTH_PER_MINUTE` | Auth endpoint per-IP limit per minute | `10` |
| `RATE_LIMIT_API_PER_MINUTE` | General API per-IP limit per minute | `60` |
| `ADMIN_EMAILS` | Comma-separated emails auto-promoted to `admin` on registration (non-prod / bootstrap) | `""` |

### LiveKit, AI Providers & Usage Caps

| Variable | Description | Default / Profile |
|----------|-------------|-------------------|
| `LIVEKIT_URL` | LiveKit Cloud WebSocket URL | ✓ |
| `LIVEKIT_API_KEY` | LiveKit Cloud API key | ✓ |
| `LIVEKIT_API_SECRET` | LiveKit Cloud API secret | ✓ |
| `LIVEKIT_AGENT_NAME` | LiveKit agent dispatch name | `nova-voice` |
| `LIVEKIT_IDLE_TIMEOUT_SECONDS` | Idle room disconnect timeout in seconds | `300` |
| `LIVEKIT_MAX_SESSION_SECONDS` | Max LiveKit session length in seconds | `1800` |
| `OLLAMA_BASE_URL` | Local Ollama server URL | `http://localhost:11434` (`http://host.docker.internal:11434` in Compose) |
| `OLLAMA_MODEL` | Local Ollama LLM model name | `llama3.1` |
| `WHISPER_MODEL_SIZE` / `WHISPER_DEVICE` | Local Whisper STT model & device | `base.en` / `cpu` |
| `PIPER_VOICE` / `PIPER_BINARY_PATH` | Piper TTS voice & executable | `en_US-lessac-medium` / `piper` |
| `GROQ_API_KEY` | Groq API key for hosted LLM & Whisper STT | optional (required if `groq` in chains) |
| `GROQ_LLM_MODEL` / `GROQ_STT_MODEL` | Groq LLM & STT model IDs | `qwen/qwen3.8-27b` / `whisper-large-v3-turbo` |
| `GEMINI_API_KEY` | Google Gemini API key for fallback LLM & embeddings | optional (required if `gemini` in chains) |
| `GEMINI_LLM_MODEL` / `GEMINI_EMBEDDING_MODEL` | Gemini LLM & embedding model IDs | `gemini-3-flash-preview` / `gemini-embedding-2` |
| `DEEPGRAM_API_KEY` | Deepgram API key for optional STT & TTS | optional |
| `DEEPGRAM_STT_MODEL` / `DEEPGRAM_TTS_MODEL` | Deepgram STT & Aura TTS models | `nova-3` / `aura-asteria-en` |
| `LLM_PROVIDERS` / `STT_PROVIDERS` / `TTS_PROVIDERS` / `EMBEDDING_PROVIDERS` | Comma-separated provider failover priority | `groq,gemini,ollama` / `groq,deepgram,whisper` / `piper,deepgram` / `gemini,ollama,hash` |
| `RAG_EMBEDDING_PROVIDER` / `RAG_EMBEDDING_MODEL` / `RAG_EMBEDDING_DIMENSION` | Active RAG embedding settings (`768` matches `Vector(768)`) | `ollama` / `nomic-embed-text` (`gemini` / `gemini-embedding-2` in hosted) / `768` |
| `DAILY_VOICE_SECONDS_PER_USER` / `DAILY_LLM_TURNS_PER_USER` / `DAILY_TOKENS_PER_USER` | Per-user daily usage caps (admins exempt) | `600` / `50` / `100000` |
| `DAILY_GLOBAL_VOICE_SECONDS` / `DAILY_GLOBAL_LLM_TURNS` / `DAILY_GLOBAL_TOKENS` | Global daily usage caps across all users | `7200` / `500` / `1000000` |

### Observability & Optional Integrations

| Variable | Description | Default |
|----------|-------------|---------|
| `SENTRY_DSN` | Backend, voice-agent, and Next.js server/edge Sentry DSN | `""` (disabled) |
| `SENTRY_TRACES_SAMPLE_RATE` | Backend Sentry trace sample rate | `0.1` |
| `NEXT_PUBLIC_SENTRY_DSN` | Browser-side Sentry DSN for Next.js client (`NEXT_PUBLIC_ENVIRONMENT` optional) | `""` (disabled) |
| `SUPABASE_URL` / `SUPABASE_KEY` | Optional backend Supabase config (`NEXT_PUBLIC_SUPABASE_URL` / `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` in frontend `/todos`) | `""` |

---

## CI/CD Overview

GitHub Actions workflow (`.github/workflows/ci.yml`) runs on every push and PR:

```
push/PR → Backend Lint (ruff + pyright) ─┐
                                          ├→ Backend Tests (237+) ──┐
push/PR → Frontend Lint (tsc + build) ────┼→ Companion Tests (14) ──┼→ Security Scan → Docker Build → Deploy (main only)
                                          └─────────────────────────┘
```

### Jobs

1. **Backend Lint & Type Check** — `ruff check`, `ruff format --check`, `pyright`
2. **Frontend Lint & Type Check** — `npx tsc --noEmit`, `npm run build`
3. **Desktop Companion Tests** — `pytest -v tests/` across Ubuntu and Windows
4. **Backend Tests** — `pytest -v` (237 tests against in-memory SQLite)
5. **Security Scan** — `pip-audit`, `npm audit`, `gitleaks` secret scanning
6. **Docker Build** — Builds all three images (backend, agent worker, frontend)
7. **Deploy** — Gated to `main` branch merges only; deploys agent worker to LiveKit Cloud

---

## LiveKit Cloud Deployment

### Prerequisites

1. Install the **LiveKit CLI** (`lk`):
   ```bash
   # macOS/Linux
   curl -sSL https://get.livekit.io/cli | bash

   # Windows (via npm)
   npm i -g @livekit/cli
   ```

2. Authenticate with your LiveKit Cloud project:
   ```bash
   lk cloud auth
   ```

3. Set your project credentials:
   ```bash
   export LIVEKIT_URL=wss://your-project.livekit.cloud
   export LIVEKIT_API_KEY=your-api-key
   export LIVEKIT_API_SECRET=your-api-secret
   ```

### Deploy the Agent Worker

```bash
# From the nova/ directory:
lk cloud deploy \
  --agent-name nova-voice \
  --dockerfile backend/Dockerfile.agent \
  ./backend
```

### Configure Environment Variables in LiveKit Cloud

In the LiveKit Cloud dashboard, set the following environment variables for
your deployed agent:

- `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`
- `DATABASE_URL` (pointing to your production PostgreSQL + pgvector)
- `JWT_SECRET_KEY`
- `OLLAMA_BASE_URL`, `OLLAMA_MODEL` (or use a cloud LLM endpoint)
- RAG and memory settings as needed

### Assumptions & TODOs for Production

- A production PostgreSQL instance with pgvector must be provisioned and
  accessible from LiveKit Cloud's network.
- An LLM provider accessible over the network (Ollama on a VM, or switch
  to a cloud API like OpenAI/Anthropic).
- TLS certificates and `SECURE_COOKIES=true` for HTTPS.
- A real domain with DNS pointing to the frontend deployment.
- Redis instance for production session/rate-limit state.
- Secret management via LiveKit Cloud environment or a vault service.

---

## Project Structure

```
nova/
├── .env.example              # Local AI environment template
├── .env.hosted.example       # Hosted AI provider environment template
├── .gitignore
├── docker-compose.yml        # Full local dev stack (Ollama + Whisper)
├── docker-compose.hosted.yml # Hosted AI stack (Groq + Gemini + Piper)
├── README.md                 # This file
├── .github/workflows/
│   └── ci.yml                # GitHub Actions CI/CD pipeline
├── backend/
│   ├── Dockerfile            # Multi-stage production image
│   ├── Dockerfile.agent      # LiveKit agent worker image (with Piper TTS)
│   ├── pyproject.toml        # Python dependencies
│   ├── alembic.ini           # Alembic config
│   ├── alembic/              # Database migrations (0001–0008)
│   ├── app/
│   │   ├── main.py           # FastAPI application
│   │   ├── cli.py            # Management CLI (create-admin, reindex)
│   │   ├── core/             # Config, logging, security, Sentry, validator
│   │   ├── db/               # SQLAlchemy models, session
│   │   ├── api/              # REST routers (auth, voice, docs, memory, desktop, admin, analytics, health)
│   │   ├── services/         # Business logic (auth, voice, metrics, usage_guard)
│   │   ├── middleware/       # CORS, Redis/in-memory rate limiting, correlation IDs, sanitization
│   │   ├── agents/           # Multi-agent system (router, registry, specialized)
│   │   ├── tools/            # Tool registry + builtins (file, web, report, RAG, desktop)
│   │   ├── mcp/              # Model Context Protocol adapter
│   │   ├── rag/              # Document processing, embeddings, retrieval
│   │   ├── voice/            # Pipeline, providers (Groq, Gemini, Deepgram, Ollama, Whisper, Piper), worker
│   │   └── integrations/     # Supabase client
│   └── tests/                # 237 pytest tests
├── desktop-companion/        # Local JARVIS desktop companion & 14 tests
├── scripts/
│   └── provider_smoke.py     # Live hosted provider latency smoke test
├── frontend/
│   ├── Dockerfile            # Multi-stage production image (standalone)
│   ├── package.json
│   ├── next.config.mjs       # output: standalone, Sentry, /api/backend rewrite
│   ├── sentry.*.config.ts    # Client/server/edge Sentry configs with secret scrubbing
│   ├── app/                  # Next.js App Router pages
│   │   ├── page.tsx          # Public landing page + authenticated dashboard
│   │   ├── login/            # Sign-in page
│   │   ├── register/         # Registration page
│   │   ├── voice/            # Voice workspace (LiveKit client)
│   │   ├── knowledge/        # Document management (RAG)
│   │   ├── memory/           # Memory management
│   │   ├── security/         # Audit logs (admin, checks 403)
│   │   ├── analytics/        # Analytics dashboard (admin, checks 403)
│   │   ├── settings/         # Account & desktop companion settings
│   │   └── api/backend/      # Same-origin backend proxy preserving status & Set-Cookie
│   ├── components/           # React components
│   ├── hooks/                # Custom hooks (useAuth)
│   ├── lib/                  # API client (/api/backend + CSRF header + ApiError)
│   └── types/                # TypeScript type definitions
```

---

## API Endpoints

### Auth
- `POST /auth/register` — Create account, return access token + refresh cookie
- `POST /auth/login` — Authenticate, return access token + refresh cookie
- `POST /auth/refresh` — Rotate refresh cookie, return new access token
- `POST /auth/logout` — Revoke refresh token, clear cookie
- `GET /auth/me` — Current user profile

### Voice
- `POST /voice/token` — LiveKit participant token for voice workspace

### Documents (RAG)
- `GET /documents` — List uploaded documents
- `POST /documents` — Upload a document (multipart)
- `DELETE /documents/{id}` — Delete a document and its chunks

### Memory
- `GET /memory` — List long-term memories
- `DELETE /memory/{id}` — Delete a specific memory
- `DELETE /memory` — Clear all memories
- `PATCH /memory/settings` — Toggle memory enabled/disabled

### Desktop Actions (JARVIS Mode)
- `GET /desktop/settings` — Get current user desktop actions and wake-word configuration
- `PATCH /desktop/settings` — Update desktop actions and wake-word settings
- `GET /desktop/allowlist` — Read-only view of allow-listed applications and domains
- `GET /desktop/actions` — User-scoped, paginated desktop action audit history

### Admin
- `GET /admin/audit-logs` — Audit log listing (admin only; returns `403` for non-admin users)
- `GET /admin/users` — User listing (admin only; returns `403` for non-admin users)

### Analytics
- `GET /analytics/overview` — Pipeline overview metrics (admin only; returns `403` for non-admin users)
- `GET /analytics/agents` — Agent routing analytics (admin only; returns `403` for non-admin users)
- `GET /analytics/tools` — Tool execution analytics (admin only; returns `403` for non-admin users)

### System
- `GET /health` — General health check
- `GET /health/live` — Liveness probe
- `GET /health/ready` — Readiness probe (verifies PostgreSQL connectivity)
- `GET /health/providers` — Provider circuit breaker diagnostics (admin only)

---

## Security Notes

- Passwords are stored as bcrypt hashes only (`PASSWORD_HASH_ROUNDS`, minimum `12`).
- Refresh tokens are stored as SHA-256 hashes.
- HTTP-only cookies for refresh tokens (`SECURE_COOKIES=true` for HTTPS) + double-submit `csrf_token` / `X-CSRF-Token` validation via same-origin `/api/backend/*` proxy (`CSRF_SECRET_KEY`).
- Rate limiting on auth and API endpoints (Redis via `REDIS_URL` with in-memory fallback).
- Secure headers middleware (CSP `default-src 'self'; script-src 'self'; style-src 'self'`, HSTS in production, `X-Content-Type-Options`, etc.).
- Correlation ID middleware and Sentry SDK secret/transcript scrubbing across backend, voice agent, and frontend.
- High-risk tool actions require human confirmation (HITL).
- Full audit logging for tool executions and admin actions.
- No secrets committed anywhere in the repository.
