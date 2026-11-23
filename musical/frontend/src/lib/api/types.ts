// 数据层的共享类型：服务器条目（本地清单里的条目）、鉴权配置、分页信封，
// 以及 api.md 各章节的响应类型。字段以 podium/docs/api.md（S6 定稿）与
// podium 实际序列化（serializers.py / api/serializers.py）为准。

/** 服务器鉴权配置（§3.3-③：凭证按设计存浏览器本地）。 */
export type AuthConfig =
  | { type: "none" }
  | { type: "token"; token: string }
  | { type: "basic"; username: string; password: string };

/** 浏览器本地维护的服务器清单条目（存 localStorage 键 conductor.servers）。 */
export interface ServerEntry {
  /** 本地生成的标识（srv_ 前缀），多服务器缓存隔离与路由 server 参数都用它 */
  id: string;
  name: string;
  /** 形如 http://127.0.0.1:4099，不含尾斜杠 */
  baseUrl: string;
  auth: AuthConfig;
  /** ISO 8601 时间，条目创建时刻 */
  createdAt: string;
}

/** 列表接口统一分页信封（api.md §1.3）。 */
export interface Paged<T> {
  items: T[];
  total: number;
}

/** prompt 块（api.md §4.1：仅允许 text / resource_link 两类；resource_link 的 name 是附件原始文件名，来自上传响应，旧客户端不带时服务端不拒绝）。 */
export type PromptBlock =
  | { type: "text"; text: string }
  | { type: "resource_link"; uri: string; name: string };

/** 发布参数（创建会话 §4.1 / 追加 turn §4.2 共用，缺省字段省略）。 */
export interface TurnParams {
  provider?: string;
  workdir?: string;
  agent?: string;
  thought_level?: string;
  /** 模型（metadata models 条目 id）；仅单一 turn 生效，编排 turn 不下发（Issue #21） */
  model?: string;
  conductor_template?: string;
  auto_choose_enabled?: boolean;
  /** text 便捷形态；与 prompt 二选一 */
  text?: string;
  /** prompt 结构化块形态；与 text 二选一 */
  prompt?: PromptBlock[];
}

/** 消息条目（api.md §5：历史接口与 message 推送帧同形态）。 */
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

/** turn 用量汇总（api.md §4.2b：键集合随 provider 而定，agent 未上报时整体为 null）。 */
export type TurnUsage = Record<string, number> | null;

/** turn 详情（api.md §4.2b / §5：turn 行全量序列化）。 */
export interface Turn {
  turn_id: string;
  session_id: string;
  provider: string | null;
  agent: string | null;
  thought_level: string | null;
  /** 解析后的模型（单一 turn；编排 turn 恒 null，Issue #21） */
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
  /** 已废弃标注：迁移期保留，模式区分由编排标识承载 */
  mode: string;
  template_name: string | null;
  /** 已废弃（Issue #82）：模板版本号已删除，podium 旧库列保留为占位，恒 null */
  template_version: number | null;
  response: string | null;
  resumed_from: string | null;
  wait_kind: "declared" | "agent_question" | null;
  waiting_request: WaitingRequest | null;
  /** 步骤总数 m（§4.2b）；简单 turn 恒为 1 */
  steps_total: number;
}

/** 选项说明（与 options 按出现顺序对位；无说明的条目缺省，Issue #102）。 */
export interface OptionDetail {
  label: string;
  description: string;
}

/** 多问题请求里的单个问题（api.md §4.2f；Issue #102 增补逐问 multiSelect
 * 与 optionDetails——多选问题渲染为可多选，选项说明随选项展示）。 */
export interface RequestQuestion {
  header: string;
  question: string;
  options: string[];
  /** 多选问题：true 时选项可多选（提交的 choice 是数组） */
  multiSelect?: boolean;
  /** 选项说明（按 label 对位；只含有说明的选项） */
  optionDetails?: OptionDetail[];
}

/** 等待中的人工请求原文（api.md §4.2f）。
 * questions 只在多问题请求带值（各问的选项不混在一起，按组渲染、逐问应答）；
 * 单问题请求缺省——title / description / options 承载全部。 */
export interface WaitingRequest {
  kind: string;
  title: string;
  description: string;
  options: string[];
  questions?: RequestQuestion[];
  /** 声明等待的输入快照（进入等待时读到的 key 与值，人工确认时直接看到） */
  inputs?: { name: string; content: string; prompt_title?: string }[];
  /** 两段式 human 步骤的等待阶段（Issue #219）：choice = 选择段（点选项提交
   *  verdict），input = 补充文本段（主输入区接管提交 text）。单段等待缺省。 */
  phase?: string;
  /** baton 侧请求编号（Issue #226）：agent 提问等待携带、用于把等待与其
   *  human_request 记录绑定（编号一致才按「等待中」渲染）；declared 等待没有
   *  baton 侧请求，恒为空字符串。旧版 podium 不发该字段（undefined）。 */
  request_id?: string;
}

