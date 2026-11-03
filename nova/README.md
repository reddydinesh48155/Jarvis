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

```powershell
# From the nova/ directory:
Copy-Item .env.example .env
# Edit .env — fill in LiveKit credentials and change default passwords
docker compose up --build
```

| Service | URL |
|---------|-----|
| Frontend | http://localhost:3000 |
| Backend API | http://localhost:8000 |
| API Docs | http://localhost:8000/docs |
| Health Check | http://localhost:8000/health |

The backend container automatically runs `alembic upgrade head` before starting.
PostgreSQL data is persisted in the `postgres_data` Docker volume.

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
# Edit .env: change postgres hostname to localhost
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
cd backend
python -m pytest -v   # 112 tests, uses in-memory SQLite
```

---

## Required Environment Variables

See [`.env.example`](.env.example) for the full template. Critical variables:

| Variable | Description | Required |
|----------|-------------|----------|
| `POSTGRES_DB` | PostgreSQL database name | ✓ |
| `POSTGRES_USER` | PostgreSQL username | ✓ |
| `POSTGRES_PASSWORD` | PostgreSQL password | ✓ |
| `DATABASE_URL` | SQLAlchemy async connection string | ✓ |
| `JWT_SECRET_KEY` | ≥32 char random secret for JWT signing | ✓ |
| `LIVEKIT_URL` | LiveKit Cloud WebSocket URL | ✓ |
| `LIVEKIT_API_KEY` | LiveKit Cloud API key | ✓ |
| `LIVEKIT_API_SECRET` | LiveKit Cloud API secret | ✓ |
| `OLLAMA_BASE_URL` | Ollama server URL | defaults to localhost:11434 |
| `OLLAMA_MODEL` | LLM model name | defaults to llama3.1 |
| `FRONTEND_ORIGIN` | CORS origin for frontend | defaults to localhost:3000 |
| `NEXT_PUBLIC_API_URL` | Backend API URL for browser | defaults to localhost:8000 |

---

## CI/CD Overview

GitHub Actions workflow (`.github/workflows/ci.yml`) runs on every push and PR:

```
push/PR → Backend Lint (ruff + pyright) ─┐
                                          ├→ Backend Tests (112+) ─┐
push/PR → Frontend Lint (tsc)      ──────┘                         │
                                                                    ├→ Security Scan (pip-audit, npm audit, gitleaks)
                                                                    ├→ Docker Build (backend, agent, frontend)
                                                                    └→ Deploy to LiveKit Cloud (main branch only)
```

### Jobs

1. **Backend Lint & Type Check** — `ruff check`, `ruff format --check`, `pyright`
2. **Frontend Lint & Type Check** — `npx tsc --noEmit`
3. **Backend Tests** — `pytest -v` (112+ tests against in-memory SQLite)
4. **Security Scan** — `pip-audit`, `npm audit`, `gitleaks` secret scanning
5. **Docker Build** — Builds all three images (backend, agent worker, frontend)
6. **Deploy** — Gated to `main` branch merges only; deploys agent worker to LiveKit Cloud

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
├── .env.example              # Environment variable template
├── .gitignore
├── docker-compose.yml        # Full local dev stack
├── README.md                 # This file
├── .github/workflows/
│   └── ci.yml                # GitHub Actions CI/CD pipeline
├── backend/
│   ├── Dockerfile            # Multi-stage production image
│   ├── Dockerfile.agent      # LiveKit agent worker image
│   ├── pyproject.toml        # Python dependencies
│   ├── alembic.ini           # Alembic config
│   ├── alembic/              # Database migrations
│   ├── app/
│   │   ├── main.py           # FastAPI application
│   │   ├── core/             # Config, logging, security
│   │   ├── db/               # SQLAlchemy models, session
│   │   ├── api/              # REST routers (auth, voice, docs, memory, admin, analytics)
│   │   ├── services/         # Business logic (auth, voice, metrics)
│   │   ├── middleware/       # CORS, rate limiting, correlation IDs
│   │   ├── agents/           # Multi-agent system (router, registry, specialized)
│   │   ├── tools/            # Tool registry + builtins (file, web, report, RAG)
│   │   ├── mcp/              # Model Context Protocol adapter
│   │   ├── rag/              # Document processing, embeddings, retrieval
│   │   ├── memory/           # Short-term + long-term memory
│   │   ├── voice/            # Pipeline, providers (Whisper, Ollama, Piper), worker
│   │   └── integrations/     # Supabase client
│   └── tests/                # 112+ pytest tests
├── frontend/
│   ├── Dockerfile            # Multi-stage production image (standalone)
│   ├── package.json
│   ├── next.config.mjs       # output: standalone
│   ├── app/                  # Next.js App Router pages
│   │   ├── page.tsx          # Public landing page + authenticated dashboard
│   │   ├── login/            # Sign-in page
│   │   ├── register/         # Registration page
│   │   ├── voice/            # Voice workspace (LiveKit client)
│   │   ├── knowledge/        # Document management (RAG)
│   │   ├── memory/           # Memory management
│   │   ├── security/         # Audit logs (admin)
│   │   ├── analytics/        # Analytics dashboard (admin)
│   │   └── settings/         # Account & theme settings
│   ├── components/           # React components
│   ├── hooks/                # Custom hooks (useAuth)
│   ├── lib/                  # API client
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
- `GET /admin/audit-logs` — Audit log listing (admin only)
- `GET /admin/users` — User listing (admin only)

### Analytics
- `GET /analytics/overview` — Pipeline overview metrics
- `GET /analytics/agents` — Agent routing analytics
- `GET /analytics/tools` — Tool execution analytics

### System
- `GET /health` — Health check

---

## Security Notes

- Passwords are stored as bcrypt hashes only.
- Refresh tokens are stored as SHA-256 hashes.
- HTTP-only cookies for refresh tokens; `SECURE_COOKIES=true` for HTTPS.
- Rate limiting on auth and API endpoints.
- Secure headers middleware (HSTS, X-Content-Type-Options, etc.).
- Correlation ID middleware for request tracing.
- High-risk tool actions require human confirmation (HITL).
- Full audit logging for tool executions and admin actions.
- No secrets committed anywhere in the repository.
