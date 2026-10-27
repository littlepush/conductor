// api.md §13 文件接口（workdir 只读）：根目录 = 会话 default_workdir，
// 只允许根内相对路径（根外 400 path_outside_workdir，前端置灰不渲染为可点链接）。

import { get } from "./request";
import type { FsContentResponse, FsListResponse, ServerEntry } from "./types";

/** GET /api/sessions/{sid}/fs?path=：列目录（path 缺省 = 根；单层上限 2000 截断）。 */
export function listFs(server: ServerEntry, sessionId: string, path = ""): Promise<FsListResponse> {
  const query = path ? `?path=${encodeURIComponent(path)}` : "";
  return get<FsListResponse>(server, `/api/sessions/${sessionId}/fs${query}`);
}

/** GET /api/sessions/{sid}/fs/content?path=：读文件内容（单文件上限 2 MiB 截断；binary 时 content 为 null）。 */
export function readFsContent(server: ServerEntry, sessionId: string, path: string): Promise<FsContentResponse> {
  return get<FsContentResponse>(server, `/api/sessions/${sessionId}/fs/content?path=${encodeURIComponent(path)}`);
}
