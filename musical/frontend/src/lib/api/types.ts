




export type AuthConfig =
  | { type: "none" }
  | { type: "token"; token: string }
  | { type: "basic"; username: string; password: string };


export interface ServerEntry {

  id: string;
  name: string;

  baseUrl: string;
  auth: AuthConfig;

  createdAt: string;
}


export interface Paged<T> {
  items: T[];
  total: number;
}


export type PromptBlock =
  | { type: "text"; text: string }
  | { type: "resource_link"; uri: string; name: string };


export interface TurnParams {
  provider?: string;
  workdir?: string;
  agent?: string;
  thought_level?: string;

  model?: string;
  conductor_template?: string;
  auto_choose_enabled?: boolean;

  text?: string;

  prompt?: PromptBlock[];
}


export interface MessageItem {
  id: number;
  turn_id: string;
  session_id: string;
  message_id: string;
  role: "user" | "assistant" | "reasoning" | "system";
  subagent: string | null;
  origin: string;
  content: unknown[];
  text: string;
  synthetic_message_id: boolean;
  started_at: string;
  ended_at: string | null;
  /** Job that produced the message; null for turn-level and legacy rows. */
  job_id?: string | null;
  /** Agent request resolved by this human response; null for other messages and older rows. */
  request_id?: string | null;
}


export type TurnUsage = Record<string, number> | null;


export interface Turn {
  turn_id: string;
  session_id: string;
  provider: string | null;
  agent: string | null;
  thought_level: string | null;

  model: string | null;
  auto_choose_enabled?: boolean;
  workdir: string;
  status: string;
  stop_reason: string | null;
  exit_code: number | null;
  baton_instance: string | null;
  baton_version: string | null;
  agent_session_id: string | null;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  usage: TurnUsage;
  prompt_summary: string | null;
  open_tool_calls: unknown[] | null;

  mode: string;
  template_name: string | null;

  template_version: number | null;
  response: string | null;
  resumed_from: string | null;
  wait_kind: "declared" | "agent_question" | null;
  waiting_request: WaitingRequest | null;

  steps_total: number;
}


export interface OptionDetail {
  label: string;
  description: string;
}



export interface RequestQuestion {
  header: string;
  question: string;
  options: string[];

  multiSelect?: boolean;

  optionDetails?: OptionDetail[];
}




export interface WaitingRequest {
  kind: string;
  title: string;
  description: string;
  options: string[];
  questions?: RequestQuestion[];

  inputs?: { name: string; content: string; prompt_title?: string }[];


  phase?: string;



  request_id?: string;
}


export interface Job {
  job_id: string;
  turn_id: string;
  session_id: string;
  kind: string;
  step_id: string | null;
  iteration: number | null;
  seq: number | null;
  provider: string | null;
  agent: string | null;
  conversation: string | null;
  status: string;
  exit_code: number | null;
  error_code: string | null;
  error_message: string | null;
  output: unknown;
  usage: TurnUsage;
  format_retry_count: number | null;
  duration_ms: number | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
  wait_kind: "declared" | "agent_question" | null;
  waiting_request: WaitingRequest | null;

  inputs: { name: string; present: boolean }[] | null;





  attempt_no: number | null;
  previous_job_id: string | null;





  step_type?: string | null;




  execution_revision?: number;

  input_availability?: string;

  execution_summary?: ExecutionSummary | null;
  /** True when a saved completed transition proves the step data is ready to read. */
  execution_data_ready?: boolean;
}



export type ExecutionSummary =
  | (ExecutionSummaryBase & {
      type: "agent" | "formatter";
      latest_prompt_record_index: number | null;
      prompt_state: "prepared" | "dispatch_attempted" | "unavailable" | "legacy";
      repair_count: number | null;
      input_count: number | null;
    })
  | (ExecutionSummaryBase & {
      type: "human";
      request_record_index: number | null;
      phase: "choice" | "input" | null;
      request_preview: string | null;
      request_preview_truncated: boolean;
      answer_source: string | null;
      answer_preview: string | null;
      answer_preview_truncated: boolean;
      outcome:
        | "answered"
        | "selected_automatically"
        | "waiting_choice"
        | "waiting_input"
        | "cancelled"
        | "terminated"
        | "unavailable"
        | null;
    })
  | (ExecutionSummaryBase & {
      type: "for_each";
      source_name: string | null;
      source_version: string | null;
      index: number | null;
      total: number | null;
      has_item: boolean | null;
    })
  | (ExecutionSummaryBase & {
      type: "loop_count_detector";
      watch: string | null;
      limit: number | null;
      count: number | null;
      reached: boolean | null;
    })
  | (ExecutionSummaryBase & {
      type: "auto_reply";
      max_reply_count: number | null;
      replied_count_before: number | null;
      replied_count_after: number | null;
      auto_reply: boolean | null;
      step_response: string | null;
    })
  | (ExecutionSummaryBase & { type: "unknown" });


