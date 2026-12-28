declare global { interface Window { savePreference(key:string, value:string):void } }
export type StatusState = "working" | "repeating" | "waiting" | "done" | "failed" | "unknown";

export interface CanvasStatus {
  state: StatusState;
  reason: string;
  at: string | null;
  evidence: Record<string, unknown>;
}

export interface CanvasSession {
  terminalId?: string;
  terminalCursor?: number;
  pendingUsage?: boolean;
  openTerminal?: () => void;
  id: string;
  source: string;
  source_label: string;
  project_key: string;
  project_name: string;
  title: string;
  agent_name: string;
  status: CanvasStatus;
  model: string | null;
  latest_action: string;
  created_at: string | null;
  updated_at: string | null;
  ended_at: string | null;
  context_used?:number | null;
  context_limit?:number | null;
  compactions?:number;
  duration_seconds: number | null;
  requests: number;
  request_times?: (number | null)[];
  tool_count: number;
  tool_errors: number;
  recent_tools: [string, string][];
  input_tokens: number | null;
  cached_input_tokens: number | null;
  output_tokens: number | null;
  total_tokens: number;
  cost_usd: number | null;
  treeCost?: string;
  cost_basis: string;
  revision: number;
  is_subagent: boolean;
  parent_id: string | null;
  relationship_evidence: string | null;
}

export interface CanvasSource {
  key: string;
  label: string;
  sessions: number;
  available: boolean;
  note: string | null;
  error: string | null;
}

export interface CanvasSnapshot {
  generated_at: string;
  mode: string;
  latest?: string;
  sessions: CanvasSession[];
  sources: CanvasSource[];
  coverage_note: string | null;
  relationship_note: string;
  limits: Record<string, unknown>;
}

export interface Filters {
  source: string;
  project: string;
  status: string;
  range: string;
  search: string;
}

export interface CanvasController {
  setActive(active: boolean): void;
  updateSnapshot(snapshot: CanvasSnapshot): void;
}

export const EMPTY_FILTERS: Filters = {
  source: "all",
  project: "all",
  status: "all",
  range: "today",
  search: "",
};
