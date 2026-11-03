export interface LatencyBreakdown {
  stt: number;
  llm: number;
  tts: number;
  tool: number;
  total: number;
}

export interface AnalyticsOverview {
  total_sessions: number;
  total_turns: number;
  avg_latencies: LatencyBreakdown;
  error_rate: number;
  total_errors: number;
}

export interface AgentMetric {
  agent_name: string;
  count: number;
  percentage: number;
  avg_latency_ms: number;
}

export interface AgentAnalyticsResponse {
  agents: AgentMetric[];
  total_turns: number;
}

export interface ToolMetric {
  tool_name: string;
  calls: number;
  success_count: number;
  failure_count: number;
  success_rate: number;
  avg_execution_time_ms: number;
}

export interface DesktopActionMetric {
  action: string;
  calls: number;
  success_count: number;
  failure_count: number;
  success_rate: number;
  avg_latency_ms: number;
}

export interface ToolAnalyticsResponse {
  tools: ToolMetric[];
  desktop_actions?: DesktopActionMetric[];
  total_tool_calls: number;
  total_desktop_actions?: number;
}
