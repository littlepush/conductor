



import { authHeaders, getBlob, joinUrl, ApiError } from "./request";
import type { ServerEntry, UploadResponse } from "./types";





export async function uploadFiles(server: ServerEntry, files: File[]): Promise<UploadResponse> {
  const form = new FormData();
  for (const file of files) {
    form.append("files", file, file.name);
  }
  const response = await fetch(joinUrl(server.baseUrl, "/api/uploads"), {
    method: "POST",
    headers: authHeaders(server.auth),
    body: form,
  });
  const body = (await response.json().catch(() => null)) as UploadResponse | null;
  if (!response.ok) {
    const errorBody = body as unknown as { error?: { code?: string; message?: string } } | null;
    throw new ApiError(
      response.status,
      typeof errorBody?.error?.code === "string" ? errorBody.error.code : "unknown",
      typeof errorBody?.error?.message === "string" ? errorBody.error.message : `HTTP ${response.status}`,
    );
  }
  return body as UploadResponse;
}







export function getAttachmentBlob(server: ServerEntry, sessionId: string, name: string): Promise<Blob> {
  return getBlob(
    server,
    `/api/sessions/${encodeURIComponent(sessionId)}/attachments/${encodeURIComponent(name)}`,
  );
}
