// api.md §4 会话与任务：创建会话（§4.1）、追加 turn（§4.2）、排队队列（§4.2h）、
// 会话列表 / 详情 / 重命名（§4.3）、删除会话（§4.4）。
// turn 的一切读写经 /api/sessions/{sid}/turns… 层级导航。

import { get, request, send } from "./request";
import type {
  Paged,
  QueueItem,
  ServerEntry,
  SessionDetail,
  SessionItem,
  TurnParams,
} from "./types";

/** 创建会话的 202 响应（api.md §4.1）。 */
export interface CreateSessionResult {
  session_id: string;
  turn_id: string;
  status: string;
}

/** 追加 turn 的 202 响应（双形态，api.md §4.2 / §4.2h）。 */
export type AppendTurnResult =
  | { turn_id: string; status: "pending" }
  | { status: "queued"; queue_id: string };

/** POST /api/sessions：创建会话（必带首个 turn）。 */
export function createSession(server: ServerEntry, params: TurnParams): Promise<CreateSessionResult> {
  return send<CreateSessionResult>(server, "POST", "/api/sessions", params);
}

/** POST /api/sessions/{sid}/turns：追加 turn（忙时 202 入队，不再 409）。 */
export function appendTurn(server: ServerEntry, sessionId: string, params: TurnParams): Promise<AppendTurnResult> {
  return send<AppendTurnResult>(server, "POST", `/api/sessions/${sessionId}/turns`, params);
}

/** GET /api/sessions：会话列表（插入倒序，每项含 active_turn）。q = 服务端全局搜索（title / session_id 子串）。 */
export function listSessions(
  server: ServerEntry,
  paging?: { limit?: number; offset?: number; q?: string },
): Promise<Paged<SessionItem>> {
  return get<Paged<SessionItem>>(server, `/api/sessions${pagingQuery(paging)}`);
}

/** GET /api/sessions/{sid}：会话详情（含 active_turn 与 queued_count）。 */
export function getSession(server: ServerEntry, sessionId: string): Promise<SessionDetail> {
  return get<SessionDetail>(server, `/api/sessions/${sessionId}`);
}

/** PATCH /api/sessions/{sid}：重命名（title 去首尾空白、≤100 字符，服务端校验）。 */
export function renameSession(server: ServerEntry, sessionId: string, title: string): Promise<SessionDetail> {
  return send<SessionDetail>(server, "PATCH", `/api/sessions/${sessionId}`, { title });
}

/** DELETE /api/sessions/{sid}：删除会话（204；有在途 turn → 409 session_busy）。 */
export function deleteSession(server: ServerEntry, sessionId: string): Promise<null> {
  return request<null>(server, `/api/sessions/${sessionId}`, { method: "DELETE" });
}

/** GET /api/sessions/{sid}/queue：排队队列（FIFO，全量返回无分页）。 */
export function getQueue(server: ServerEntry, sessionId: string): Promise<{ items: QueueItem[]; total: number }> {
  return get<{ items: QueueItem[]; total: number }>(server, `/api/sessions/${sessionId}/queue`);
}

/** POST /api/sessions/{sid}/queue/{queue_id}/run：立刻执行（抢占，三种 202 形态）。 */
export type RunQueueResult =
  | { queue_id: string; turn_id: string; status: "pending" }
  | { queue_id: string; status: "preempting"; preempting_turn_id: string }
  | { queue_id: string; turn_id: string; status: "failed" };

export function runQueueItem(server: ServerEntry, sessionId: string, queueId: string): Promise<RunQueueResult> {
  return send<RunQueueResult>(server, "POST", `/api/sessions/${sessionId}/queue/${queueId}/run`);
}

/** DELETE /api/sessions/{sid}/queue/{queue_id}：撤销排队项（204；已出队 / 查无 → 404）。 */
export function withdrawQueueItem(server: ServerEntry, sessionId: string, queueId: string): Promise<null> {
  return request<null>(server, `/api/sessions/${sessionId}/queue/${queueId}`, { method: "DELETE" });
}

/** 拼 limit/offset/q 查询串（api.md §1.3；q = 会话列表全局搜索，§4.3）。 */
export function pagingQuery(paging?: { limit?: number; offset?: number; q?: string }): string {
  if (!paging || (paging.limit === undefined && paging.offset === undefined && paging.q === undefined)) {
    return "";
  }
  const params = new URLSearchParams();
  if (paging.limit !== undefined) {
    params.set("limit", String(paging.limit));
  }
  if (paging.offset !== undefined) {
    params.set("offset", String(paging.offset));
  }
  if (paging.q !== undefined) {
    params.set("q", paging.q);
  }
  return `?${params.toString()}`;
}
