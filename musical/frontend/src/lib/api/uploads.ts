// api.md §15 附件上传：multipart/form-data，一次可传多个文件。
// 返回的 uri 是前端构造 resource_link 块的数据源；单文件 50 MiB 上限
// 服务端会拒，但前端按设计做前置拦截（S2 输入区，U5 接线）。

import { authHeaders, joinUrl, ApiError } from "./request";
import type { ServerEntry, UploadResponse } from "./types";

/**
 * POST /api/uploads：上传文件（multipart；字段名不限，只看带文件名的部分）。
 * 前端在调用前完成 >50 MiB 的前置拦截；服务端 400 时抛 ApiError 兜底。
 */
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
