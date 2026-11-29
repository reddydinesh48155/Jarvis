"""Tests for Admin Analytics API endpoints (Part 9): RBAC protection and telemetry aggregations."""

import pytest
from fastapi.testclient import TestClient

from app.services.metrics import TurnMetricsData, metrics_tracker


def _register_user(client: TestClient, email: str = "admin@test.com", password: str = "Test1234!") -> dict:
    resp = client.post("/auth/register", json={"email": email, "password": password})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _auth_header(token_resp: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {token_resp['access_token']}"}


@pytest.fixture(autouse=True)
def _clear_metrics():
    metrics_tracker.clear_memory_records()
    yield
    metrics_tracker.clear_memory_records()


class TestAnalyticsRBAC:
    def test_unauthenticated_blocked(self, client: TestClient) -> None:
        """Unauthenticated requests must be blocked with 401."""
        assert client.get("/analytics/overview").status_code == 401
        assert client.get("/analytics/agents").status_code == 401
        assert client.get("/analytics/tools").status_code == 401

    def test_non_admin_blocked(self, client: TestClient) -> None:
        """Non-admin authenticated user must receive 403 Forbidden."""
        _register_user(client, "first_admin@test.com")  # First registered user is admin
        user_resp = _register_user(client, "regular_user@test.com")
        headers = _auth_header(user_resp)

        overview_resp = client.get("/analytics/overview", headers=headers)
        assert overview_resp.status_code == 403
        assert "Admin access required" in overview_resp.json()["detail"]

        agents_resp = client.get("/analytics/agents", headers=headers)
        assert agents_resp.status_code == 403

        tools_resp = client.get("/analytics/tools", headers=headers)
        assert tools_resp.status_code == 403

    def test_admin_access_allowed(self, client: TestClient) -> None:
        """Admin authenticated user can access all analytics endpoints."""
        admin_resp = _register_user(client, "admin@test.com")
        headers = _auth_header(admin_resp)

        res = client.get("/analytics/overview", headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert "total_sessions" in data
        assert "total_turns" in data
        assert "avg_latencies" in data
        assert "error_rate" in data

        res = client.get("/analytics/agents", headers=headers)
        assert res.status_code == 200
        assert "agents" in res.json()

        res = client.get("/analytics/tools", headers=headers)
        assert res.status_code == 200
        assert "tools" in res.json()


class TestAnalyticsAggregation:
    @pytest.mark.asyncio
    async def test_overview_aggregation(self, client: TestClient) -> None:
        """Verify overview accurately computes latencies, session counts, and error rates."""
        admin_resp = _register_user(client, "admin@test.com")
        headers = _auth_header(admin_resp)

        # Record sample turns
        await metrics_tracker.record_turn(
            TurnMetricsData(
                session_id="session-1",
                agent_name="coding",
                stt_latency_ms=100.0,
                llm_ttft_ms=180.0,
                llm_latency_ms=400.0,
                tts_latency_ms=200.0,
                total_turn_latency_ms=700.0,
                stt_provider="groq",
                llm_provider="groq",
                tts_provider="piper",
                error_count=0,
            )
        )
        await metrics_tracker.record_turn(
            TurnMetricsData(
                session_id="session-2",
                agent_name="research",
                stt_latency_ms=200.0,
                llm_ttft_ms=220.0,
                llm_latency_ms=600.0,
                tts_latency_ms=300.0,
                total_turn_latency_ms=1100.0,
                stt_provider="groq",
                llm_provider="gemini",
                tts_provider="deepgram",
                error_type="tts_error",
                error_count=1,
            )
        )

        res = client.get("/analytics/overview", headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert data["total_turns"] == 2
        assert data["total_sessions"] == 2
        assert data["total_errors"] == 1
        assert data["error_rate"] == 0.5
        assert data["avg_latencies"]["stt"] == 150.0
        assert data["avg_latencies"]["llm_ttft"] == 200.0
        assert data["avg_latencies"]["llm"] == 500.0
        assert data["avg_latencies"]["tts"] == 250.0
        assert data["avg_latencies"]["total"] == 900.0
        assert data["provider_breakdown"]["llm"] == {"groq": 1, "gemini": 1}
        assert len(data["recent_turns"]) == 2

    @pytest.mark.asyncio
    async def test_agent_breakdown_aggregation(self, client: TestClient) -> None:
        """Verify agent analytics aggregates distribution and latency per specialized agent."""
        admin_resp = _register_user(client, "admin@test.com")
        headers = _auth_header(admin_resp)

        for _ in range(3):
            await metrics_tracker.record_turn(
                TurnMetricsData(agent_name="coding", total_turn_latency_ms=500.0)
            )
        await metrics_tracker.record_turn(
            TurnMetricsData(agent_name="research", total_turn_latency_ms=1000.0)
        )

        res = client.get("/analytics/agents", headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert data["total_turns"] == 4
        agents = data["agents"]
        assert len(agents) == 2

        coding = next(a for a in agents if a["agent_name"] == "coding")
        assert coding["count"] == 3
        assert coding["percentage"] == 75.0
        assert coding["avg_latency_ms"] == 500.0

        research = next(a for a in agents if a["agent_name"] == "research")
        assert research["count"] == 1
        assert research["percentage"] == 25.0
        assert research["avg_latency_ms"] == 1000.0

    @pytest.mark.asyncio
    async def test_tool_metrics_aggregation(self, client: TestClient) -> None:
        """Verify tool analytics reports call volume, success rates, and average durations."""
        admin_resp = _register_user(client, "admin@test.com")
        headers = _auth_header(admin_resp)

        await metrics_tracker.record_turn(
            TurnMetricsData(
                tool_name="web_search",
                tool_success=True,
                tool_latency_ms=120.0,
                total_turn_latency_ms=600.0,
            )
        )
        await metrics_tracker.record_turn(
            TurnMetricsData(
                tool_name="web_search",
                tool_success=False,
                tool_latency_ms=180.0,
                total_turn_latency_ms=700.0,
            )
        )
        await metrics_tracker.record_turn(
            TurnMetricsData(
                tool_name="file_search",
                tool_success=True,
                tool_latency_ms=50.0,
                total_turn_latency_ms=400.0,
            )
        )

        res = client.get("/analytics/tools", headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert data["total_tool_calls"] == 3
        tools = data["tools"]
        assert len(tools) == 2

        web = next(t for t in tools if t["tool_name"] == "web_search")
        assert web["calls"] == 2
        assert web["success_count"] == 1
        assert web["failure_count"] == 1
        assert web["success_rate"] == 0.5
        assert web["avg_execution_time_ms"] == 150.0

        file_s = next(t for t in tools if t["tool_name"] == "file_search")
        assert file_s["calls"] == 1
        assert file_s["success_count"] == 1
        assert file_s["failure_count"] == 0
        assert file_s["success_rate"] == 1.0
        assert file_s["avg_execution_time_ms"] == 50.0
