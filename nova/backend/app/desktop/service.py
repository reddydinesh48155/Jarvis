"""Helper services for user desktop preferences, wake-word processing, and action state events."""

from __future__ import annotations

import logging
import re
from typing import Any
from uuid import UUID, uuid4

from app.db.models import User
from app.db.session import SessionLocal
from sqlalchemy import select

logger = logging.getLogger("nova.desktop.service")


async def get_user_desktop_settings(user_id: str | UUID | None) -> dict[str, Any]:
    """Retrieve user desktop preferences with safe defaults."""
    default_settings = {
        "desktop_actions_enabled": True,
        "wake_word_enabled": False,
        "wake_word": "jarvis",
    }
    if not user_id:
        return default_settings

    try:
        raw_id = str(user_id)
        # Parse UUID if valid
        uid: UUID | None = None
        try:
            uid = UUID(raw_id)
        except ValueError:
            pass

        async with SessionLocal() as db:
            if uid is not None:
                user = await db.scalar(select(User).where(User.id == uid))
            else:
                user = await db.scalar(select(User).where(User.email == raw_id))

            if user is not None:
                return {
                    "desktop_actions_enabled": getattr(user, "desktop_actions_enabled", True),
                    "wake_word_enabled": getattr(user, "wake_word_enabled", False),
                    "wake_word": getattr(user, "wake_word", "jarvis") or "jarvis",
                }
    except Exception as exc:
        logger.debug("could not retrieve user desktop settings for %s: %s", user_id, exc)

    return default_settings


def process_wake_word(transcript: str, wake_word: str) -> tuple[bool, str]:
    """Check if the wake word is present in the transcript and strip it.

    Returns:
        (detected, cleaned_transcript)
        - If wake word is detected: (True, transcript_without_wake_word)
        - If wake word is not detected: (False, original_transcript)
    """
    clean_word = (wake_word or "jarvis").strip().lower()
    text = transcript.strip()

    # Pattern matches:
    # 1. Start of string optionally with "hey", "ok", "hi" followed by wake word
    # e.g. "jarvis open notepad", "hey jarvis open youtube", "ok jarvis what time is it"
    # 2. Or wake word anywhere in the utterance
    prefix_pattern = rf"^(?:hey\s+|ok\s+|hi\s+)?{re.escape(clean_word)}[\s,.:!?-]*"
    match = re.search(prefix_pattern, text, flags=re.IGNORECASE)

    if match:
        cleaned = text[match.end():].strip()
        return True, cleaned

    # Check if word appears standalone anywhere in the text
    word_pattern = rf"\b{re.escape(clean_word)}\b"
    if re.search(word_pattern, text, flags=re.IGNORECASE):
        cleaned = re.sub(word_pattern + r"[\s,.:!?-]*", "", text, count=1, flags=re.IGNORECASE).strip()
        return True, cleaned

    return False, text

