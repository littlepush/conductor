// api.md §5 turn 操作（嵌套 + 归属校验）：turn 列表 / 详情、取消、人工应答、
// 消息 / 工具调用 / 原始事件、jobs / artifacts / transitions。

import { get, send } from "./request";
import type {
  Artifact,
  ExecutionRecordsPage,
  Job,
  MessageItem,
  Paged,
  ServerEntry,
  StoredEvent,
  TransitionRecord,
  Turn,
} from "./types";
import { pagingQuery } from "./sessions";

/** GET /api/sessions/{sid}/turns：turn 列表（创建时间倒序；可 provider/mode 过滤）。 */
export function listTurns(
  server: ServerEntry,
  sessionId: string,
  filter?: {
    provider?: string;
    mode?: string;
    limit?: number;
    offset?: number;
  },
): Promise<Paged<Turn>> {
  const params = new URLSearchParams();
  if (filter?.provider) {
    params.set("provider", filter.provider);
  }
  if (filter?.mode) {
    params.set("mode", filter.mode);
  }
  if (filter?.limit !== undefined) {
    params.set("limit", String(filter.limit));
  }
  if (filter?.offset !== undefined) {
    params.set("offset", String(filter.offset));
  }
  const query = params.size > 0 ? `?${params.toString()}` : "";
  return get<Paged<Turn>>(server, `/api/sessions/${sessionId}/turns${query}`);
}

/** turn 终态集合（podium 状态机；waiting_human 不算终态）。 */
const TURN_TERMINAL_STATUSES = new Set([
  "completed",
  "failed",
  "cancelled",
  "incomplete",
  "error",
]);

/**
 * turn 是否已终态（podium 状态机口径，时间线 / WS 通道共用；时间线的
 * isTerminalStatus 即这里的转发导出）。终态 turn 的历史装载走「闭合数据」：
 * 正文用聚合消息（messages 端点），原始事件只补 tool_call / human_request
 * 等，不再重放 message_chunk（2026-11-04 用户反馈：打开会话把几千条 chunk
 * 事件全量翻页拉一遍，慢的大头）。
 */
export function isTerminalTurnStatus(status: string): boolean {
  return TURN_TERMINAL_STATUSES.has(status);
}

/** GET /api/sessions/{sid}/turns/{tid}：turn 详情。 */
export function getTurn(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
): Promise<Turn> {
  return get<Turn>(server, `/api/sessions/${sessionId}/turns/${turnId}`);
}

/** POST /api/sessions/{sid}/turns/{tid}/cancel：取消在途 turn（终态 → 409 turn_not_cancellable）。 */
export function cancelTurn(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
): Promise<{ turn_id: string; cancel_via: string }> {
  return send(
    server,
    "POST",
    `/api/sessions/${sessionId}/turns/${turnId}/cancel`,
  );
}

/** 多问题请求里一问的答案（Issue #102 定稿）：choice 是该问选中的选项
 * （多选问题为数组），text 是该问的自由输入或补充——两者至少给一项。 */
export interface HumanAnswer {
  choice?: string | string[];
  text?: string;
}

/** 人工应答请求体（api.md §5：declared 与 agent_question 两种等待类型分流）。
 * declared 提交体二选一（Issue #204，2026-11-14，对齐底层协议）：enum 步骤
 * {verdict}（n 选 1，不收 text）、默认步骤 {text}（纯文本，不收 verdict）。
 * agent_question 的回答形态有四样：单问题 {choice + 选填 text}（选填补充）、
 * 自由回答 {text}（不选选项，Issue #69；送达方式——直达应答或拒绝后接续——由 baton
 * 按请求形态分流，前端不感知）、多问题 {answers}（每问一个 {choice, text}
 * 对象，顺序与 questions 一致）、拒绝 {decline: true}——语义是"用户拒绝做
 * 选择，请用推荐答案继续"（baton 合成固定文本应答，Issue #102），不携带
 * 任何其他字段。 */
export type HumanInputBody =
  | { verdict: string }
  | { text: string; verdict?: never }
  | { choice: string; text?: string }
  | { answers: HumanAnswer[] }
  | { decline: true };

/** POST …/human-input：人工应答提交（declared → completed；agent_question → running）。 */
export function submitHumanInput(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  body: HumanInputBody,
): Promise<{ job_id: string; status: string }> {
  return send(
    server,
    "POST",
    `/api/sessions/${sessionId}/turns/${turnId}/human-input`,
    body,
  );
}

