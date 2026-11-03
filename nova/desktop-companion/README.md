# NOVA Desktop Companion

A lightweight local agent that runs on your PC and executes allow-listed desktop
actions (open apps, open websites, perform searches) requested by the NOVA
voice assistant through LiveKit RPC.

## Quick Start

```bash
cd desktop-companion
pip install -e .
nova-companion --url wss://your-livekit.cloud --token <JWT_TOKEN>
```

Get your companion token from the NOVA API:
```bash
curl -X POST http://localhost:8000/api/voice/companion-token \
     -H "Authorization: Bearer <your_access_token>"
```

## How It Works

1. The companion joins your LiveKit room as `companion:{user_id}`.
2. It registers an RPC handler (`desktop_action`).
3. When you say "open Notepad" or "search YouTube for music", the voice agent
   validates the command server-side, then calls the companion via RPC.
4. The companion **independently** validates the action against its own
   allow-list before executing.

## Allow-List

Edit `allowlist.json` to add/remove apps and sites. Changes take effect on
restart.

### Adding an Application
```json
{
  "myapp": {
    "display_name": "My App",
    "aliases": ["myapp", "my application"],
    "command": "myapp.exe"
  }
}
```

### Adding a Site
```json
{
  "example.com": {
    "display_name": "Example",
    "aliases": ["example"]
  }
}
```

## Security

- **Double validation**: Both the backend and the companion independently
  enforce the allow-list.
- **No arbitrary commands**: Only pre-defined apps can be launched.
- **HTTPS only**: Only HTTPS URLs are accepted.
- **RPC isolation**: Communication happens through LiveKit's authenticated
  RPC protocol — the companion never exposes a network port.