/** job 条目（api.md §4.2c；列表与 WS job 帧同源）。 */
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
  /** 本次装配读到的输入快照（哪些 key 读到 / 缺失；无装配的 job 为 null） */
  inputs: { name: string; present: boolean }[] | null;
  /**
   * 多 provider 候选的尝试序号（agent 步骤的一次进入内 1 起计；重入步骤重新
   * 从 1 开始）；previous_job_id 指向本次尝试所接替的那次失败尝试。其余
   * kind 的 job 与旧数据两列为 null（读作非候选尝试）。
   */
  attempt_no: number | null;
  previous_job_id: string | null;
  /**
   * 模板步骤类型（agent / human / for_each / loop_count_detector / auto_reply）。
   * 旧数据该列为 null；formatter job 的 kind 即类型（恒 null）。旧服务端不发该字段
   * （undefined）。
   */
  step_type?: string | null;
  /**
   * 该 job 的执行记录最大 record_index（旧数据为 0；旧服务端不发）。时间线
   * 抽屉据此做增量刷新：数值变大才有新记录可读。
   */
  execution_revision?: number;
  /** 输入可用性：recorded / legacy / unavailable（旧服务端不发）。 */
  input_availability?: string;
  /** 各类型的执行摘要（旧服务端不发；字段契约见 podium api.md §4.2）。 */
  execution_summary?: ExecutionSummary | null;
  /** True when a saved completed transition proves the step data is ready to read. */
  execution_data_ready?: boolean;
}

/** 执行摘要（api.md §4.2）：按 summary.type 分形的只读事实，不含输入全文。
 *  无历史证据的字段为 null，不用 0 / false 顶替未知值。 */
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

/** 执行摘要公共字段。 */
export interface ExecutionSummaryBase {
  /** agent / formatter / human / for_each / loop_count_detector / auto_reply / unknown */
  type: string;
  /** recorded / legacy / unavailable */
  availability: string;
}

/** 一条执行记录（api.md §4.2；payload 形状随 record_type 变化，原样透传）。 */
export interface ExecutionRecord {
  job_id: string;
  record_index: number;
  record_type: string;
  created_at: string;
  payload: Record<string, unknown>;
}

/** 执行记录分页（api.md §4.2）。legacy 仅在无记录 job 的首页出现。 */
export interface ExecutionRecordsPage {
  items: ExecutionRecord[];
  next_after: number;
  has_more: boolean;
  revision: number;
  /** 历史输入（job 列表的初次 prompt + hint 纠正；仅旧数据首页非 null）。 */
  legacy: {
    source: string;
    initial_prompt: { blocks: unknown[]; redactions: unknown[] } | null;
    initial_prompt_unavailable_reason?: string;
    corrections: { ordinal: number; text: string; completeness: string; redactions: unknown[] }[];
  } | null;
}

/** 产物条目（api.md §4.2c）。 */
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

/** 转移评估记录（api.md §4.2c，W8）。 */
export interface TransitionRecord {
  id: number;
  from_job_id: string;
  step_id: string;
  matched: number | null;
  detail: unknown;
  next_step_id: string | null;
  created_at: string;
}

