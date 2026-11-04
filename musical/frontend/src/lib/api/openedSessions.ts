// api.md §4.6 已打开会话清单：侧栏「已打开」清单跟服务端走（2026-11-04 用户
// 口径）——清单存在每台 podium 的 opened_sessions 表里，多台电脑 / 多个浏览器
// 连到同一台服务器看到同一份清单。GET 全量（倒序，无分页）/ POST 登记
// （重复登记不改动：首开时间与位置不变）/ DELETE 移除（会话本身保留）。

import { get, request, send } from "./request";
import type { ServerEntry } from "./types";

/** 服务端已打开清单条目（api.md §4.6：session_id + 首次打开时间）。 */
export interface OpenedSessionEntry {
  session_id: string;
  opened_at: string;
}

/** GET /api/opened-sessions 全量响应（无分页信封，total = items 长度）。 */
export interface OpenedSessionsResult {
  items: OpenedSessionEntry[];
  total: number;
}

/** GET /api/opened-sessions：全量清单，按 opened_at 倒序（晚打开在上 = 侧栏顺序）。 */
export function listOpenedSessions(server: ServerEntry): Promise<OpenedSessionsResult> {
  return get<OpenedSessionsResult>(server, "/api/opened-sessions");
}

/** POST /api/opened-sessions：登记为已打开（幂等：重复登记保持原 opened_at）。 */
export function registerOpenedSession(server: ServerEntry, sessionId: string): Promise<OpenedSessionEntry> {
  return send<OpenedSessionEntry>(server, "POST", "/api/opened-sessions", { session_id: sessionId });
}

/** DELETE /api/opened-sessions/{sid}：从清单移除（侧栏 × 语义，会话保留）。 */
export function removeOpenedSession(server: ServerEntry, sessionId: string): Promise<null> {
  return request<null>(server, `/api/opened-sessions/${sessionId}`, { method: "DELETE" });
}
