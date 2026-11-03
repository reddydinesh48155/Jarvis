# NOVA Architecture & JARVIS Mode Specifications

NOVA is a privacy-first, autonomous AI voice workspace combining low-latency real-time voice streaming with localized desktop automation (JARVIS Mode).

---

## 1. High-Level Architecture

```
                                  LIVEKIT CLOUD ROOM
                   ┌──────────────────────────────────────────────┐
                   │                                              │
                   │  ┌────────────────┐     ┌─────────────────┐  │
                   │  │ User (Browser) │     │ Voice Agent     │  │
                   │  │ Participant    │     │ Worker          │  │
                   │  └───────┬────────┘     └────────┬────────┘  │
                   │          │ Audio / Data Messages │           │
                   │          │                       │           │
                   │          ▼                       ▼           │
                   │    LiveKit Data Topic: nova.voice.events     │
                   │          ▲                       │           │
                   │          │                       │ LiveKit   │
                   │          │                       │ RPC Call  │
                   │  ┌───────┴────────┐              │           │
                   │  │ Desktop        │◄─────────────┘           │
                   │  │ Companion      │                          │
                   │  │ (Local PC)     │                          │
                   │  └────────────────┘                          │
                   └──────────────────────────────────────────────┘
                                  │
                                  ▼
                     Local OS Desktop Actions
            (Allow-listed Applications & Web Browsing)
```

---

## 2. JARVIS Mode Subsystem

### 2.1 Participant Topology
- **User Participant**: Web application running in Next.js (`http://localhost:3000/voice`). Connects with microphone track and listens to TTS audio and event messages.
- **Voice Agent Worker**: Headless Python worker running on LiveKit Cloud / Docker. Subscribes to user audio, performs STT (Whisper), agent routing, LLM reasoning (Ollama), TTS (Piper), and desktop action dispatch.
- **Desktop Companion**: Standalone local daemon running on user's workstation. Joins the same room with identity `companion:{user_id}`, publishing attributes:
  ```json
  {
    "role": "desktop-companion",
    "version": "0.1.0",
    "os": "Windows"
  }
  ```
  Registers RPC handler `desktop_action`.

### 2.2 Turn Execution Lifecycle & Fast Path
```
[User Utterance / Text Turn]
         │
         ▼
[Wake Word Filter] ──(Spoken turn without wake word)──► Emit 'wake_word_ignored' & Ignore
         │ (Wake word present or Typed turn)
         ▼
[Wake Word Stripped]
         │
         ▼
[FastPathParser] ────(Matches: 'open notepad', 'open youtube', etc.)
   │                                   │
   │ (No match)                        ▼
   ▼                           [Server-Side Kill Switch]
[Standard Agent Pipeline]                 │
(Router -> DesktopAgent/Tools)            ├─(Disabled)─► Emit 'denied' & Refuse
                                          ▼ (Enabled)
                               [Double Allow-list Validation]
                                          │
                                          ├─(Non-allowlisted host)─► HITL Confirmation
                                          ▼ (Allow-listed)
                               [LiveKit RPC Dispatch: desktop_action]
                                          │
                                          ▼
                               [Companion Caller Check]
                                          │
                                          ▼
                               [Local Allow-list Check]
                                          │
                                          ▼
                               [OS Action Execution]
```

### 2.3 Double Allow-list Model
Desktop actions are strictly constrained by two independent allow-lists:
1. **Server-Side Allow-list** (`backend/app/desktop/allowlist.json`): Validates commands, schemes, and target applications before dispatching or queuing confirmation.
2. **Local Companion Allow-list** (`desktop-companion/allowlist.json`): Enforced on the user's host machine. Even if the server were compromised, the companion will refuse any command or scheme not present in its local allow-list.

### 2.4 State Streaming & Event Schema
Every desktop action emits structured events on `nova.voice.events`:
```json
{
  "type": "desktop_action",
  "id": "action_uuid",
  "state": "requested | awaiting_confirmation | approved | denied | opened | failed | companion_offline",
  "label": "Open Notepad",
  "action": "open_app",
  "target": "notepad",
  "input_params": {"app": "notepad"}
}
```
The frontend workspace updates desktop action cards in real time without polling.

