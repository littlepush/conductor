



import { get, request, send } from "./request";
import type {
  Paged,
  QueueItem,
  ServerEntry,
  SessionDetail,
  SessionItem,
  TurnParams,
} from "./types";


export interface CreateSessionResult {
  session_id: string;
  turn_id: string;
  status: string;
}


export type AppendTurnResult =
  | { turn_id: string; status: "pending" }
  | { status: "queued"; queue_id: string };


export function createSession(server: ServerEntry, params: TurnParams): Promise<CreateSessionResult> {
  return send<CreateSessionResult>(server, "POST", "/api/sessions", params);
}


export function appendTurn(server: ServerEntry, sessionId: string, params: TurnParams): Promise<AppendTurnResult> {
  return send<AppendTurnResult>(server, "POST", `/api/sessions/${sessionId}/turns`, params);
}


export function listSessions(
  server: ServerEntry,
  paging?: { limit?: number; offset?: number; q?: string },
): Promise<Paged<SessionItem>> {
  return get<Paged<SessionItem>>(server, `/api/sessions${pagingQuery(paging)}`);
}


export function getSession(server: ServerEntry, sessionId: string): Promise<SessionDetail> {
  return get<SessionDetail>(server, `/api/sessions/${sessionId}`);
}


export function renameSession(server: ServerEntry, sessionId: string, title: string): Promise<SessionDetail> {
  return send<SessionDetail>(server, "PATCH", `/api/sessions/${sessionId}`, { title });
}


export function deleteSession(server: ServerEntry, sessionId: string): Promise<null> {
  return request<null>(server, `/api/sessions/${sessionId}`, { method: "DELETE" });
}


export function getQueue(server: ServerEntry, sessionId: string): Promise<{ items: QueueItem[]; total: number }> {
  return get<{ items: QueueItem[]; total: number }>(server, `/api/sessions/${sessionId}/queue`);
}


export type RunQueueResult =
  | { queue_id: string; turn_id: string; status: "pending" }
  | { queue_id: string; status: "preempting"; preempting_turn_id: string }
  | { queue_id: string; turn_id: string; status: "failed" };

export function runQueueItem(server: ServerEntry, sessionId: string, queueId: string): Promise<RunQueueResult> {
  return send<RunQueueResult>(server, "POST", `/api/sessions/${sessionId}/queue/${queueId}/run`);
}


export function withdrawQueueItem(server: ServerEntry, sessionId: string, queueId: string): Promise<null> {
  return request<null>(server, `/api/sessions/${sessionId}/queue/${queueId}`, { method: "DELETE" });
}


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
