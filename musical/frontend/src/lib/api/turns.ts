// api.md §5 turn 操作（嵌套 + 归属校验）：turn 列表 / 详情、取消、人工应答、
// 消息 / 工具调用 / 原始事件、jobs / artifacts / transitions。

import { get, send } from "./request";
import type {
  Artifact,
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
  filter?: { provider?: string; mode?: string; limit?: number; offset?: number },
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
const TURN_TERMINAL_STATUSES = new Set(["completed", "failed", "cancelled", "incomplete", "error"]);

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
export function getTurn(server: ServerEntry, sessionId: string, turnId: string): Promise<Turn> {
  return get<Turn>(server, `/api/sessions/${sessionId}/turns/${turnId}`);
}

/** POST /api/sessions/{sid}/turns/{tid}/cancel：取消在途 turn（终态 → 409 turn_not_cancellable）。 */
export function cancelTurn(server: ServerEntry, sessionId: string, turnId: string): Promise<{ turn_id: string; cancel_via: string }> {
  return send(server, "POST", `/api/sessions/${sessionId}/turns/${turnId}/cancel`);
}

/** 人工应答请求体（api.md §5：declared 与 agent_question 两种等待类型分流）。 */
export type HumanInputBody =
  | { text: string; verdict?: string }
  | { choice: string; text?: string };

/** POST …/human-input：人工应答提交（declared → completed；agent_question → running）。 */
export function submitHumanInput(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  body: HumanInputBody,
): Promise<{ job_id: string; status: string }> {
  return send(server, "POST", `/api/sessions/${sessionId}/turns/${turnId}/human-input`, body);
}

/** GET …/messages：turn 历史（归一化消息，分页）。 */
export function listTurnMessages(server: ServerEntry, sessionId: string, turnId: string, paging?: { limit?: number; offset?: number }): Promise<Paged<MessageItem>> {
  return get<Paged<MessageItem>>(server, `/api/sessions/${sessionId}/turns/${turnId}/messages${pagingQuery(paging)}`);
}

/** GET /api/sessions/{sid}/messages：会话全量历史（跨 turn 按消息 id 排序，分页）。 */
export function listSessionMessages(server: ServerEntry, sessionId: string, paging?: { limit?: number; offset?: number }): Promise<Paged<MessageItem>> {
  return get<Paged<MessageItem>>(server, `/api/sessions/${sessionId}/messages${pagingQuery(paging)}`);
}

/**
 * GET …/events：原始事件顺序翻页（after_seq 补洞游标；排障 / 客户端补洞）。
 * exclude：要剔除的事件名列表（服务端 SQL 级过滤，seq 出现空洞是预期行为）；
 * 闭合 turn 的历史装载传 ["message_chunk"]——正文以聚合消息为准，不重放流式块。
 * fold：终态 turn 的折叠翻页（服务端按 tool_call_id 折叠到最后补丁并合成
 * started_at / ended_at，usage 同值连续采样合并）——终态不需要逐补丁重放
 * （2026-11-04 用户反馈）；进行中 turn 不传（断线期间的流式文本只在 chunk
 * 事件里，且补丁时序交给客户端合成）。旧版 podium 忽略未知参数，行为退化
 * 为逐补丁重放，结果一致。
 */
export function listEvents(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  afterSeq: number,
  limit = 1000,
  options?: { exclude?: string[]; fold?: boolean },
): Promise<{ items: StoredEvent[] }> {
  const params = new URLSearchParams();
  params.set("after_seq", String(afterSeq));
  params.set("limit", String(limit));
  if (options?.exclude && options.exclude.length > 0) {
    params.set("exclude", options.exclude.join(","));
  }
  if (options?.fold) {
    params.set("fold", "1");
  }
  return get<{ items: StoredEvent[] }>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/events?${params.toString()}`,
  );
}

/** GET …/jobs：job 列表（seq 升序；含 step 与 formatter 两类）。 */
export function listJobs(server: ServerEntry, sessionId: string, turnId: string): Promise<{ items: Job[]; total: number }> {
  return get<{ items: Job[]; total: number }>(server, `/api/sessions/${sessionId}/turns/${turnId}/jobs`);
}

/** GET …/jobs/{job_id}：job 详情（显式 include=prompt_history 附加纠正提示历史）。 */
export function getJob(server: ServerEntry, sessionId: string, turnId: string, jobId: string, includePromptHistory = false): Promise<Job & { prompt_history?: string[] }> {
  return get<Job & { prompt_history?: string[] }>(
    server,
    `/api/sessions/${sessionId}/turns/${turnId}/jobs/${jobId}${includePromptHistory ? "?include=prompt_history" : ""}`,
  );
}

/** GET …/artifacts：产物列表（按名排序）。 */
export function listArtifacts(server: ServerEntry, sessionId: string, turnId: string): Promise<{ items: Artifact[] }> {
  return get<{ items: Artifact[] }>(server, `/api/sessions/${sessionId}/turns/${turnId}/artifacts`);
}

/** GET …/artifacts/{name}：单个产物。 */
export function getArtifact(server: ServerEntry, sessionId: string, turnId: string, name: string): Promise<Artifact> {
  return get<Artifact>(server, `/api/sessions/${sessionId}/turns/${turnId}/artifacts/${encodeURIComponent(name)}`);
}

/** GET …/transitions：转移评估记录（分页，id 升序 = 评估顺序）。 */
export function listTransitions(server: ServerEntry, sessionId: string, turnId: string, paging?: { limit?: number; offset?: number }): Promise<Paged<TransitionRecord>> {
  return get<Paged<TransitionRecord>>(server, `/api/sessions/${sessionId}/turns/${turnId}/transitions${pagingQuery(paging)}`);
}
