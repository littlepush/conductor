




import { get, request, send } from "./request";
import type { ServerEntry } from "./types";


export interface OpenedSessionEntry {
  session_id: string;
  opened_at: string;
}


export interface OpenedSessionsResult {
  items: OpenedSessionEntry[];
  total: number;
}


export function listOpenedSessions(server: ServerEntry): Promise<OpenedSessionsResult> {
  return get<OpenedSessionsResult>(server, "/api/opened-sessions");
}


export function registerOpenedSession(server: ServerEntry, sessionId: string): Promise<OpenedSessionEntry> {
  return send<OpenedSessionEntry>(server, "POST", "/api/opened-sessions", { session_id: sessionId });
}


export function removeOpenedSession(server: ServerEntry, sessionId: string): Promise<null> {
  return request<null>(server, `/api/opened-sessions/${sessionId}`, { method: "DELETE" });
}
