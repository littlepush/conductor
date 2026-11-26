



import type { AuthConfig, ServerEntry } from "./types";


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


export function joinUrl(baseUrl: string, path: string): string {
  const base = baseUrl.endsWith("/") ? baseUrl.slice(0, -1) : baseUrl;
  const suffix = path.startsWith("/") ? path : `/${path}`;
  return `${base}${suffix}`;
}

interface ErrorBody {
  error?: { code?: unknown; message?: unknown };
}


function parseErrorBody(status: number, body: unknown): ApiError {
  const parsed = (body ?? {}) as ErrorBody;
  const code = typeof parsed.error?.code === "string" ? parsed.error.code : "unknown";
  const message = typeof parsed.error?.message === "string" ? parsed.error.message : `HTTP ${status}`;
  return new ApiError(status, code, message);
}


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


export function get<T>(server: ServerEntry, path: string): Promise<T> {
  return request<T>(server, path);
}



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


export function send<T>(server: ServerEntry, method: string, path: string, body?: unknown): Promise<T> {
  return request<T>(server, path, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}
