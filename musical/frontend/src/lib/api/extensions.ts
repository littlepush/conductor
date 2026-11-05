// 扩展配置统一管理的 API client（api.md §17–§21）：
// MCP 服务器（§17，两层校验在服务端，PATCH 部分更新）、AGENTS.md 段落（§18）、
// skills 技能包（§19，multipart zip）、自定义 agent（§20）、同步触发与状态（§21）。

import { ApiError, authHeaders, joinUrl } from "./request";
import type { ServerEntry } from "./types";

/** MCP 条目值（统一形态；type 决定字段集，校验在服务端）。 */
export interface McpValue {
  type: "stdio" | "http";
  url?: string;
  headers?: Record<string, string>;
  command?: string[];
  env?: Record<string, string>;
}

/** MCP 服务器（base = 公共值可缺席；overrides = 按 provider 覆盖，值为单位整体替换）。 */
export interface McpServer {
  id: string;
  name: string;
  base: McpValue | null;
  overrides: Record<string, McpValue>;
  enabled: boolean;
  created_at: string;
  updated_at: string;
}

/** AGENTS.md 段落（§18 GET 形态）。 */
export interface AgentsMdState {
  global: { content: string; updated_at: string | null };
  providers: Record<string, { content: string; updated_at: string }>;
}

/** 技能包元数据（§19）。 */
export interface SkillItem {
  id: string;
  name: string;
  description: string;
  file_count?: number;
  created_at: string;
  updated_at: string;
}

/** 技能包详情（含文件清单）。 */
export interface SkillDetail extends SkillItem {
  files: { path: string; size: number }[];
}

/** 自定义 agent（§20；列表不含正文）。 */
export interface CustomAgentItem {
  id: string;
  name: string;
  description: string;
  created_at: string;
  updated_at: string;
}

export interface CustomAgentDetail extends CustomAgentItem {
  content: string;
}

/** 单个 baton sync 目标结果（§21；只含名字与路径，不含配置值）。 */
export interface SyncTarget {
  kind: string;
  path: string;
  action: "written" | "unchanged" | "removed" | "skipped" | "failed" | "planned";
  detail: string;
}

export interface SyncProviderResult {
  provider: string;
  ok: boolean;
  targets: SyncTarget[];
  error: string | null;
}

/** 一轮同步记录（§21 GET 形态；在途轮 result 为 null）。 */
export interface SyncRun {
  id: string;
  trigger: "auto" | "manual" | "startup";
  status: "running" | "success" | "partial" | "failed";
  started_at: string;
  finished_at: string | null;
  result: { providers: SyncProviderResult[] } | null;
}

export interface SyncState {
  running: boolean;
  current_run_id: string | null;
  last_run: SyncRun | null;
  history: SyncRun[];
}

