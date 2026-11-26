


import { authHeaders, joinUrl, ApiError } from "./request";
import type { MetadataEnvelope, MetadataProviderEntry, ProviderSummary, ServerEntry } from "./types";


export interface MetadataResult<T> {
  data: T;

  cache: "hit" | "miss" | null;
}


export async function listProviders(server: ServerEntry): Promise<{ items: ProviderSummary[] }> {
  const response = await fetch(joinUrl(server.baseUrl, "/api/providers"), { headers: authHeaders(server.auth) });
  const body = await parseBodySafe(response);
  if (!response.ok) {
    throw parseApiError(response.status, body);
  }
  return (body ?? { items: [] }) as { items: ProviderSummary[] };
}


export async function fetchMetadata(server: ServerEntry, workdir?: string, refresh = false): Promise<MetadataResult<MetadataEnvelope>> {
  return metadataRequest<MetadataEnvelope>(server, "/api/providers/metadata", workdir ?? null, refresh);
}


export async function fetchProviderMetadata(server: ServerEntry, name: string, workdir?: string, refresh = false): Promise<MetadataResult<MetadataProviderEntry>> {
  return metadataRequest<MetadataProviderEntry>(server, `/api/providers/${encodeURIComponent(name)}/metadata`, workdir ?? null, refresh);
}


async function parseBodySafe(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) {
    return null;
  }
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}


function parseApiError(status: number, body: unknown): ApiError {
  const parsed = (body ?? {}) as { error?: { code?: unknown; message?: unknown } };
  const code = typeof parsed.error?.code === "string" ? parsed.error.code : "unknown";
  const message = typeof parsed.error?.message === "string" ? parsed.error.message : `HTTP ${status}`;
  return new ApiError(status, code, message);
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
  const body = await parseBodySafe(response);
  if (!response.ok) {
    throw parseApiError(response.status, body);
  }
  const cacheHeader = response.headers.get("X-Podium-Cache");
  return { data: body as T, cache: cacheHeader === "hit" || cacheHeader === "miss" ? cacheHeader : null };
}
