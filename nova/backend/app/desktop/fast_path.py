"""Deterministic fast-path parser for desktop commands — runs BEFORE the LLM router.

Matches patterns like:
  "open notepad"
  "launch vs code"
  "search google for python tutorials"
  "search youtube for lo-fi music"
  "play relaxing music on youtube"
  "open youtube"
  "open google.com"
  "open notepad and search youtube for music"  (up to 3 commands)

On match, executes the desktop tool directly and returns a short reply.
On no match, returns None so the normal router/agent pipeline continues.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from app.desktop.validators import (
    resolve_app_name,
    resolve_site_domain,
    validate_open_app,
    validate_open_site,
    validate_search_web,
)

logger = logging.getLogger("nova.desktop.fast_path")

MAX_COMMANDS_PER_UTTERANCE = 3


@dataclass
class FastPathCommand:
    """A single parsed desktop command."""

    action: str  # "open_app", "open_site", "search_web"
    params: dict[str, Any]
    reply: str  # Short natural-language reply


# ── Pattern definitions ──────────────────────────────────────────────

# "open|launch|start <app_or_site>"
_OPEN_RE = re.compile(
    r"(?:open|launch|start|run)\s+(.+?)(?:\s+(?:and|then|,)\s+|$)",
    re.IGNORECASE,
)

# "search google|youtube for <query>"
_SEARCH_RE = re.compile(
    r"(?:search)\s+(google|youtube)\s+(?:for)\s+(.+?)(?:\s+(?:and|then|,)\s+|$)",
    re.IGNORECASE,
)

# "play <query> on youtube"
_PLAY_RE = re.compile(
    r"(?:play)\s+(.+?)\s+(?:on)\s+(?:youtube|utube|you\s*tube)",
    re.IGNORECASE,
)

# "google <query>" / "youtube <query>"  (bare engine name as verb)
_BARE_SEARCH_RE = re.compile(
    r"^(google|youtube)\s+(.+?)(?:\s+(?:and|then|,)\s+|$)",
    re.IGNORECASE,
)


def _try_parse_search(text: str) -> list[FastPathCommand]:
    """Try to parse search commands from the text."""
    commands: list[FastPathCommand] = []

    # "search google/youtube for ..."
    for m in _SEARCH_RE.finditer(text):
        engine = m.group(1).lower()
        query = m.group(2).strip()
        url, err = validate_search_web(engine, query)
        if url:
            display = "Google" if engine == "google" else "YouTube"
            commands.append(FastPathCommand(
                action="search_web",
                params={"engine": engine, "query": query, "url": url},
                reply=f"Searching {display} for \"{query}\".",
            ))

    # "play <query> on youtube"
    for m in _PLAY_RE.finditer(text):
        query = m.group(1).strip()
        url, err = validate_search_web("youtube", query)
        if url:
            commands.append(FastPathCommand(
                action="search_web",
                params={"engine": "youtube", "query": query, "url": url},
                reply=f"Playing \"{query}\" on YouTube.",
            ))

    return commands


def _try_parse_open(text: str) -> list[FastPathCommand]:
    """Try to parse open/launch commands from the text."""
    commands: list[FastPathCommand] = []

    for m in _OPEN_RE.finditer(text):
        target = m.group(1).strip().rstrip(".,;!?")

        # Try as an application first
        canonical_app = resolve_app_name(target)
        if canonical_app is not None:
            from app.desktop.validators import get_allowed_apps
            display = get_allowed_apps()[canonical_app]["display_name"]
            commands.append(FastPathCommand(
                action="open_app",
                params={"app": canonical_app},
                reply=f"Opening {display}.",
            ))
            continue

        # Try as a site
        domain = resolve_site_domain(target)
        if domain is not None:
            from app.desktop.validators import get_allowed_sites
            display = get_allowed_sites()[domain]["display_name"]
            commands.append(FastPathCommand(
                action="open_site",
                params={"site": domain, "url": f"https://www.{domain}"},
                reply=f"Opening {display}.",
            ))
            continue

    return commands


def parse_fast_path(transcript: str) -> list[FastPathCommand] | None:
    """Attempt to parse desktop commands from the user transcript.

    Returns a list of 1-3 ``FastPathCommand`` objects if matched, or ``None``
    if the transcript doesn't match any fast-path pattern (normal routing
    should continue).

    This function never raises — pattern mismatches are expected, not errors.
    """
    if not transcript or len(transcript) > 500:
        return None

    text = transcript.strip()
    commands: list[FastPathCommand] = []

    # Try searches first (more specific patterns)
    commands.extend(_try_parse_search(text))

    # Then open/launch commands
    commands.extend(_try_parse_open(text))

    # Also try bare "google <query>" / "youtube <query>"
    if not commands:
        for m in _BARE_SEARCH_RE.finditer(text):
            engine = m.group(1).lower()
            query = m.group(2).strip()
            url, err = validate_search_web(engine, query)
            if url:
                display = "Google" if engine == "google" else "YouTube"
                commands.append(FastPathCommand(
                    action="search_web",
                    params={"engine": engine, "query": query, "url": url},
                    reply=f"Searching {display} for \"{query}\".",
                ))

    if not commands:
        return None

    # Cap at MAX_COMMANDS_PER_UTTERANCE
    commands = commands[:MAX_COMMANDS_PER_UTTERANCE]

    logger.info(
        "fast-path matched %d command(s): %s",
        len(commands),
        [c.action for c in commands],
    )
    return commands

