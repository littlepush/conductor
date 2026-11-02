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

/** GET /api/fs?path=（走查批 G8 依赖，api.md §13 扩展；podium P3 落地前该路由
 *  404，前端据此隐藏「服务器目录候选」组）：服务器级目录列举，只列目录，
 *  供 S1 workdir 补全使用。响应形态与会话级 fs 列表一致（path / parent /
 *  entries / truncated）。 */
export function listServerDirectories(server: ServerEntry, path = ""): Promise<FsListResponse> {
  const query = path ? `?path=${encodeURIComponent(path)}` : "";
  return get<FsListResponse>(server, `/api/fs${query}`);
}

/** GET /api/fs/browse?workdir=&path=（api.md §13.6；podium 侧路径包含 / 截断
 *  / 排序口径与会话级列表一致）：不需要会话 id、按 workdir 列目录，供空白
 *  草稿页的文件抽屉使用。path 相对 workdir 根，缺省 = 根。 */
export function listWorkdirFs(server: ServerEntry, workdir: string, path = ""): Promise<FsListResponse> {
  const params = new URLSearchParams({ workdir });
  if (path) {
    params.set("path", path);
  }
  return get<FsListResponse>(server, `/api/fs/browse?${params.toString()}`);
}

/** GET /api/fs/content?workdir=&path=（api.md §13.6）：按 workdir 读文件内容
 *  （2 MiB 截断、binary 嗅探与会话级读取同一口径）。 */
export function readWorkdirFsContent(server: ServerEntry, workdir: string, path: string): Promise<FsContentResponse> {
  const params = new URLSearchParams({ workdir, path });
  return get<FsContentResponse>(server, `/api/fs/content?${params.toString()}`);
}
