"""Observability service tracking conversation turn latencies, usage, and errors."""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import logging
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import UsageRecord

logger = logging.getLogger("nova.observability.metrics")


@dataclass
class TurnMetricsData:
    """Telemetry data captured for a single conversation turn."""

    session_id: str | None = None
    conversation_id: str | None = None
    user_id: str | None = None
    turn_index: int = 0
    agent_name: str = "main_assistant"
    routing_reason: str | None = None

    # Stage Latencies (ms) & Active Providers
    stt_latency_ms: float | None = None
    llm_ttft_ms: float | None = None
    llm_latency_ms: float | None = None
    tts_latency_ms: float | None = None
    tool_latency_ms: float | None = None
    total_turn_latency_ms: float = 0.0
    stt_provider: str | None = None
    llm_provider: str | None = None
    tts_provider: str | None = None

    # Tool invocation
    tool_name: str | None = None
    tool_success: bool | None = None

    # Tokens
    token_usage_prompt: int | None = None
    token_usage_completion: int | None = None
    token_usage_total: int | None = None

    # Errors
    error_type: str | None = None
    error_count: int = 0

    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["timestamp"] = self.timestamp.isoformat()
        return data


class MetricsTracker:
    """Manages telemetry recording and analytics aggregations across DB and in-memory buffer."""

    def __init__(self, max_memory_entries: int = 1000, database_timeout_seconds: float = 2.0) -> None:
        self.max_memory_entries = max_memory_entries
        self.database_timeout_seconds = database_timeout_seconds
        self._memory_records: deque[TurnMetricsData] = deque(maxlen=max_memory_entries)

    def clear_memory_records(self) -> None:
        """Reset in-memory records (used primarily for test isolation)."""
        self._memory_records.clear()

    @property
    def memory_records(self) -> list[TurnMetricsData]:
        return list(self._memory_records)

    async def record_turn(self, metrics: TurnMetricsData) -> None:
        """Record a completed conversation turn to in-memory ring and asynchronously to DB."""
        self._memory_records.append(metrics)

        logger.info(
            "TURN METRIC: session=%s agent=%s total=%.1fms stt=%s(%.1fms) llm=%s(ttft=%.1fms total=%.1fms) tts=%s(%.1fms) tool=%s success=%s error=%s",
            metrics.session_id or "-",
            metrics.agent_name,
            metrics.total_turn_latency_ms,
            metrics.stt_provider or "-",
            metrics.stt_latency_ms or 0.0,
            metrics.llm_provider or "-",
            metrics.llm_ttft_ms or 0.0,
            metrics.llm_latency_ms or 0.0,
            metrics.tts_provider or "-",
            metrics.tts_latency_ms or 0.0,
            metrics.tool_name or "-",
            metrics.tool_success if metrics.tool_success is not None else "-",
            metrics.error_type or "none",
        )

        # Best-effort asynchronous persistence to PostgreSQL / SQLite
        try:
            from app.db.session import SessionLocal

            async with asyncio.timeout(self.database_timeout_seconds):
                async with SessionLocal() as db:
                    record = UsageRecord(
                        id=uuid4(),
                        session_id=metrics.session_id,
                        conversation_id=metrics.conversation_id,
                        user_id=metrics.user_id,
                        turn_index=metrics.turn_index,
                        agent_name=metrics.agent_name,
                        routing_reason=metrics.routing_reason,
                        stt_latency_ms=metrics.stt_latency_ms,
                        llm_ttft_ms=metrics.llm_ttft_ms,
                        llm_latency_ms=metrics.llm_latency_ms,
                        tts_latency_ms=metrics.tts_latency_ms,
                        tool_latency_ms=metrics.tool_latency_ms,
                        total_turn_latency_ms=metrics.total_turn_latency_ms,
                        stt_provider=metrics.stt_provider,
                        llm_provider=metrics.llm_provider,
                        tts_provider=metrics.tts_provider,
                        tool_name=metrics.tool_name,
                        tool_success=metrics.tool_success,
                        token_usage_prompt=metrics.token_usage_prompt,
                        token_usage_completion=metrics.token_usage_completion,
                        token_usage_total=metrics.token_usage_total,
                        error_type=metrics.error_type,
                        error_count=metrics.error_count,
                    )
                    db.add(record)
                    await db.commit()
        except Exception as exc:
            logger.debug("could not write turn metric to database: %s", exc)

    @staticmethod
    def _build_provider_breakdown(records: list[Any]) -> dict[str, dict[str, int]]:
        breakdown: dict[str, dict[str, int]] = {"stt": {}, "llm": {}, "tts": {}}
        for rec in records:
            for stage, attr in (("stt", "stt_provider"), ("llm", "llm_provider"), ("tts", "tts_provider")):
                provider = getattr(rec, attr, None)
                if provider:
                    breakdown[stage][provider] = breakdown[stage].get(provider, 0) + 1
        return breakdown

    @staticmethod
    def _serialize_recent_turn(rec: Any) -> dict[str, Any]:
        ts = getattr(rec, "created_at", None) or getattr(rec, "timestamp", None)
        return {
            "session_id": getattr(rec, "session_id", None),
            "agent_name": getattr(rec, "agent_name", "main_assistant"),
            "stt_latency_ms": getattr(rec, "stt_latency_ms", None),
            "llm_ttft_ms": getattr(rec, "llm_ttft_ms", None),
            "llm_latency_ms": getattr(rec, "llm_latency_ms", None),
            "tts_latency_ms": getattr(rec, "tts_latency_ms", None),
            "total_turn_latency_ms": float(getattr(rec, "total_turn_latency_ms", 0.0) or 0.0),
            "stt_provider": getattr(rec, "stt_provider", None),
            "llm_provider": getattr(rec, "llm_provider", None),
            "tts_provider": getattr(rec, "tts_provider", None),
            "error_type": getattr(rec, "error_type", None),
            "created_at": ts.isoformat() if ts is not None else None,
        }

    async def get_overview(self, db: AsyncSession | None = None) -> dict[str, Any]:
        """Aggregate performance overview: sessions, turns, average latencies, and error rates."""
        if db is not None:
            try:
                # Query DB first
                total_turns = await db.scalar(select(func.count()).select_from(UsageRecord)) or 0
                if total_turns > 0:
                    total_sessions = (
                        await db.scalar(select(func.count(func.distinct(UsageRecord.session_id)))) or 0
                    )
                    avg_stt = await db.scalar(select(func.avg(UsageRecord.stt_latency_ms))) or 0.0
                    avg_ttft = await db.scalar(select(func.avg(UsageRecord.llm_ttft_ms))) or 0.0
                    avg_llm = await db.scalar(select(func.avg(UsageRecord.llm_latency_ms))) or 0.0
                    avg_tts = await db.scalar(select(func.avg(UsageRecord.tts_latency_ms))) or 0.0
                    avg_tool = await db.scalar(select(func.avg(UsageRecord.tool_latency_ms))) or 0.0
                    avg_total = await db.scalar(select(func.avg(UsageRecord.total_turn_latency_ms))) or 0.0
                    total_errors = await db.scalar(
                        select(func.count()).where(UsageRecord.error_count > 0)
                    ) or 0
                    error_rate = round(total_errors / total_turns, 4) if total_turns > 0 else 0.0
                    all_records = (
                        await db.execute(select(UsageRecord).order_by(UsageRecord.created_at.desc()))
                    ).scalars().all()
                    provider_breakdown = self._build_provider_breakdown(list(all_records))
                    recent_turns = [self._serialize_recent_turn(r) for r in all_records[:10]]

                    return {
                        "total_sessions": total_sessions,
                        "total_turns": total_turns,
                        "avg_latencies": {
                            "stt": round(float(avg_stt), 2),
                            "llm_ttft": round(float(avg_ttft), 2),
                            "llm": round(float(avg_llm), 2),
                            "tts": round(float(avg_tts), 2),
                            "tool": round(float(avg_tool), 2),
                            "total": round(float(avg_total), 2),
                        },
                        "error_rate": error_rate,
                        "total_errors": total_errors,
                        "provider_breakdown": provider_breakdown,
                        "recent_turns": recent_turns,
                    }
            except Exception as exc:
                logger.debug("DB query failed in get_overview, falling back to in-memory: %s", exc)

        # Fallback to in-memory buffer
        records = list(self._memory_records)
        total_turns = len(records)
        if total_turns == 0:
            return {
                "total_sessions": 0,
                "total_turns": 0,
                "avg_latencies": {
                    "stt": 0.0,
                    "llm_ttft": 0.0,
                    "llm": 0.0,
                    "tts": 0.0,
                    "tool": 0.0,
                    "total": 0.0,
                },
                "error_rate": 0.0,
                "total_errors": 0,
                "provider_breakdown": {"stt": {}, "llm": {}, "tts": {}},
                "recent_turns": [],
            }

        sessions = {r.session_id for r in records if r.session_id}
        stt_vals = [r.stt_latency_ms for r in records if r.stt_latency_ms is not None]
        ttft_vals = [r.llm_ttft_ms for r in records if r.llm_ttft_ms is not None]
        llm_vals = [r.llm_latency_ms for r in records if r.llm_latency_ms is not None]
        tts_vals = [r.tts_latency_ms for r in records if r.tts_latency_ms is not None]
        tool_vals = [r.tool_latency_ms for r in records if r.tool_latency_ms is not None]
        total_vals = [r.total_turn_latency_ms for r in records]
        error_turns = [r for r in records if r.error_count > 0 or r.error_type is not None]

        return {
            "total_sessions": len(sessions) or 1,
            "total_turns": total_turns,
            "avg_latencies": {
                "stt": round(sum(stt_vals) / len(stt_vals), 2) if stt_vals else 0.0,
                "llm_ttft": round(sum(ttft_vals) / len(ttft_vals), 2) if ttft_vals else 0.0,
                "llm": round(sum(llm_vals) / len(llm_vals), 2) if llm_vals else 0.0,
                "tts": round(sum(tts_vals) / len(tts_vals), 2) if tts_vals else 0.0,
                "tool": round(sum(tool_vals) / len(tool_vals), 2) if tool_vals else 0.0,
                "total": round(sum(total_vals) / len(total_vals), 2) if total_vals else 0.0,
            },
            "error_rate": round(len(error_turns) / total_turns, 4),
            "total_errors": len(error_turns),
            "provider_breakdown": self._build_provider_breakdown(records),
            "recent_turns": [self._serialize_recent_turn(r) for r in reversed(records[-10:])],
        }

    async def get_agent_breakdown(self, db: AsyncSession | None = None) -> dict[str, Any]:
        """Aggregate routing breakdown and performance per agent."""
        if db is not None:
            try:
                total_turns = await db.scalar(select(func.count()).select_from(UsageRecord)) or 0
                if total_turns > 0:
                    stmt = (
                        select(
                            UsageRecord.agent_name,
                            func.count().label("count"),
                            func.avg(UsageRecord.total_turn_latency_ms).label("avg_latency"),
                        )
                        .group_by(UsageRecord.agent_name)
                        .order_by(func.count().desc())
                    )
                    rows = (await db.execute(stmt)).all()
                    agents = [
                        {
                            "agent_name": row[0],
                            "count": row[1],
                            "percentage": round((row[1] / total_turns) * 100, 1),
                            "avg_latency_ms": round(float(row[2] or 0.0), 2),
                        }
                        for row in rows
                    ]
                    return {"agents": agents, "total_turns": total_turns}
            except Exception as exc:
                logger.debug("DB query failed in get_agent_breakdown: %s", exc)

        # Fallback to in-memory
        records = list(self._memory_records)
        total_turns = len(records)
        if total_turns == 0:
            return {"agents": [], "total_turns": 0}

        agent_counts: dict[str, list[float]] = {}
        for r in records:
            agent_counts.setdefault(r.agent_name, []).append(r.total_turn_latency_ms)

        agents = []
        for name, latencies in sorted(agent_counts.items(), key=lambda x: len(x[1]), reverse=True):
            count = len(latencies)
            agents.append({
                "agent_name": name,
                "count": count,
                "percentage": round((count / total_turns) * 100, 1),
                "avg_latency_ms": round(sum(latencies) / count, 2),
            })

        return {"agents": agents, "total_turns": total_turns}

    async def get_tool_metrics(self, db: AsyncSession | None = None) -> dict[str, Any]:
        """Aggregate tool usage counts, success/failure rates, and average durations."""
        if db is not None:
            try:
                # Query only records where a tool was invoked
                query = select(UsageRecord).where(UsageRecord.tool_name.isnot(None))
                tool_records = (await db.execute(query)).scalars().all()
                if tool_records:
                    tool_groups: dict[str, list[UsageRecord]] = {}
                    for rec in tool_records:
                        if rec.tool_name:
                            tool_groups.setdefault(rec.tool_name, []).append(rec)

                    tools = []
                    total_calls = len(tool_records)
                    for tool_name, items in tool_groups.items():
                        calls = len(items)
                        success_count = sum(1 for i in items if i.tool_success is True)
                        failure_count = calls - success_count
                        durations = [i.tool_latency_ms for i in items if i.tool_latency_ms is not None]
                        avg_dur = sum(durations) / len(durations) if durations else 0.0
                        tools.append({
                            "tool_name": tool_name,
                            "calls": calls,
                            "success_count": success_count,
                            "failure_count": failure_count,
                            "success_rate": round(success_count / calls, 4) if calls else 0.0,
                            "avg_execution_time_ms": round(avg_dur, 2),
                        })

                    tools.sort(key=lambda t: t["calls"], reverse=True)

                    # Extract desktop actions breakdown
                    desktop_tool_prefixes = ("fast_path:", "open_application", "open_website", "search_web")
                    desktop_items = [
                        t for t in tools
                        if any(t["tool_name"].startswith(p) for p in desktop_tool_prefixes)
                    ]
                    desktop_actions = [
                        {
                            "action": d["tool_name"].removeprefix("fast_path:"),
                            "calls": d["calls"],
                            "success_count": d["success_count"],
                            "failure_count": d["failure_count"],
                            "success_rate": d["success_rate"],
                            "avg_latency_ms": d["avg_execution_time_ms"],
                        }
                        for d in desktop_items
                    ]
                    total_desktop = sum(d["calls"] for d in desktop_actions)

                    return {
                        "tools": tools,
                        "desktop_actions": desktop_actions,
                        "total_tool_calls": total_calls,
                        "total_desktop_actions": total_desktop,
                    }
            except Exception as exc:
                logger.debug("DB query failed in get_tool_metrics: %s", exc)

        # Fallback to in-memory
        records = [r for r in self._memory_records if r.tool_name]
        total_calls = len(records)
        if total_calls == 0:
            return {"tools": [], "total_tool_calls": 0}

        tool_groups: dict[str, list[TurnMetricsData]] = {}
        for r in records:
            if r.tool_name:
                tool_groups.setdefault(r.tool_name, []).append(r)

        tools = []
        for tool_name, items in tool_groups.items():
            calls = len(items)
            success_count = sum(1 for i in items if i.tool_success is True)
            failure_count = calls - success_count
            durations = [i.tool_latency_ms for i in items if i.tool_latency_ms is not None]
            avg_dur = sum(durations) / len(durations) if durations else 0.0
            tools.append({
                "tool_name": tool_name,
                "calls": calls,
                "success_count": success_count,
                "failure_count": failure_count,
                "success_rate": round(success_count / calls, 4) if calls else 0.0,
                "avg_execution_time_ms": round(avg_dur, 2),
            })

        tools.sort(key=lambda t: t["calls"], reverse=True)
        desktop_tool_prefixes = ("fast_path:", "open_application", "open_website", "search_web")
        desktop_items = [
            t for t in tools
            if any(t["tool_name"].startswith(p) for p in desktop_tool_prefixes)
        ]
        desktop_actions = [
            {
                "action": d["tool_name"].removeprefix("fast_path:"),
                "calls": d["calls"],
                "success_count": d["success_count"],
                "failure_count": d["failure_count"],
                "success_rate": d["success_rate"],
                "avg_latency_ms": d["avg_execution_time_ms"],
            }
            for d in desktop_items
        ]
        total_desktop = sum(d["calls"] for d in desktop_actions)

        return {
            "tools": tools,
            "desktop_actions": desktop_actions,
            "total_tool_calls": total_calls,
            "total_desktop_actions": total_desktop,
        }


# Global metrics tracker instance
metrics_tracker = MetricsTracker()
