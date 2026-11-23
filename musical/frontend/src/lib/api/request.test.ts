// REST 统一出口的 vitest：Basic / Bearer 头注入、§1.2 错误形态解析、URL 拼接。

import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, authHeaders, base64Encode, joinUrl, request, setUnauthorizedHandler } from "./request";
import type { ServerEntry } from "./types";

function makeServer(auth: ServerEntry["auth"]): ServerEntry {
  return { id: "srv_t", name: "T", baseUrl: "http://127.0.0.1:4099", auth, createdAt: "2026-10-28T00:00:00.000Z" };
}

function stubFetch(response: { status?: number; body?: unknown }): ReturnType<typeof vi.fn> {
  const status = response.status ?? 200;
  // 204 不允许带响应体（Response 构造器限制）
  const body = status === 204 ? null : response.body === undefined ? "" : JSON.stringify(response.body);
  const fn = vi.fn().mockResolvedValue(
    new Response(body, {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("authHeaders", () => {
  it("NONE 不加 Authorization 头", () => {
    expect(authHeaders({ type: "none" })).toEqual({});
  });

  it("TOKEN 注入 Bearer 头", () => {
    expect(authHeaders({ type: "token", token: "tok-abc" })).toEqual({
      Authorization: "Bearer tok-abc",
    });
  });

  it("BASIC 注入 Basic 头（user:password 的 base64）", () => {
    expect(authHeaders({ type: "basic", username: "alice", password: "s3cret" })).toEqual({
      Authorization: `Basic ${base64Encode("alice:s3cret")}`,
    });
  });

  it("base64 编码与标准 base64 一致", () => {
    expect(base64Encode("alice:s3cret")).toBe(btoa("alice:s3cret"));
  });
});

describe("joinUrl", () => {
  it("容忍 baseUrl 尾斜杠与 path 缺前导斜杠", () => {
    expect(joinUrl("http://h:1/", "/api/health")).toBe("http://h:1/api/health");
    expect(joinUrl("http://h:1", "api/health")).toBe("http://h:1/api/health");
  });
});

describe("request", () => {
  it("按服务器 baseUrl 拼 URL 并注入鉴权头", async () => {
    const fn = stubFetch({ body: { status: "ok" } });
    const server = makeServer({ type: "basic", username: "u", password: "p" });
    await request(server, "/api/health");
    const [url, init] = fn.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://127.0.0.1:4099/api/health");
    expect(new Headers(init.headers).get("Authorization")).toBe(`Basic ${base64Encode("u:p")}`);
  });

  it("Bearer 头注入（token 型服务器）", async () => {
    const fn = stubFetch({ body: {} });
    await request(makeServer({ type: "token", token: "tk" }), "/api/sessions");
    const [, init] = fn.mock.calls[0] as unknown as [string, RequestInit];
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer tk");
  });

  it("§1.2 错误形态解析成 ApiError（带 code 与 message）", async () => {
    stubFetch({ status: 409, body: { error: { code: "session_busy", message: "会话有在途 turn" } } });
    const error = await request(makeServer({ type: "none" }), "/api/sessions/cs_x").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(409);
    expect((error as ApiError).code).toBe("session_busy");
    expect((error as ApiError).message).toBe("会话有在途 turn");
  });

  it("错误形态不符时兜底 unknown / HTTP 状态", async () => {
    stubFetch({ status: 500, body: { unexpected: true } });
    const error = await request(makeServer({ type: "none" }), "/api/x").catch((e: unknown) => e);
    expect((error as ApiError).code).toBe("unknown");
    expect((error as ApiError).message).toBe("HTTP 500");
  });

  it("401 未授权错误", async () => {
    stubFetch({ status: 401, body: { error: { code: "unauthorized", message: "鉴权失败" } } });
    const error = await request(makeServer({ type: "none" }), "/api/sessions").catch((e: unknown) => e);
    expect((error as ApiError).code).toBe("unauthorized");
  });

  it("204 空响应返回 null", async () => {
    stubFetch({ status: 204 });
    const result = await request(makeServer({ type: "none" }), "/api/sessions/cs_x", { method: "DELETE" });
    expect(result).toBeNull();
  });
});

describe("global 401 hook", () => {
  afterEach(() => {
    setUnauthorizedHandler(null);
  });

  it("registered handler fires on 401 while the error still throws", async () => {
    stubFetch({ status: 401, body: { error: { code: "unauthorized", message: "鉴权失败" } } });
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    await expect(request(makeServer({ type: "none" }), "/api/sessions")).rejects.toMatchObject({
      status: 401,
    });
    expect(handler).toHaveBeenCalledWith(401);
  });

  it("non-401 answers do not fire the handler", async () => {
    stubFetch({ status: 404, body: { error: { code: "not_found", message: "x" } } });
    const handler = vi.fn();
    setUnauthorizedHandler(handler);
    await expect(request(makeServer({ type: "none" }), "/api/x")).rejects.toMatchObject({
      status: 404,
    });
    expect(handler).not.toHaveBeenCalled();
  });

  it("no handler registered: 401 behavior unchanged", async () => {
    stubFetch({ status: 401, body: { error: { code: "unauthorized", message: "鉴权失败" } } });
    await expect(request(makeServer({ type: "none" }), "/api/sessions")).rejects.toMatchObject({
      status: 401,
    });
  });
});