/** 安全读响应体：空体 / 非 JSON 返回 null（204 无体）。 */
async function parseBodySafe(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return null;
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

async function jsonRequest<T>(server: ServerEntry, method: string, path: string, body?: unknown): Promise<T> {
  const response = await fetch(joinUrl(server.baseUrl, path), {
    method,
    headers: { ...authHeaders(server.auth), ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const parsed = await parseBodySafe(response);
  if (!response.ok) throw parseApiError(response.status, parsed);
  return parsed as T;
}

// ---- §17 MCP 服务器 ----

export async function listMcpServers(server: ServerEntry): Promise<{ items: McpServer[] }> {
  return jsonRequest(server, "GET", "/api/mcp-servers");
}

export async function createMcpServer(
  server: ServerEntry,
  payload: { name: string; base?: McpValue | null; overrides?: Record<string, McpValue>; enabled?: boolean },
): Promise<McpServer> {
  return jsonRequest(server, "POST", "/api/mcp-servers", payload);
}

export async function patchMcpServer(
  server: ServerEntry,
  id: string,
  payload: Partial<{ name: string; base: McpValue | null; overrides: Record<string, McpValue>; enabled: boolean }>,
): Promise<McpServer> {
  return jsonRequest(server, "PATCH", `/api/mcp-servers/${encodeURIComponent(id)}`, payload);
}

export async function deleteMcpServer(server: ServerEntry, id: string): Promise<void> {
  const response = await fetch(joinUrl(server.baseUrl, `/api/mcp-servers/${encodeURIComponent(id)}`), {
    method: "DELETE",
    headers: authHeaders(server.auth),
  });
  if (!response.ok) throw parseApiError(response.status, await parseBodySafe(response));
}

// ---- §18 AGENTS.md ----

export async function getAgentsMd(server: ServerEntry): Promise<AgentsMdState> {
  return jsonRequest(server, "GET", "/api/agents-md");
}

export async function putAgentsMdSection(
  server: ServerEntry,
  section: string,
  content: string,
): Promise<{ provider: string; content: string; updated_at: string }> {
  return jsonRequest(server, "PUT", `/api/agents-md/${encodeURIComponent(section)}`, { content });
}

export async function deleteAgentsMdSection(server: ServerEntry, section: string): Promise<void> {
  const response = await fetch(joinUrl(server.baseUrl, `/api/agents-md/${encodeURIComponent(section)}`), {
    method: "DELETE",
    headers: authHeaders(server.auth),
  });
  if (!response.ok) throw parseApiError(response.status, await parseBodySafe(response));
}

// ---- §19 Skills ----

export async function listSkills(server: ServerEntry): Promise<{ items: SkillItem[] }> {
  return jsonRequest(server, "GET", "/api/skills");
}

export async function getSkillDetail(server: ServerEntry, id: string): Promise<SkillDetail> {
  return jsonRequest(server, "GET", `/api/skills/${encodeURIComponent(id)}`);
}

export async function uploadSkill(server: ServerEntry, name: string, zip: File): Promise<SkillItem> {
  const form = new FormData();
  form.append("file", zip);
  const response = await fetch(joinUrl(server.baseUrl, `/api/skills?name=${encodeURIComponent(name)}`), {
    method: "POST",
    headers: authHeaders(server.auth),
    body: form,
  });
  const parsed = await parseBodySafe(response);
  if (!response.ok) throw parseApiError(response.status, parsed);
  return parsed as SkillItem;
}

export async function readSkillFile(server: ServerEntry, id: string, path: string): Promise<string> {
  const response = await fetch(
    joinUrl(server.baseUrl, `/api/skills/${encodeURIComponent(id)}/content?path=${encodeURIComponent(path)}`),
    { headers: authHeaders(server.auth) },
  );
  const parsed = await parseBodySafe(response);
  if (!response.ok) throw parseApiError(response.status, parsed);
  return (parsed as { content: string }).content;
}

export async function putSkillMd(server: ServerEntry, id: string, content: string): Promise<SkillItem> {
  return jsonRequest(server, "PUT", `/api/skills/${encodeURIComponent(id)}/skill-md`, { content });
}

export async function replaceSkill(server: ServerEntry, id: string, zip: File): Promise<SkillItem> {
  const form = new FormData();
  form.append("file", zip);
  const response = await fetch(joinUrl(server.baseUrl, `/api/skills/${encodeURIComponent(id)}`), {
    method: "PUT",
    headers: authHeaders(server.auth),
    body: form,
  });
  const parsed = await parseBodySafe(response);
  if (!response.ok) throw parseApiError(response.status, parsed);
  return parsed as SkillItem;
}

export async function deleteSkill(server: ServerEntry, id: string): Promise<void> {
  const response = await fetch(joinUrl(server.baseUrl, `/api/skills/${encodeURIComponent(id)}`), {
    method: "DELETE",
    headers: authHeaders(server.auth),
  });
  if (!response.ok) throw parseApiError(response.status, await parseBodySafe(response));
}

// ---- §20 自定义 agent ----

export async function listCustomAgents(server: ServerEntry): Promise<{ items: CustomAgentItem[] }> {
  return jsonRequest(server, "GET", "/api/custom-agents");
}

export async function getCustomAgent(server: ServerEntry, id: string): Promise<CustomAgentDetail> {
  return jsonRequest(server, "GET", `/api/custom-agents/${encodeURIComponent(id)}`);
}

export async function createCustomAgent(server: ServerEntry, name: string, content: string): Promise<CustomAgentDetail> {
  return jsonRequest(server, "POST", "/api/custom-agents", { name, content });
}

export async function putCustomAgent(server: ServerEntry, id: string, content: string): Promise<CustomAgentDetail> {
  return jsonRequest(server, "PUT", `/api/custom-agents/${encodeURIComponent(id)}`, { content });
}

export async function deleteCustomAgent(server: ServerEntry, id: string): Promise<void> {
  const response = await fetch(joinUrl(server.baseUrl, `/api/custom-agents/${encodeURIComponent(id)}`), {
    method: "DELETE",
    headers: authHeaders(server.auth),
  });
  if (!response.ok) throw parseApiError(response.status, await parseBodySafe(response));
}

// ---- §21 同步 ----

export async function triggerSync(server: ServerEntry, providers?: string[]): Promise<{ run_id: string; status: string }> {
  return jsonRequest(server, "POST", "/api/sync", providers ? { providers } : {});
}

export async function getSyncState(server: ServerEntry, limit?: number): Promise<SyncState> {
  const query = limit ? `?limit=${limit}` : "";
  return jsonRequest(server, "GET", `/api/sync${query}`);
}
