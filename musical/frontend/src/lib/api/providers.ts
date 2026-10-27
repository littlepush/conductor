// api.md §6 provider metadata 三接口：清单（轻量缓存汇总）、全量采集、单 provider 采集。
// 响应头 X-Podium-Cache（hit/miss）随响应一并返回（S3.4 缓存头展示用）。

import { authHeaders, joinUrl, ApiError } from "./request";
import type { MetadataEnvelope, MetadataProviderEntry, ProviderSummary, ServerEntry } from "./types";

/** 带缓存头的 metadata 响应。 */
export interface MetadataResult<T> {
  data: T;
  /** 响应头 X-Podium-Cache 的值；取不到为 null */
  cache: "hit" | "miss" | null;
}

/** GET /api/providers：provider 清单（不触发采集；无缓存为空列表）。 */
export async function listProviders(server: ServerEntry): Promise<{ items: ProviderSummary[] }> {
  const response = await fetch(joinUrl(server.baseUrl, "/api/providers"), { headers: authHeaders(server.auth) });
  const body = (await response.json()) as { items: ProviderSummary[] };
  if (!response.ok) {
    throw new ApiError(response.status, "unknown", `HTTP ${response.status}`);
  }
  return body;
}

/** GET /api/providers/metadata?workdir=&refresh=：全量能力采集。 */
export async function fetchMetadata(server: ServerEntry, workdir?: string, refresh = false): Promise<MetadataResult<MetadataEnvelope>> {
  return metadataRequest<MetadataEnvelope>(server, "/api/providers/metadata", workdir ?? null, refresh);
}

/** GET /api/providers/{name}/metadata?workdir=&refresh=：单 provider 采集（无此条目 404）。 */
export async function fetchProviderMetadata(server: ServerEntry, name: string, workdir?: string, refresh = false): Promise<MetadataResult<MetadataProviderEntry>> {
  return metadataRequest<MetadataProviderEntry>(server, `/api/providers/${encodeURIComponent(name)}/metadata`, workdir ?? null, refresh);
}

async function metadataRequest<T>(server: ServerEntry, path: string, workdir: string | null, refresh: boolean): Promise<MetadataResult<T>> {
  const params = new URLSearchParams();
  if (workdir) {
    params.set("workdir", workdir);
  }
  if (refresh) {
    params.set("refresh", "true");
  }
  const query = params.size > 0 ? `?${params.toString()}` : "";
  const response = await fetch(joinUrl(server.baseUrl, `${path}${query}`), { headers: authHeaders(server.auth) });
  const body = (await response.json().catch(() => null)) as (T & { error?: { code?: string; message?: string } }) | null;
  if (!response.ok) {
    throw new ApiError(
      response.status,
      typeof body?.error?.code === "string" ? body.error.code : "unknown",
      typeof body?.error?.message === "string" ? body.error.message : `HTTP ${response.status}`,
    );
  }
  const cacheHeader = response.headers.get("X-Podium-Cache");
  return { data: body as T, cache: cacheHeader === "hit" || cacheHeader === "miss" ? cacheHeader : null };
}