export interface ExecutionSummaryBase {
  /** agent / formatter / human / for_each / loop_count_detector / auto_reply / unknown */
  type: string;
  /** recorded / legacy / unavailable */
  availability: string;
}


export interface ExecutionRecord {
  job_id: string;
  record_index: number;
  record_type: string;
  created_at: string;
  payload: Record<string, unknown>;
}


export interface ExecutionRecordsPage {
  items: ExecutionRecord[];
  next_after: number;
  has_more: boolean;
  revision: number;

  legacy: {
    source: string;
    initial_prompt: { blocks: unknown[]; redactions: unknown[] } | null;
    initial_prompt_unavailable_reason?: string;
    corrections: { ordinal: number; text: string; completeness: string; redactions: unknown[] }[];
  } | null;
}


export interface Artifact {
  turn_id: string;
  session_id: string;
  name: string;
  job_id: string;
  formatted: boolean;
  format: unknown;
  update_mode: string;
  consume: string;
  consumed_at?: string;
  content: string;
  created_at: string;
}


export interface TransitionRecord {
  id: number;
  from_job_id: string;
  step_id: string;
  matched: number | null;
  detail: unknown;
  next_step_id: string | null;
  created_at: string;
}


export interface ToolCall {
  turn_id: string;
  tool_call_id: string;
  session_id: string;
  /** Job that emitted the tool snapshot; null for legacy events. */
  job_id?: string | null;

  subagent: string | null;

  title: string | null;
  name: string | null;
  kind: string | null;
  action: string;
  targets: unknown;
  status: string;
  background: boolean;
  content: unknown;
  locations: unknown;
  started_at: string | null;
  ended_at: string | null;
  raw?: unknown;
}


export interface StoredEvent {
  seq: number;
  event_id: string;
  turn_id: string;
  session_id: string;
  event: string;
  ts: string;
  job_id?: string | null;
  step_id?: string | null;
  payload: unknown;
}


export interface SessionItem {
  session_id: string;
  title: string;
  default_provider: string | null;
  default_workdir: string | null;

  default_model: string | null;
  created_at: string;
  updated_at: string;

  active_turn: Turn | null;





  last_turn_status?: string | null;





  last_turn_created_at?: string | null;






  waiting_human?: boolean;






  first_template_name?: string | null;
}


export interface SessionDetail extends SessionItem {
  queued_count: number;
}


export interface QueueItem {
  queue_id: string;
  session_id: string;
  created_at: string;
  provider: string | null;
  agent: string | null;
  thought_level: string | null;

  model: string | null;
  workdir: string;
  prompt: PromptBlock[];
  conductor_template: { name: string } | null;
  auto_choose_enabled?: boolean;
  preferred: boolean;
}


export interface HealthInfo {
  status: string;
  version: string;
  protocol: number;
  baton_version: string;
}

/** GET / PUT /api/settings/webroot response (api.md §12.5): the current static directory and the startup directory. */
export interface WebrootSettings {
  /** The directory static requests currently read (in-process; a restart restores the startup directory). */
  path: string;
  /** The startup directory: never changes in this process; Reset submits it as a plain path. */
  startup_path: string;
}


export interface ProviderSummary {
  provider: string;
  ok: boolean;
  collected_at: string | null;
}


export interface MetadataModelEntry {
  id: string;
  provider_id: string;
  model_id: string;
  name: string;
  default?: boolean;
  variants: unknown[];
  source: string;
}

export interface MetadataAgentEntry {
  id: string;
  name: string;
  kind: string;
  description: string;
  source: string;
  default?: boolean;
}

export interface MetadataSkillEntry {
  id: string;
  name: string;
  description: string;
  source: string;
}

export interface MetadataCommandEntry {
  name: string;
  description: string;
  source: string;
}