/** 工具调用快照（api.md §5；显式 include=raw 才含 raw 字段）。 */
export interface ToolCall {
  turn_id: string;
  tool_call_id: string;
  session_id: string;
  /** Job that emitted the tool snapshot; null for legacy events. */
  job_id?: string | null;
  /** 归属子代理名（null = 主 agent，api.md §5 / Issue #51 阶段 B） */
  subagent: string | null;
  /** 标题 / 名称 / 类型：baton 未上报时可为 null（podium 原样透传） */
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

/** 原始事件条目（api.md §5 的 events 接口；客户端补洞的去重依据）。 */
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

/** 会话列表项（api.md §4.3；列表不含 queued_count，详情才带）。 */
export interface SessionItem {
  session_id: string;
  title: string;
  default_provider: string | null;
  default_workdir: string | null;
  /** 会话缺省模型（Issue #21；追加 turn 省略 model 时服务端回退到它） */
  default_model: string | null;
  created_at: string;
  updated_at: string;
  /** 在途 turn 快照或 null（列表与详情同口径） */
  active_turn: Turn | null;
  /**
   * 该会话最新一条 turn 的 status（服务端权威读数，api.md §4.3，Issue #12）：
   * 有在途即在途 turn 的 status，无在途即最后一条终态 turn 的 status；无 turn 为 null。
   * 老版本 podium 不返回该字段（undefined），圆点推导退回 active_turn 旧口径作为备用。
   */
  last_turn_status?: string | null;
  /**
   * 该会话最新一条 turn 的发布时刻（api.md §4.3，即最后一次给该会话输入的时间；
   * turn 结束不刷新它，与 updated_at 是两种读法）。侧栏按它做「最后输入时间」排序；
   * 老版本 podium 不返回该字段（undefined），排序退回打开时间作为备用。
   */
  last_turn_created_at?: string | null;
  /**
   * 在途 turn 正在等待人工（api.md §4.3：存在 waiting_human 状态的 step job 时为
   * true，缺省表示否）。turn 行在等待期间保持 running，状态列表达不出等待，圆点的
   * 等待圆环（wait）以这个字段为服务端读数；老版本 podium 不返回该字段（undefined）
   * 时等待态不可见，圆点退回在途实心橙点。
   */
  waiting_human?: boolean;
  /**
   * 该会话第一个 turn 的模板名（api.md §4.3，Issue #115；无携带模板的 turn 为
   * null）。模板模式会话的 default_provider 恒为 null（模板模式锁死服务商选择，
   * 创建请求不带 provider 且该列只在创建时写入），侧栏元信息行首段以它作为回退
   * 展示；老版本 podium 不返回该字段（undefined）时回退不可用，显示占位符。
   */
  first_template_name?: string | null;
}

/** 会话详情（比列表项多 queued_count，api.md §4.3）。 */
export interface SessionDetail extends SessionItem {
  queued_count: number;
}

/** 排队任务项（api.md §4.2h；prompt 为用户原始输入的完整块）。 */
export interface QueueItem {
  queue_id: string;
  session_id: string;
  created_at: string;
  provider: string | null;
  agent: string | null;
  thought_level: string | null;
  /** 解析后的模型（单一任务；编排任务为 null，Issue #21） */
  model: string | null;
  workdir: string;
  prompt: PromptBlock[];
  conductor_template: { name: string } | null;
  auto_choose_enabled?: boolean;
  preferred: boolean;
}

/** 健康检查响应（api.md §3；永不鉴权）。 */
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

/** provider 清单条目（api.md §6：轻量汇总，不触发采集）。 */
export interface ProviderSummary {
  provider: string;
  ok: boolean;
  collected_at: string | null;
}

/** metadata 五类条目的公共骨架（baton metadata 信封原样，字段见 baton/docs/metadata.md）。 */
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

/** metadata 单 provider 条目（成功 / 失败同构放进 providers 数组）。 */
export interface MetadataProviderEntry {
  provider: string;
  ok: boolean;
  /** 同步布局的静态声明（baton 布局表产出，api.md §6；失败条目同样携带） */
  config_layout?: {
    agents_md?: { path: string; write_mode: string } | null;
    mcp?: { path: string; write_mode: string; format: string; key_path: string[] } | null;
    skills?: { path: string; write_mode: string } | null;
    agents?: { path: string; write_mode: string } | null;
  } | null;
  /** agent 名必有；版本真实数据可能为 null（baton 未上报） */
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

/** metadata 全量信封（api.md §6：podium 从逐 provider 缓存行拼装，Issue #184）。
 *  baton_version 在版本行尚无值时省略（老库升级首启的极短空窗）；
 *  collecting 是当前后台排队重采的 provider 名单（恒返回，可为空数组）。 */
export interface MetadataEnvelope {
  baton_version?: string;
  generated_at: string;
  providers: MetadataProviderEntry[];
  collecting?: string[];
}

/** 模板响应（api.md §11：创建 / 读取 / 更新同构；body 为模板 DSL 全文）。 */
export interface Template {
  name: string;
  body: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  /** T2 分流交付：提示级分支出口检查结果，不阻断保存 */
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

/** 模板画布形态资源（api.md §11.5）：与规则体分开存储的纯视觉信息
 *  （节点位置 / 视口 / 连线连接点与走向偏移）。 */
export interface TemplateCanvasResource {
  name: string;
  canvas: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

/** 列目录响应（api.md §13.1）。 */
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

/** 读文件内容响应（api.md §13.2）。 */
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

/** 用量统计响应（api.md §14：指标组与 S3.7 Statistics 页一一对应）。 */
export interface StatsResponse {
  /** turns / jobs / tokens / provider_share / outcomes 的窗口跟随 daily_days（7d / 30d 切换） */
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

/** 五类互斥的 token 用量与上报次数。 */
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

/** 附件上传响应条目（api.md §15）。 */
export interface UploadItem {
  name: string;
  size: number;
  uri: string;
}

/** 附件上传响应（api.md §15：201，一次可传多个文件）。 */
export interface UploadResponse {
  items: UploadItem[];
}
