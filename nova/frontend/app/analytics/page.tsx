"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

import { useAuth } from "@/hooks/use-auth";
import {
  getAnalyticsOverview,
  getAgentAnalytics,
  getToolAnalytics,
} from "@/lib/api";
import type {
  AnalyticsOverview,
  AgentAnalyticsResponse,
  ToolAnalyticsResponse,
} from "@/types/analytics";

export default function AnalyticsPage() {
  const { user, accessToken, isLoading: isAuthLoading } = useAuth();
  const [overview, setOverview] = useState<AnalyticsOverview | null>(null);
  const [agentData, setAgentData] = useState<AgentAnalyticsResponse | null>(null);
  const [toolData, setToolData] = useState<ToolAnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchAnalytics = async (token: string) => {
    setLoading(true);
    try {
      const [ov, ag, tl] = await Promise.all([
        getAnalyticsOverview(token),
        getAgentAnalytics(token),
        getToolAnalytics(token),
      ]);
      setOverview(ov);
      setAgentData(ag);
      setToolData(tl);
      setError(null);
    } catch (err: any) {
      if (err?.status === 403) {
        setError("Admin access required. This analytics dashboard is restricted to administrators.");
      } else {
        setError(err?.message ?? "Failed to load analytics telemetry.");
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!accessToken) return;
    fetchAnalytics(accessToken);
  }, [accessToken]);

  if (isAuthLoading) {
    return (
      <main className="flex min-h-screen items-center justify-center text-sm text-slate-500">
        Loading...
      </main>
    );
  }

  if (!user || !accessToken) {
    return (
      <main className="flex min-h-screen flex-col items-center justify-center gap-4 text-sm text-slate-500">
        <p>Please sign in to continue.</p>
        <Link href="/login" className="text-accent underline font-medium">Sign in</Link>
      </main>
    );
  }

  const maxLatency = overview
    ? Math.max(
        overview.avg_latencies.stt,
        overview.avg_latencies.llm_ttft ?? 0,
        overview.avg_latencies.llm,
        overview.avg_latencies.tts,
        overview.avg_latencies.tool,
        1
      )
    : 1;

  return (
    <main className="min-h-screen bg-[radial-gradient(circle_at_top_right,_#ddd6fe,_transparent_35%),#f8fafc] px-6 py-10">
      <div className="mx-auto max-w-6xl">
        {/* Header */}
        <header className="mb-8 flex flex-wrap items-center justify-between gap-4">
          <div>
            <Link href="/" className="text-sm text-slate-500 hover:text-slate-700">
              ← Back to Home
            </Link>
            <h1 className="mt-2 text-3xl font-semibold tracking-tight text-ink">
              📊 Observability &amp; Analytics
            </h1>
            <p className="mt-1 text-sm text-slate-500">
              Real-time pipeline latencies, multi-agent distribution, and tool execution reliability.
            </p>
          </div>
          <button
            onClick={() => accessToken && fetchAnalytics(accessToken)}
            disabled={loading}
            className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 shadow-sm hover:bg-slate-50 disabled:opacity-50"
          >
            {loading ? "Refreshing..." : "🔄 Refresh"}
          </button>
        </header>

        {error ? (
          <div className="rounded-2xl border border-red-200 bg-red-50 p-8 text-center">
            <p className="text-sm font-medium text-red-700">{error}</p>
          </div>
        ) : loading && !overview ? (
          <div className="flex items-center justify-center py-20 text-sm text-slate-500">
            Loading analytics telemetry...
          </div>
        ) : (
          <div className="space-y-8">
            {/* KPI Overview Grid */}
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-panel">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">Total Sessions</span>
                <p className="mt-2 text-3xl font-bold text-ink">{overview?.total_sessions ?? 0}</p>
                <span className="mt-1 text-xs text-slate-400">Unique voice sessions</span>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-panel">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">Conversation Turns</span>
                <p className="mt-2 text-3xl font-bold text-ink">{overview?.total_turns ?? 0}</p>
                <span className="mt-1 text-xs text-slate-400">Total round-trips completed</span>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-panel">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">Total Errors</span>
                <p className={`mt-2 text-3xl font-bold ${(overview?.total_errors ?? 0) > 0 ? "text-amber-600" : "text-emerald-600"}`}>
                  {overview?.total_errors ?? 0}
                </p>
                <span className="mt-1 text-xs text-slate-400">Degraded turns captured</span>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-panel">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">Error Rate</span>
                <p className={`mt-2 text-3xl font-bold ${(overview?.error_rate ?? 0) > 0.05 ? "text-amber-600" : "text-emerald-600"}`}>
                  {overview ? `${(overview.error_rate * 100).toFixed(1)}%` : "0.0%"}
                </p>
                <span className="mt-1 text-xs text-slate-400">Of total turns handled</span>
              </div>
            </div>

            {/* Stage Latency Breakdown */}
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-panel">
              <div className="mb-6 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-lg font-semibold text-ink">Average Latency by Stage</h2>
                  <p className="text-xs text-slate-400">Millisecond breakdown of pipeline execution steps</p>
                </div>
                <div className="text-right">
                  <span className="text-xs text-slate-400">Average Turn Total</span>
                  <p className="text-lg font-bold text-ink">{overview?.avg_latencies.total.toFixed(1) ?? "0.0"} ms</p>
                </div>
              </div>

              <div className="space-y-4">
                {[
                  { label: "Speech-to-Text (STT)", val: overview?.avg_latencies.stt ?? 0, color: "bg-blue-500" },
                  { label: "LLM First Token (TTFT)", val: overview?.avg_latencies.llm_ttft ?? 0, color: "bg-cyan-500" },
                  { label: "LLM Completion Total", val: overview?.avg_latencies.llm ?? 0, color: "bg-indigo-500" },
                  { label: "Tool Execution", val: overview?.avg_latencies.tool ?? 0, color: "bg-amber-500" },
                  { label: "Text-to-Speech (TTS)", val: overview?.avg_latencies.tts ?? 0, color: "bg-emerald-500" },
                ].map((item) => {
                  const pct = Math.min(Math.round((item.val / maxLatency) * 100), 100);
                  return (
                    <div key={item.label} className="space-y-1">
                      <div className="flex justify-between text-xs">
                        <span className="font-medium text-slate-600">{item.label}</span>
                        <span className="font-mono text-slate-500">{item.val.toFixed(1)} ms</span>
                      </div>
                      <div className="h-2 w-full rounded-full bg-slate-100 overflow-hidden">
                        <div
                          className={`h-full rounded-full ${item.color} transition-all duration-500`}
                          style={{ width: `${Math.max(pct, 2)}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Provider Routing & Recent Turns */}
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-panel">
              <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-lg font-semibold text-ink">Active Provider Routing &amp; Recent Turns</h2>
                  <p className="text-xs text-slate-400">
                    Stage-by-stage provider counts (including automatic failovers) and per-turn latencies
                  </p>
                </div>
              </div>

              <div className="mb-6 grid gap-4 sm:grid-cols-3">
                {(["stt", "llm", "tts"] as const).map((stage) => {
                  const counts = overview?.provider_breakdown?.[stage] ?? {};
                  const entries = Object.entries(counts);
                  return (
                    <div key={stage} className="rounded-xl border border-slate-100 bg-slate-50/70 p-4">
                      <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                        {stage.toUpperCase()} Providers
                      </span>
                      {entries.length === 0 ? (
                        <p className="mt-2 text-xs text-slate-400">No provider telemetry recorded yet</p>
                      ) : (
                        <div className="mt-2 flex flex-wrap gap-2">
                          {entries.map(([prov, count]) => (
                            <span
                              key={prov}
                              className="inline-flex items-center gap-1.5 rounded-full bg-white px-2.5 py-1 text-xs font-medium text-ink shadow-sm ring-1 ring-slate-200"
                            >
                              <span className="font-mono">{prov}</span>
                              <span className="rounded-full bg-indigo-50 px-1.5 text-[11px] font-semibold text-indigo-700">
                                {count}
                              </span>
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>

              {overview?.recent_turns && overview.recent_turns.length > 0 && (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-100 font-semibold uppercase text-slate-400">
                      <tr>
                        <th className="pb-2">Agent</th>
                        <th className="pb-2">STT</th>
                        <th className="pb-2">LLM</th>
                        <th className="pb-2 text-right">LLM TTFT</th>
                        <th className="pb-2">TTS</th>
                        <th className="pb-2 text-right">Total</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-50 text-slate-600">
                      {overview.recent_turns.map((turn, idx) => (
                        <tr key={`${turn.session_id ?? "turn"}-${idx}`} className="hover:bg-slate-50/50">
                          <td className="py-2 font-medium text-ink">{turn.agent_name}</td>
                          <td className="py-2 font-mono">
                            {turn.stt_provider ?? "-"}
                            {turn.stt_latency_ms != null ? ` (${turn.stt_latency_ms.toFixed(0)}ms)` : ""}
                          </td>
                          <td className="py-2 font-mono">{turn.llm_provider ?? "-"}</td>
                          <td className="py-2 text-right font-mono">
                            {turn.llm_ttft_ms != null ? `${turn.llm_ttft_ms.toFixed(0)} ms` : "-"}
                          </td>
                          <td className="py-2 font-mono">
                            {turn.tts_provider ?? "-"}
                            {turn.tts_latency_ms != null ? ` (${turn.tts_latency_ms.toFixed(0)}ms)` : ""}
                          </td>
                          <td className="py-2 text-right font-mono text-ink">
                            {turn.total_turn_latency_ms.toFixed(0)} ms
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            {/* Two Column Grid: Agents Breakdown & Tool Execution Metrics */}
            <div className="grid gap-8 lg:grid-cols-2">
              {/* Agent Routing Breakdown */}
              <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-panel">
                <h2 className="text-lg font-semibold text-ink">Multi-Agent Routing</h2>
                <p className="mb-4 text-xs text-slate-400">Distribution of requests across specialized agents</p>

                {(!agentData || agentData.agents.length === 0) ? (
                  <p className="py-8 text-center text-sm text-slate-400">No agent routing records captured yet.</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-sm">
                      <thead className="border-b border-slate-100 text-xs font-semibold uppercase text-slate-400">
                        <tr>
                          <th className="pb-2">Agent</th>
                          <th className="pb-2 text-right">Turns</th>
                          <th className="pb-2 text-right">Share</th>
                          <th className="pb-2 text-right">Avg Latency</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-50 text-slate-600">
                        {agentData.agents.map((ag) => (
                          <tr key={ag.agent_name} className="hover:bg-slate-50/50">
                            <td className="py-2.5 font-medium text-ink">{ag.agent_name}</td>
                            <td className="py-2.5 text-right font-mono text-xs">{ag.count}</td>
                            <td className="py-2.5 text-right">
                              <span className="inline-block rounded-full bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-700">
                                {ag.percentage}%
                              </span>
                            </td>
                            <td className="py-2.5 text-right font-mono text-xs text-slate-500">{ag.avg_latency_ms.toFixed(1)} ms</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Tool Execution Metrics */}
              <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-panel">
                <h2 className="text-lg font-semibold text-ink">Tool Usage &amp; Reliability</h2>
                <p className="mb-4 text-xs text-slate-400">Execution success rates and durations across tools</p>

                {(!toolData || toolData.tools.length === 0) ? (
                  <p className="py-8 text-center text-sm text-slate-400">No tool invocations recorded yet.</p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-sm">
                      <thead className="border-b border-slate-100 text-xs font-semibold uppercase text-slate-400">
                        <tr>
                          <th className="pb-2">Tool</th>
                          <th className="pb-2 text-right">Calls</th>
                          <th className="pb-2 text-right">Success Rate</th>
                          <th className="pb-2 text-right">Avg Exec</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-50 text-slate-600">
                        {toolData.tools.map((t) => {
                          const ratePct = (t.success_rate * 100).toFixed(0);
                          const isHigh = t.success_rate >= 0.9;
                          return (
                            <tr key={t.tool_name} className="hover:bg-slate-50/50">
                              <td className="py-2.5 font-mono text-xs font-medium text-ink">{t.tool_name}</td>
                              <td className="py-2.5 text-right font-mono text-xs">{t.calls}</td>
                              <td className="py-2.5 text-right">
                                <span
                                  className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${
                                    isHigh ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"
                                  }`}
                                >
                                  {ratePct}%
                                </span>
                              </td>
                              <td className="py-2.5 text-right font-mono text-xs text-slate-500">
                                {t.avg_execution_time_ms.toFixed(1)} ms
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>

            {/* Desktop Actions (JARVIS Mode) Breakdown */}
            <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-panel">
              <div className="mb-4 flex items-center justify-between">
                <div>
                  <h2 className="text-lg font-semibold text-ink">🖥️ Desktop Actions Telemetry (JARVIS Mode)</h2>
                  <p className="text-xs text-slate-400">
                    Execution counts, success rates, and round-trip dispatch latency across desktop action types
                  </p>
                </div>
              </div>

              {(!toolData?.desktop_actions || toolData.desktop_actions.length === 0) ? (
                <div className="rounded-xl border border-dashed border-slate-200 py-8 text-center text-sm text-slate-400">
                  No desktop actions recorded yet. Invocations from the desktop companion or fast-path will appear here.
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-slate-100 text-xs font-semibold uppercase text-slate-400">
                      <tr>
                        <th className="pb-2">Action Type</th>
                        <th className="pb-2 text-right">Calls</th>
                        <th className="pb-2 text-right">Success</th>
                        <th className="pb-2 text-right">Failures</th>
                        <th className="pb-2 text-right">Success Rate</th>
                        <th className="pb-2 text-right">Avg Latency</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-50 text-slate-600">
                      {toolData.desktop_actions.map((act) => {
                        const ratePct = (act.success_rate * 100).toFixed(0);
                        const isHigh = act.success_rate >= 0.9;
                        return (
                          <tr key={act.action} className="hover:bg-slate-50/50">
                            <td className="py-2.5 font-mono text-xs font-medium text-ink">
                              {act.action}
                            </td>
                            <td className="py-2.5 text-right font-mono text-xs">{act.calls}</td>
                            <td className="py-2.5 text-right font-mono text-xs text-emerald-600">
                              {act.success_count}
                            </td>
                            <td className="py-2.5 text-right font-mono text-xs text-amber-600">
                              {act.failure_count}
                            </td>
                            <td className="py-2.5 text-right">
                              <span
                                className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${
                                  isHigh ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"
                                }`}
                              >
                                {ratePct}%
                              </span>
                            </td>
                            <td className="py-2.5 text-right font-mono text-xs text-slate-500">
                              {act.avg_latency_ms.toFixed(1)} ms
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </main>
  );
}
