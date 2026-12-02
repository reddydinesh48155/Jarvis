"""DesktopAgent (JARVIS) — handles fuzzy desktop-control requests the fast-path can't match.

Registered in the Part 4 agent registry for intent routing.  Uses only the
three desktop tools: open_application, search_web, open_website.
"""

from __future__ import annotations

from app.agents.base import BaseAgent


class DesktopAgent(BaseAgent):
    """Agent for desktop control — short replies, uses only desktop tools."""

    name = "desktop"
    display_name = "JARVIS Desktop"
    description = (
        "Handles explicit desktop control commands: opening applications (Notepad, VS Code, Calculator), "
        "opening websites (YouTube, Google), and web searches. Use ONLY when the user explicitly asks "
        "or commands you to launch, open, start, or search an app or website right now. Do NOT use "
        "for informational questions (e.g., 'How do I open VS Code?', 'What is YouTube?'), "
        "troubleshooting, general conversation mentioning apps or websites, or incomplete speech "
        "fragments (e.g., 'on YouTube'). Does NOT support closing apps, deleting files, or running "
        "arbitrary commands."
    )
    system_prompt = (
        "You are NOVA's Desktop Control specialist (JARVIS mode). "
        "You can ONLY use the open_application, open_website, and search_web tools. "
        "Keep replies extremely short — one sentence max (e.g. 'Opening Notepad.'). "
        "If the user asks to close an app, delete files, run a command, or anything "
        "outside your three tools, reply: 'Sorry, that action isn't enabled yet.' "
        "Never attempt to execute unsupported actions."
    )

