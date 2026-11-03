export interface DesktopSettings {
  desktop_actions_enabled: boolean;
  wake_word_enabled: boolean;
  wake_word: string;
}

export interface UpdateDesktopSettings {
  desktop_actions_enabled?: boolean;
  wake_word_enabled?: boolean;
  wake_word?: string;
}

export interface DesktopAllowlistEntry {
  display_name: string;
  aliases: string[];
  command?: string;
}

export interface DesktopAllowlist {
  applications: Record<string, DesktopAllowlistEntry>;
  sites: Record<string, DesktopAllowlistEntry>;
  note: string;
}

export type DesktopActionState =
  | "requested"
  | "awaiting_confirmation"
  | "approved"
  | "denied"
  | "opened"
  | "failed"
  | "companion_offline";

export interface DesktopAction {
  id: string;
  tool_name: string;
  action: string;
  target: string;
  label?: string;
  input_params: Record<string, unknown>;
  success: boolean;
  status: DesktopActionState;
  error?: string | null;
  execution_time_ms?: number | null;
  created_at: string;
}

export interface DesktopActionsListResponse {
  actions: DesktopAction[];
  total: number;
  limit: number;
  offset: number;
}

export interface CompanionPresence {
  online: boolean;
  version?: string;
  os?: string;
  lastSeen?: Date | null;
}
