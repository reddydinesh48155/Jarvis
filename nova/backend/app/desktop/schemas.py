"""Pydantic schemas for desktop actions — validated, typed, and serializable."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, field_validator


class SearchEngine(str, Enum):
    """Supported search engines."""

    GOOGLE = "google"
    YOUTUBE = "youtube"


class OpenAppRequest(BaseModel):
    """Request to open a desktop application."""

    app: str = Field(..., description="Allow-listed application identifier (e.g. 'notepad', 'vscode').")

    @field_validator("app")
    @classmethod
    def normalise(cls, v: str) -> str:
        return v.strip().lower()


class OpenSiteRequest(BaseModel):
    """Request to open a website in the default browser."""

    site: str = Field(..., description="Allow-listed site domain (e.g. 'youtube.com').")
    url: str | None = Field(None, description="Full HTTPS URL. Built from site if omitted.")

    @field_validator("site")
    @classmethod
    def normalise_site(cls, v: str) -> str:
        return v.strip().lower().removeprefix("www.")


class SearchWebRequest(BaseModel):
    """Request to perform a web search."""

    engine: SearchEngine = Field(..., description="Search engine to use.")
    query: str = Field(..., min_length=1, max_length=200, description="Search query text.")

    @field_validator("query")
    @classmethod
    def strip_query(cls, v: str) -> str:
        return v.strip()


class DesktopActionResult(BaseModel):
    """Standardized result from a desktop action attempt."""

    ok: bool
    message: str
    code: str = Field(
        ...,
        description="Result code: 'success', 'companion_offline', 'timeout', "
        "'rejected_by_companion', 'validation_error', 'error'.",
    )

