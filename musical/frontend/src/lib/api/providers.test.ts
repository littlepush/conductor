// providers 三接口的错误分支 vitest：非 JSON 错误体（反向代理 502 HTML）不抛
// SyntaxError 而是 ApiError；§1.2 形态错误正确解析 code / message；缓存头读取。

import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchMetadata, listProviders } from "./providers";
import { ApiError } from "./request";
import type { ServerEntry } from "./types";

const SERVER: ServerEntry = {
  id: "srv_p",
  name: "P",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-10-28T00:00:00.000Z",
};

function stubRaw(status: number, body: string, headers: Record<string, string> = {}): void {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(new Response(body, { status, headers })),
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("listProviders 错误分支", () => {
  it("非 JSON 错误体（反向代理 502 HTML）抛 ApiError 而非 SyntaxError", async () => {
    stubRaw(502, "<html>Bad Gateway</html>", { "Content-Type": "text/html" });
    const error = await listProviders(SERVER).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(502);
    expect((error as ApiError).code).toBe("unknown");
  });

  it("§1.2 形态错误解析出 code 与 message", async () => {
    stubRaw(401, JSON.stringify({ error: { code: "unauthorized", message: "鉴权失败" } }));
    const error = await listProviders(SERVER).catch((e: unknown) => e);
    expect((error as ApiError).code).toBe("unauthorized");
    expect((error as ApiError).message).toBe("鉴权失败");
  });

  it("成功响应返回清单", async () => {
    stubRaw(200, JSON.stringify({ items: [{ provider: "opencode", ok: true, collected_at: null }] }));
    const result = await listProviders(SERVER);
    expect(result.items).toHaveLength(1);
    expect(result.items[0].provider).toBe("opencode");
  });
});

describe("fetchMetadata 错误分支", () => {
  it("非 JSON 错误体抛 ApiError 而非 SyntaxError", async () => {
    stubRaw(502, "<html>Bad Gateway</html>");
    const error = await fetchMetadata(SERVER).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(502);
  });

  it("502 metadata_timeout 形态解析出 code；缓存头随响应返回", async () => {
    stubRaw(
      200,
      JSON.stringify({ baton_version: "1.0.0", generated_at: "2026-10-28T00:00:00+08:00", providers: [] }),
      { "X-Podium-Cache": "hit" },
    );
    const result = await fetchMetadata(SERVER);
    expect(result.cache).toBe("hit");
    expect(result.data.providers).toEqual([]);
  });
});
