




import { get, getBlob, send, joinUrl } from "./request";
import { mimeForImageName } from "../imageTypes";
import type { FsContentResponse, FsListResponse, ServerEntry } from "./types";


export function listFs(server: ServerEntry, sessionId: string, path = ""): Promise<FsListResponse> {
  const query = path ? `?path=${encodeURIComponent(path)}` : "";
  return get<FsListResponse>(server, `/api/sessions/${sessionId}/fs${query}`);
}


export function readFsContent(server: ServerEntry, sessionId: string, path: string): Promise<FsContentResponse> {
  return get<FsContentResponse>(server, `/api/sessions/${sessionId}/fs/content?path=${encodeURIComponent(path)}`);
}





export function listServerDirectories(server: ServerEntry, path = ""): Promise<FsListResponse> {
  const query = path ? `?path=${encodeURIComponent(path)}` : "";
  return get<FsListResponse>(server, `/api/fs${query}`);
}




export function listWorkdirFs(server: ServerEntry, workdir: string, path = ""): Promise<FsListResponse> {
  const params = new URLSearchParams({ workdir });
  if (path) {
    params.set("path", path);
  }
  return get<FsListResponse>(server, `/api/fs/browse?${params.toString()}`);
}



export function readWorkdirFsContent(server: ServerEntry, workdir: string, path: string): Promise<FsContentResponse> {
  const params = new URLSearchParams({ workdir, path });
  return get<FsContentResponse>(server, `/api/fs/content?${params.toString()}`);
}







export async function readFsRawBlob(server: ServerEntry, sessionId: string, path: string): Promise<Blob> {
  const blob = await getBlob(server, `/api/sessions/${sessionId}/fs/raw?path=${encodeURIComponent(path)}`);
  const mime = mimeForImageName(path);
  return mime && blob.type !== mime ? new Blob([blob], { type: mime }) : blob;
}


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
