// REST 统一出口（方案 §4.4）：按服务器条目拼 baseUrl、注入鉴权头
// （Basic 或 Bearer），统一解析 api.md §1.2 的错误形态抛类型化错误。
// 所有 lib/api/ 下的端点函数都走这里，不直接调 fetch。

import type { AuthConfig, ServerEntry } from "./types";

/** 类型化 API 错误：api.md §1.2 的错误形态 {error:{code,message}}。 */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

/** base64（UTF-8 安全）：Basic 头按 user:password 的 UTF-8 字节编码。 */
export function base64Encode(input: string): string {
  const bytes = new TextEncoder().encode(input);
  let binary = "";
  for (const byte of bytes) {
    binary += String.fromCharCode(byte);
  }
  return btoa(binary);
}

/**
 * Global 401 hook (work item 288): null by default, so local entries keep
 * their behavior; the conductor proxied entry registers a handler
 * (app/proxyEntryBootstrap.ts) that verifies the site session against
 * conductor before jumping to /login. Hook only, no judgement here: a
 * podium 401 and a conductor 401 are indistinguishable at this layer, the
 * decision belongs to the registered handler.
 */
type UnauthorizedHandler = (status: number) => void;
let unauthorizedHandler: UnauthorizedHandler | null = null;

export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler;
}

/** Notify the hook on 401 (fire-and-forget; the thrown error is unaffected). */
function notifyUnauthorized(status: number): void {
  if (status === 401 && unauthorizedHandler) {
    unauthorizedHandler(status);
  }
}

/** 按鉴权配置产出请求头；NONE 不加头。 */
export function authHeaders(auth: AuthConfig): Record<string, string> {
  switch (auth.type) {
    case "basic":
      return { Authorization: `Basic ${base64Encode(`${auth.username}:${auth.password}`)}` };
    case "token":
      return { Authorization: `Bearer ${auth.token}` };
    case "none":
      return {};
  }
}

/** 拼接 baseUrl 与路径：容忍 baseUrl 带尾斜杠、路径不带前导斜杠。 */
export function joinUrl(baseUrl: string, path: string): string {
  const base = baseUrl.endsWith("/") ? baseUrl.slice(0, -1) : baseUrl;
  const suffix = path.startsWith("/") ? path : `/${path}`;
  return `${base}${suffix}`;
}

interface ErrorBody {
  error?: { code?: unknown; message?: unknown };
}

/** 从响应体解析 §1.2 错误形态；形态不符时兜底成未知错误。 */
function parseErrorBody(status: number, body: unknown): ApiError {
  const parsed = (body ?? {}) as ErrorBody;
  const code = typeof parsed.error?.code === "string" ? parsed.error.code : "unknown";
  const message = typeof parsed.error?.message === "string" ? parsed.error.message : `HTTP ${status}`;
  return new ApiError(status, code, message);
}

/** 解析响应体：204 / 空体返回 null，其余按 JSON 解析。 */
async function parseBody(response: Response): Promise<unknown> {
  if (response.status === 204) {
    return null;
  }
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

/**
 * 统一请求出口：拼 URL、注入鉴权头、解析错误形态。
 * path 以 /api/ 或 /ws/ 开头；init 里不要自带 Authorization（会被鉴权头覆盖）。
 * 非 2xx 一律抛 ApiError；2xx 返回解析后的 JSON（可能是 null）。
 */
export async function request<T>(server: ServerEntry, path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  for (const [key, value] of Object.entries(authHeaders(server.auth))) {
    headers.set(key, value);
  }
  const response = await fetch(joinUrl(server.baseUrl, path), { ...init, headers });
  const body = await parseBody(response);
  if (!response.ok) {
    notifyUnauthorized(response.status);
    throw parseErrorBody(response.status, body);
  }
  return body as T;
}

/** GET 简写。 */
export function get<T>(server: ServerEntry, path: string): Promise<T> {
  return request<T>(server, path);
}

/** GET 二进制（附件图片等）：鉴权头同口径；非 2xx 抛 ApiError（错误体按 JSON
 *  解析容错），成功返回 Blob（图片走 objectURL 预览）。 */
export async function getBlob(server: ServerEntry, path: string): Promise<Blob> {
  const headers = new Headers();
  for (const [key, value] of Object.entries(authHeaders(server.auth))) {
    headers.set(key, value);
  }
  const response = await fetch(joinUrl(server.baseUrl, path), { headers });
  if (!response.ok) {
    notifyUnauthorized(response.status);
    const body = await parseBody(response);
    throw parseErrorBody(response.status, body);
  }
  return await response.blob();
}

/** 带 JSON 请求体的写操作简写。 */
export function send<T>(server: ServerEntry, method: string, path: string, body?: unknown): Promise<T> {
  return request<T>(server, path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}
