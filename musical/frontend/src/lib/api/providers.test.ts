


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

describe("listProviders error branch", () => {
  it("non- JSON error (agent 502 HTML) ApiError instead of SyntaxError", async () => {
    stubRaw(502, "<html>Bad Gateway</html>", { "Content-Type": "text/html" });
    const error = await listProviders(SERVER).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(502);
    expect((error as ApiError).code).toBe("unknown");
  });

  it("§1.2 state error code and message", async () => {
    stubRaw(401, JSON.stringify({ error: { code: "unauthorized", message: "cloud jade iris sage failure" } }));
    const error = await listProviders(SERVER).catch((e: unknown) => e);
    expect((error as ApiError).code).toBe("unauthorized");
    expect((error as ApiError).message).toBe("cloud jade iris sage failure");
  });

  it("success response return list", async () => {
    stubRaw(200, JSON.stringify({ items: [{ provider: "opencode", ok: true, collected_at: null }] }));
    const result = await listProviders(SERVER);
    expect(result.items).toHaveLength(1);
    expect(result.items[0].provider).toBe("opencode");
  });
});

describe("fetchMetadata error branch", () => {
  it("non- JSON error ApiError instead of SyntaxError", async () => {
    stubRaw(502, "<html>Bad Gateway</html>");
    const error = await fetchMetadata(SERVER).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(502);
  });

  it("502 metadata_timeout code; response return", async () => {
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