export interface MetadataThoughtLevelEntry {
  value: string;
  name: string;
  source: string;
  default?: boolean;
}


export interface MetadataProviderEntry {
  provider: string;
  ok: boolean;

  config_layout?: {
    agents_md?: { path: string; write_mode: string } | null;
    mcp?: { path: string; write_mode: string; format: string; key_path: string[] } | null;
    skills?: { path: string; write_mode: string } | null;
    agents?: { path: string; write_mode: string } | null;
  } | null;

  agent: { name: string; version: string | null } | null;
  scope: { mode: string; workdir: string | null };
  duration_ms: number | null;
  models?: MetadataModelEntry[];
  agents?: MetadataAgentEntry[];
  skills?: MetadataSkillEntry[];
  commands?: MetadataCommandEntry[];
  thought_levels?: MetadataThoughtLevelEntry[];
  warnings?: string[];
  error?: { code: string; message: string };
}




export interface MetadataEnvelope {
  baton_version?: string;
  generated_at: string;
  providers: MetadataProviderEntry[];
  collecting?: string[];
}


export interface Template {
  name: string;
  body: Record<string, unknown>;
  created_at: string;
  updated_at: string;

  warnings: string[];
  /** The canvas captured in the same read as body; null when it has never been saved. */
  canvas?: Record<string, unknown> | null;
  affected_parents?: string[];
  replayed?: boolean;
  /** False only when an idempotent replay succeeded earlier but its saved name no longer exists. */
  current?: boolean;
  committed?: boolean;
  operation?: "save";
}



export interface TemplateCanvasResource {
  name: string;
  canvas: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}


export interface FsListResponse {
  path: string;
  parent: string | null;
  entries: FsEntry[];
  truncated: boolean;
}

export interface FsEntry {
  name: string;
  type: "dir" | "file";
  size: number | null;
  modified_at: string;
}


export interface FsContentResponse {
  path: string;
  name: string;
  size: number;
  binary: boolean;
  encoding: string | null;
  lines: number;
  truncated: boolean;
  content: string | null;
}


export interface StatsResponse {

  turns: { count: number; prev_count: number; delta_pct: number | null };
  jobs: { count: number; formatter_count: number };
  tokens: {
    input: number;
    output: number;
    cache_read: number;
    cache_write: number;
    reasoning_output: number;
    total: number;
    available: boolean;
  };
  sessions: { total: number; active: number; waiting: number };
  daily_turns: { date: string; count: number }[];
  provider_share: { provider: string; tokens: number; pct: number }[];
  range?: { start: string; end: string };
  coverage?: { turns: number; reported_turns: number };
  provider_tokens?: (TokenBreakdown & { provider: string })[];
  daily_tokens?: (TokenBreakdown & { date: string; providers: (TokenBreakdown & { provider: string })[] })[];
  trend_history?: (TokenBreakdown & { date: string })[];
  outcomes: { status: string; count: number; pct: number }[];
  generated_at?: string;
  timing?: StatsTiming;
}


export interface TokenBreakdown {
  input: number;
  output: number;
  cache_read: number;
  cache_write: number;
  reasoning_output: number;
  total: number;
  reported_turns: number;
}

export interface StatsTimingSummary {
  count: number;
  wall_ms: number;
  tool_ms: number;
  human_ms: number;
  agent_ms: number;
  mean_wall_ms: number | null;
  p50_wall_ms: number | null;
  p95_wall_ms: number | null;
}

export interface StatsTimingHistogram {
  metric: "wall" | "tool" | "human" | "agent";
  count: number;
  zero_count: number;
  p50_ms: number | null;
  p95_ms: number | null;
  bins: { lower_ms: number; upper_ms: number | null; count: number }[];
}

export interface StatsTiming {
  version: 1;
  available: boolean;
  coverage: {
    ended_turns: number;
    samples: number;
    incomplete_turns: number;
    interrupted_turns: number;
    unreported_turns: number;
    in_progress_turns: number;
  };
  summary: StatsTimingSummary;
  daily: ({
    date: string;
    ended_turns: number;
    unreported_turns: number;
    incomplete_turns: number;
    interrupted_turns: number;
  } & { summary: StatsTimingSummary })[];
  histograms: StatsTimingHistogram[];
}


export interface UploadItem {
  name: string;
  size: number;
  uri: string;
}


export interface UploadResponse {
  items: UploadItem[];
}
