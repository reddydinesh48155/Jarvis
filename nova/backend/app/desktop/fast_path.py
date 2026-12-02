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

# Optional wake-word / polite request prefix allowed at start of utterance
_POLITE_PREFIX_RE = re.compile(
    r"^(?:(?:hey\s+)?jarvis\s*[,:]?\s*)?"
    r"(?:please\s+|(?:can|could|would|will)\s+you\s+(?:please\s+)?)?",
    re.IGNORECASE,
)

# Command separator between chained commands, requiring a command verb after the
# separator so search queries like "cats and dogs" are not split prematurely.
_CLAUSE_END_RE = (
    r"(?:"
    r"\s*(?:,\s*(?:and\s+)?|\s+(?:and\s+then|then|and)\s+)"
    r"(?=(?:please\s+)?(?:open|launch|start|run|search|play|google|youtube)\b)"
    r"|[.!?\s]*$"
    r")"
)

# "search google|youtube for <query>"
_SEARCH_RE = re.compile(
    rf"^(?:please\s+)?search\s+(google|youtube)\s+for\s+(.+?){_CLAUSE_END_RE}",
    re.IGNORECASE,
)

# "play <query> on youtube"
_PLAY_RE = re.compile(
    rf"^(?:please\s+)?play\s+(.+?)\s+on\s+(?:youtube|utube|you\s*tube){_CLAUSE_END_RE}",
    re.IGNORECASE,
)

# "open|launch|start|run <app_or_site>"
_OPEN_RE = re.compile(
    rf"^(?:please\s+)?(?:open|launch|start|run)\s+(.+?){_CLAUSE_END_RE}",
    re.IGNORECASE,
)

# "google <query>" / "youtube <query>" (bare engine name as imperative verb;
# reject subject-verb sentences such as "YouTube is down" or "Google says ...")
_BARE_SEARCH_RE = re.compile(
    r"^(?:please\s+)?(google|youtube)\s+"
    r"(?!(?:is|are|was|were|has|have|had|will|won'?t|would|can|can'?t|could|should|"
    r"do|does|doesn'?t|did|didn'?t|says|said|shows|makes|needs|keeps|stopped|"
    r"crashed|failed|and|or|vs|versus)\b)"
    rf"(.+?){_CLAUSE_END_RE}",
    re.IGNORECASE,
)


def _match_next_clause(text: str) -> tuple[FastPathCommand, str] | None:
    """Parse a single anchored command clause from the start of ``text``."""
    m = _SEARCH_RE.match(text)
    if m:
        engine = m.group(1).lower()
        query = m.group(2).strip()
        url, _ = validate_search_web(engine, query)
        if url:
            display = "Google" if engine == "google" else "YouTube"
            return FastPathCommand(
                action="search_web",
                params={"engine": engine, "query": query, "url": url},
                reply=f"Searching {display} for \"{query}\".",
            ), text[m.end():].lstrip()
        return None

    m = _PLAY_RE.match(text)
    if m:
        query = m.group(1).strip()
        url, _ = validate_search_web("youtube", query)
        if url:
            return FastPathCommand(
                action="search_web",
                params={"engine": "youtube", "query": query, "url": url},
                reply=f"Playing \"{query}\" on YouTube.",
            ), text[m.end():].lstrip()
        return None

    m = _OPEN_RE.match(text)
    if m:
        target = m.group(1).strip().rstrip(".,;!?")
        canonical_app = resolve_app_name(target)
        if canonical_app is not None:
            from app.desktop.validators import get_allowed_apps
            display = get_allowed_apps()[canonical_app]["display_name"]
            return FastPathCommand(
                action="open_app",
                params={"app": canonical_app},
                reply=f"Opening {display}.",
            ), text[m.end():].lstrip()

        domain = resolve_site_domain(target)
        if domain is not None:
            from app.desktop.validators import get_allowed_sites
            display = get_allowed_sites()[domain]["display_name"]
            return FastPathCommand(
                action="open_site",
                params={"site": domain, "url": f"https://www.{domain}"},
                reply=f"Opening {display}.",
            ), text[m.end():].lstrip()
        return None

    m = _BARE_SEARCH_RE.match(text)
    if m:
        engine = m.group(1).lower()
        query = m.group(2).strip()
        url, _ = validate_search_web(engine, query)
        if url:
            display = "Google" if engine == "google" else "YouTube"
            return FastPathCommand(
                action="search_web",
                params={"engine": engine, "query": query, "url": url},
                reply=f"Searching {display} for \"{query}\".",
            ), text[m.end():].lstrip()
        return None

    return None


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
    prefix_match = _POLITE_PREFIX_RE.match(text)
    remaining = text[prefix_match.end():].strip() if prefix_match else text
    if not remaining:
        return None

    commands: list[FastPathCommand] = []
    while remaining:
        parsed = _match_next_clause(remaining)
        if parsed is None:
            return None
        cmd, remaining = parsed
        commands.append(cmd)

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

