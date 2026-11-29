"""Admin-only analytics endpoints for latency, tool usage, and agent routing telemetry."""

from __future__ import annotations

from typing import Any
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_admin
from app.db.models import User
from app.db.session import get_db
from app.services.metrics import metrics_tracker

router = APIRouter(prefix="/analytics", tags=["analytics"])


# ─── Response Schemas ────────────────────────────────────────────────


class LatencyBreakdown(BaseModel):
    stt: float
    llm_ttft: float = 0.0
    llm: float
    tts: float
    tool: float
    total: float


class RecentTurnMetric(BaseModel):
    session_id: str | None = None
    agent_name: str
    stt_latency_ms: float | None = None
    llm_ttft_ms: float | None = None
    llm_latency_ms: float | None = None
    tts_latency_ms: float | None = None
    total_turn_latency_ms: float
    stt_provider: str | None = None
    llm_provider: str | None = None
    tts_provider: str | None = None
    error_type: str | None = None
    created_at: str | None = None


class AnalyticsOverviewResponse(BaseModel):
    total_sessions: int
    total_turns: int
    avg_latencies: LatencyBreakdown
    error_rate: float
    total_errors: int
    provider_breakdown: dict[str, dict[str, int]] = Field(default_factory=dict)
    recent_turns: list[RecentTurnMetric] = Field(default_factory=list)


class AgentMetricItem(BaseModel):
    agent_name: str
    count: int
    percentage: float
    avg_latency_ms: float


class AgentAnalyticsResponse(BaseModel):
    agents: list[AgentMetricItem]
    total_turns: int


class ToolMetricItem(BaseModel):
    tool_name: str
    calls: int
    success_count: int
    failure_count: int
    success_rate: float
    avg_execution_time_ms: float


class DesktopActionMetricItem(BaseModel):
    action: str
    calls: int
    success_count: int
    failure_count: int
    success_rate: float
    avg_latency_ms: float


class ToolAnalyticsResponse(BaseModel):
    tools: list[ToolMetricItem]
    desktop_actions: list[DesktopActionMetricItem] = Field(default_factory=list)
    total_tool_calls: int
    total_desktop_actions: int = 0


# ─── Endpoints ───────────────────────────────────────────────────────


@router.get("/overview", response_model=AnalyticsOverviewResponse)
async def get_analytics_overview(
    _admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> AnalyticsOverviewResponse:
    """Return aggregated turn volume, error rates, and stage-by-stage latencies (admin only)."""
    data = await metrics_tracker.get_overview(db=db)
    return AnalyticsOverviewResponse(
        total_sessions=data["total_sessions"],
        total_turns=data["total_turns"],
        avg_latencies=LatencyBreakdown(**data["avg_latencies"]),
        error_rate=data["error_rate"],
        total_errors=data["total_errors"],
        provider_breakdown=data.get("provider_breakdown", {}),
        recent_turns=[RecentTurnMetric(**t) for t in data.get("recent_turns", [])],
    )


@router.get("/agents", response_model=AgentAnalyticsResponse)
async def get_agent_analytics(
    _admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> AgentAnalyticsResponse:
    """Return multi-agent routing breakdown, distribution, and latencies (admin only)."""
    data = await metrics_tracker.get_agent_breakdown(db=db)
    return AgentAnalyticsResponse(
        agents=[AgentMetricItem(**a) for a in data["agents"]],
        total_turns=data["total_turns"],
    )


@router.get("/tools", response_model=ToolAnalyticsResponse)
async def get_tool_analytics(
    _admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> ToolAnalyticsResponse:
    """Return tool usage counts, success/failure rates, and execution durations (admin only)."""
    data = await metrics_tracker.get_tool_metrics(db=db)
    desktop_actions = [
        DesktopActionMetricItem(**da)
        for da in data.get("desktop_actions", [])
    ]
    return ToolAnalyticsResponse(
        tools=[ToolMetricItem(**t) for t in data["tools"]],
        desktop_actions=desktop_actions,
        total_tool_calls=data["total_tool_calls"],
        total_desktop_actions=data.get("total_desktop_actions", len(desktop_actions)),
    )


@router.get("/usage")
async def get_demo_usage_analytics(
    _admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return today's daily demo usage, caps, and per-user breakdown (admin only)."""
    from app.services.usage_guard import usage_guard

    return await usage_guard.get_daily_usage_summary(db=db)
