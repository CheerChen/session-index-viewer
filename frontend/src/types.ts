// Session shapes returned by GET /api/sessions. The `usage` field is
// present when an adapter can derive token/tool metrics (Claude, Codex,
// Devin, Grok). Field semantics differ by source — see usage utils.

export interface SessionUsage {
  input_tokens: number | null;
  output_tokens: number | null;
  cache_read_tokens: number | null;
  cache_creation_tokens: number | null;
  token_scope?: "session" | "branch" | "unknown";
  tool_calls: number;
  user_turns: number;
  messages: number;
  peak_context_tokens: number;
  // Latest measured turn. window is null when the log does not record it
  // and no exact Pi model-table match exists; "pi_config" means the window
  // comes from the current Pi configuration, not from the log.
  latest_context?: {
    tokens: number;
    window: number | null;
    window_source?: "recorded" | "pi_config" | null;
  } | null;
  // Compacted after the latest measured turn: current size is unknown.
  context_pending?: boolean;
  // null: the source does not record compactions reliably. auto is null
  // when the trigger cannot be told apart.
  compactions?: { total: number; auto: number | null } | null;
  latest_cache?: { percent: number; before_compaction: boolean } | null;
  model_ref?: { provider: string; model: string } | null;
  duration_s: number;
  model: string;
}

export interface Session {
  source: "claude" | "codex" | "devin" | "grok" | "pi" | "copilot" | "opencode" | string;
  host: string;
  timestamp: string;
  cwd: string;
  session_id: string;
  title: string;
  first_user: string;
  last_user: string;
  resume_command: string;
  usage: SessionUsage | null;
  // Server sets this false when ~/.Trash is unavailable — the delete UI
  // hides entirely rather than erroring at click time.
  deletable?: boolean;
  // Client that started the session (Codex originator, Claude
  // entrypoint, or a launch-mode label like "copilot -p"). Empty when
  // unknown.
  origin?: string;
  // Server-side verdict: nobody could reply in this session (`-p` /
  // exec runs, ACP/MCP drivers, subagents).
  headless?: boolean;
}

// Toolbar "Turns" filter: maximum user turns a session may have.
// "any" disables the filter; numeric strings mean user_turns <= N.
export type TurnsFilter = "any" | "1" | "2" | "3";

// Toolbar "Origin" filter. Headless sessions are hidden by default.
export type OriginFilter = "interactive" | "all" | "headless";

export type SourceFilter =
  | "all"
  | "claude"
  | "codex"
  | "devin"
  | "grok"
  | "pi"
  | "copilot"
  | "opencode";

// Full-conversation message shape returned by GET /api/session. Only
// devin exposes messages today; other sources can add a page later.
export interface SessionMessage {
  node_id: number;
  role: string;
  content: string;
  created_at?: string;
  thinking?: string;
  tool_call_count?: number;
}

export interface SessionMessages {
  source: string;
  session_id: string;
  total: number;
  page: number;
  page_size: number;
  pages: number;
  messages: SessionMessage[];
}
