# NOVA Security Architecture & Threat Model

NOVA is designed around the principle of **least privilege, defense-in-depth, and zero arbitrary execution**. JARVIS Mode allows the AI voice agent to trigger local desktop actions without granting the agent or backend arbitrary shell or script execution privileges.

---

## 1. Core Security Guarantees

### 1.1 Double Independent Allow-lists
Desktop actions are strictly constrained by two independent allow-lists:
1. **Backend Allow-list (`backend/app/desktop/allowlist.json`)**:
   - Sanitizes and validates requests before routing to the companion or queuing HITL confirmation.
   - Exposed read-only via `GET /desktop/allowlist`. Neither the API nor the frontend UI can edit this file.
2. **Companion Allow-list (`desktop-companion/allowlist.json`)**:
   - Enforced locally on the host machine in Python code prior to executing any OS command or launching any URL.
   - Even if the cloud backend were compromised or a rogue prompt bypassed the backend parser, the companion independently rejects any unlisted binary or domain with code `rejected_by_companion`.

### 1.2 No Arbitrary Execution
- Neither `os.system` nor arbitrary shell command strings are exposed over the network or RPC.
- Only exact, statically mapped binary names or explicit executables defined in `allowlist.json` (such as `notepad`, `calc`, `code`) are invoked.
- Arguments cannot be injected through user utterances or prompt text.

### 1.3 Caller-Kind Authorization Check
LiveKit rooms allow multiple participants. To prevent another user, participant, or compromised client in the room from issuing desktop actions to the companion:
- The companion validates the RPC caller identity and attributes.
- RPC calls are accepted **only** if the caller has `rtc.ParticipantKind.PARTICIPANT_KIND_AGENT` or carries the verified `nova.agent.name` attribute.
- Invocations from regular user tokens or unauthorized participants are immediately rejected and logged.

### 1.4 Human-in-the-Loop (HITL) for Non-Allowlisted Web Destinations
- Websites in the allow-list (e.g. `google.com`, `youtube.com`) open immediately upon voice request.
- Any non-allowlisted HTTPS destination (e.g. `github.com`) transitions to the `awaiting_confirmation` state.
- The voice agent asks for confirmation, and the UI displays an approval card with Approve/Deny buttons.
- The companion will not open the URL unless an explicit approval event is received and validated.

### 1.5 Strict URL & Scheme Validation
Unsafe URI schemes are blocked on **both** backend and companion:
- **Permitted**: `https://` only.
- **Blocked**: `http://`, `file://`, `javascript:`, `data:`, `vbscript:`, `blob:`, `search:`, `search-ms:`, `ms-appx:`, and all custom protocol handlers.
- Lookalike host spoofing and traversal attempts are rejected.

### 1.6 Server-Side Kill Switch
- The per-user toggle `desktop_actions_enabled` is persisted in the PostgreSQL `users` table via Alembic migration `0007_desktop_and_wake_word_settings.py`.
- Enforcement occurs **server-side** at the entry points:
  1. `FastPathParser` execution handler in `pipeline.py`.
  2. `DesktopTools` builtin tool execution methods (`open_application`, `open_website`, `search_web`).
- When toggled off in settings, actions are immediately refused with a polite message and an audit entry is recorded with status `denied`. The UI toggle simply reflects the backend state.

### 1.7 Rate Limiting & Resource Protection
- Desktop actions are rate-limited to **10 actions per minute** per user via the backend rate limiter and Redis cache.
- Excess requests are rejected with HTTP 429 / pipeline rate limit message.

### 1.8 Prompt Injection & Document Isolation
- RAG documents, web search snippets, and tool responses **cannot** trigger desktop actions.
- The `FastPathParser` operates solely on the raw user utterance before the LLM, RAG retriever, or memory layers are reached.
- Model generation text passes through content sanitization (`backend/app/middleware/sanitization.py`) to prevent cross-site scripting and unauthorized tool invocations.

### 1.9 Audit Logging & Correlation
Every desktop action is recorded in the `audit_logs` table with:
- `user_id`: Authenticated user ID
- `action`: `open_app`, `open_url`, `search_web`
- `target`: Application name or sanitized URL
- `status`: `success`, `failure`, `companion_offline`, or `denied`
- `execution_time_ms`: Round-trip duration
- `session_id`: Correlation ID linking voice turn, agent logs, and audit records

### 1.10 Zero Credential Leakage
- Passwords and tokens are never logged to console, files, or audit logs.
- The companion accepts credentials only via interactive terminal input (`getpass`) or transient environment parameters.
- Tokens reside only in process memory and are never persisted to disk.

