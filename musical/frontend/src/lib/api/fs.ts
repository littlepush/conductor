// api.md §13 文件接口（只读）：会话级根目录 = 会话 default_workdir，只允许根内
// 相对路径（越出浏览根 400 path_outside_workdir）。workdir 级端点（§13.6）按
// workdir 参数取数：空白草稿页的已选目录，或根外文件的所在目录（Issue #232，
// §13.4——根外 agent 路径同样可看，浏览根由前端 makePathTarget 统一拆分）。

import { get, getBlob, send, joinUrl } from "./request";
import { mimeForImageName } from "../imageTypes";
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

// ---------- 图片原始字节（api.md §13.7，2026-11-06 文件查看器图片预览） ----------
// content 端点对二进制文件一律 content=null（文本预览口径），图片预览改走
// raw 端点取字节；返回前按扩展名重标 Blob 类型——服务端已给对 Content-Type，
// 这里按扩展名再标一次，保证 <img> 拿到的类型不依赖服务端实现。

/** GET /api/sessions/{sid}/fs/raw?path=：读会话 workdir 内图片文件的原始字节。 */
export async function readFsRawBlob(server: ServerEntry, sessionId: string, path: string): Promise<Blob> {
  const blob = await getBlob(server, `/api/sessions/${sessionId}/fs/raw?path=${encodeURIComponent(path)}`);
  const mime = mimeForImageName(path);
  return mime && blob.type !== mime ? new Blob([blob], { type: mime }) : blob;
}

/** GET /api/fs/raw?workdir=&path=：按 workdir 读图片文件的原始字节（空白草稿态）。 */
export async function readWorkdirFsRawBlob(server: ServerEntry, workdir: string, path: string): Promise<Blob> {
  const params = new URLSearchParams({ workdir, path });
  const blob = await getBlob(server, `/api/fs/raw?${params.toString()}`);
  const mime = mimeForImageName(path);
  return mime && blob.type !== mime ? new Blob([blob], { type: mime }) : blob;
}

/** Request a native download URL: createFsDownloadUrl(server, sessionId, "archive.zip"). */
export async function createFsDownloadUrl(server: ServerEntry, sessionId: string, path: string): Promise<string> {
  const { ticket } = await send<{ ticket: string }>(server, "POST", `/api/sessions/${sessionId}/fs/download?path=${encodeURIComponent(path)}`);
  return joinUrl(server.baseUrl, `/api/fs/download-file?ticket=${encodeURIComponent(ticket)}`);
}

/** Request a native download outside a session: createWorkdirFsDownloadUrl(server, "~", "archive.zip"). */
export async function createWorkdirFsDownloadUrl(server: ServerEntry, workdir: string, path: string): Promise<string> {
  const { ticket } = await send<{ ticket: string }>(server, "POST", `/api/fs/download?${new URLSearchParams({ workdir, path }).toString()}`);
  return joinUrl(server.baseUrl, `/api/fs/download-file?ticket=${encodeURIComponent(ticket)}`);
}