/** GET …/messages：turn 历史（归一化消息，分页）。 */
export function listTurnMessages(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  paging?: { limit?: number; offset?: number },
): Promise<Paged<MessageItem>> {
  return get<Paged<MessageItem>>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/messages${pagingQuery(paging)}`,
  );
}

/** GET /api/sessions/{sid}/messages：会话全量历史（跨 turn 按消息 id 排序，分页）。 */
export function listSessionMessages(
  server: ServerEntry,
  sessionId: string,
  paging?: { limit?: number; offset?: number },
): Promise<Paged<MessageItem>> {
  return get<Paged<MessageItem>>(
    server,
    `/api/sessions/${sessionId}/messages${pagingQuery(paging)}`,
  );
}

/**
 * GET …/events：原始事件顺序翻页（after_seq 补洞游标；排障 / 客户端补洞，
 * 以及进行中 turn 的断线重放）。终态 turn 的记录装载走 getTurnSnapshot
 * （2026-11-04 用户反馈：终态记录应是独立接口，不在 events 上叠过滤参数）。
 */
export function listEvents(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  afterSeq: number,
  limit = 1000,
): Promise<{ items: StoredEvent[] }> {
  return get<{ items: StoredEvent[] }>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/events?after_seq=${afterSeq}&limit=${limit}`,
  );
}

export interface MessageChunkIdentity {
  message_id: string;
  role: "assistant" | "reasoning";
  subagent: string | null;
  job_id: string | null;
}

/** Return the newest real chunks and every message identity with stored chunk history. */
export function listRecentMessageChunks(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  limit = 512,
): Promise<{ items: StoredEvent[]; identities?: MessageChunkIdentity[] }> {
  return get<{ items: StoredEvent[]; identities?: MessageChunkIdentity[] }>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/chunks?limit=${limit}`,
  );
}

/** GET …/snapshot 的返回（终态 turn 的记录快照，结构化最终状态）。 */
export interface TurnSnapshot {
  /** 每个工具调用一条最终快照（快照字段 + job_id / step_id / subagent 归属） */
  tool_calls: Array<
    Partial<ToolCallSnapshot> & {
      tool_call_id: string;
      job_id: string | null;
      step_id: string | null;
      subagent: string | null;
    }
  >;
  /** 上下文 token 采样（used 相同的连续双发已在服务端合并） */
  usage: Array<{
    ts: string;
    used: number;
    size: number | null;
    cost: { amount: number; currency: string } | null;
  }>;
  /** 人工请求记录（+ ts / subagent） */
  human_requests: Array<{ request_id: string; job_id: string | null; [key: string]: unknown }>;
}

/** 工具调用最终快照的字段（与 tool_call 事件 payload.data 同构）。 */
export interface ToolCallSnapshot {
  tool_call_id: string;
  title: string | null;
  name: string | null;
  kind: string | null;
  action: string;
  targets: unknown[] | null;
  status: string;
  background: boolean;
  content: unknown;
  locations: unknown;
  started_at: string | null;
  ended_at: string | null;
  raw: unknown;
}

/**
 * GET …/snapshot：终态 turn 的记录快照（结构化最终状态，一次返回；
 * 2026-11-04 用户反馈：终态不需要逐补丁重放）。旧版 podium 没有这个端点
 * （404），调用方按需回退到 events 全量重放。
 */
export function getTurnSnapshot(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
): Promise<TurnSnapshot> {
  return get<TurnSnapshot>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/snapshot`,
  );
}

/** GET …/jobs：job 列表（seq 升序；含 step 与 formatter 两类）。 */
export function listJobs(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
): Promise<{ items: Job[]; total: number }> {
  return get<{ items: Job[]; total: number }>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/jobs`,
  );
}

/** GET …/jobs/{job_id}：job 详情（显式 include=prompt_history 附加纠正提示历史）。 */
export function getJob(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  jobId: string,
  includePromptHistory = false,
): Promise<Job & { prompt_history?: string[] }> {
  return get<Job & { prompt_history?: string[] }>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/jobs/${jobId}${includePromptHistory ? "?include=prompt_history" : ""}`,
  );
}

/**
 * GET …/jobs/{job_id}/execution-records：一个 job 的执行记录分页
 * （api.md §4.2）。after = 已看到的最大 record_index（首页传 0）；limit
 * 服务端截到 100。legacy 只在「job 没有任何新表记录」的首页返回
 * （旧数据的历史输入），与 items 互斥。
 */
export function listExecutionRecords(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  jobId: string,
  after = 0,
  limit = 50,
): Promise<ExecutionRecordsPage> {
  return get<ExecutionRecordsPage>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/jobs/${jobId}/execution-records?after=${after}&limit=${limit}`,
  );
}

/** GET …/artifacts：产物列表（按名排序）。 */
export function listArtifacts(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
): Promise<{ items: Artifact[] }> {
  return get<{ items: Artifact[] }>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/artifacts`,
  );
}

/** GET …/artifacts/{name}：单个产物。 */
export function getArtifact(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  name: string,
): Promise<Artifact> {
  return get<Artifact>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/artifacts/${encodeURIComponent(name)}`,
  );
}

/** GET …/transitions：转移评估记录（分页，id 升序 = 评估顺序）。 */
export function listTransitions(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  paging?: { limit?: number; offset?: number },
): Promise<Paged<TransitionRecord>> {
  return get<Paged<TransitionRecord>>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/transitions${pagingQuery(paging)}`,
  );
}
