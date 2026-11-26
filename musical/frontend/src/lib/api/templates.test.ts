import { afterEach, describe, expect, it, vi } from "vitest";

import { listTemplates } from "./templates";
import type { ServerEntry } from "./types";

const server: ServerEntry = {
  id: "srv_templates",
  name: "Templates",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-11-18T00:00:00.000Z",
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("documented behavior", () => {
  it("reads every page when the caller does not request one page", async () => {
    const pages = [
      { items: Array.from({ length: 200 }, (_, index) => ({ name: `t${index}` })), total: 401 },
      { items: Array.from({ length: 200 }, (_, index) => ({ name: `t${index + 200}` })), total: 401 },
      { items: [{ name: "t400" }], total: 401 },
    ];
    const fetchMock = vi.fn().mockImplementation(async () => {
      const page = pages.shift();
      return new Response(JSON.stringify(page), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const result = await listTemplates(server);

    expect(result.items).toHaveLength(401);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls.map(([url]) => String(url))).toEqual([
      "http://127.0.0.1:4099/api/templates?limit=200&offset=0",
      "http://127.0.0.1:4099/api/templates?limit=200&offset=200",
      "http://127.0.0.1:4099/api/templates?limit=200&offset=400",
    ]);
  });

  it("keeps explicit pagination for selectors that load incrementally", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ items: [], total: 0 }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await listTemplates(server, { limit: 100, offset: 300 });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(String(fetchMock.mock.calls[0][0])).toBe(
      "http://127.0.0.1:4099/api/templates?limit=100&offset=300",
    );
  });
});
