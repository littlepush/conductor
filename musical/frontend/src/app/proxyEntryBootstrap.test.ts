import { beforeEach, describe, expect, it, vi } from "vitest";

const SERVICE_ID = "0f4c9b2e-8a31-4d6f-9a52-1b7c3e5d4a10";
const ORIGIN = "http://127.0.0.1:8420";

interface TestModules {
  bootstrap: typeof import("./proxyEntryBootstrap");
  request: typeof import("../lib/api/request");
}

async function loadModules(): Promise<TestModules> {
  vi.resetModules();
  const [bootstrap, request] = await Promise.all([
    import("./proxyEntryBootstrap"),
    import("../lib/api/request"),
  ]);
  return { bootstrap, request };
}

function makeServer(): import("../lib/api/types").ServerEntry {
  return {
    id: "srv_local",
    name: "LOCAL",
    baseUrl: `${ORIGIN}/p/${SERVICE_ID}`,
    auth: { type: "none" },
    createdAt: "2026-11-01T00:00:00.000Z",
  };
}

function stubLocation(pathname: string, search = "", hash = ""): { assign: ReturnType<typeof vi.fn> } {
  const assign = vi.fn();
  Object.defineProperty(window, "location", {
    value: { assign, pathname, search, hash, origin: ORIGIN },
    writable: true,
    configurable: true,
  });
  return { assign };
}

function stubFetchQueue(responses: { status: number; body?: unknown }[]): ReturnType<typeof vi.fn> {
  const queue = responses.map(
    (item) =>
      new Response(JSON.stringify(item.body ?? {}), {
        status: item.status,
        headers: { "Content-Type": "application/json" },
      }),
  );
  const fn = vi.fn().mockImplementation(() => Promise.resolve(queue.shift()!));
  vi.stubGlobal("fetch", fn);
  return fn;
}

beforeEach(() => {
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe("applyProxyEntryBootstrap", () => {
  it("returns null for a direct entry", async () => {
    stubLocation("/web/");
    const { bootstrap } = await loadModules();
    expect(bootstrap.applyProxyEntryBootstrap()).toBeNull();
  });

  it("detects a Site entry without registering a server or requesting its name", async () => {
    stubLocation(`/p/${SERVICE_ID}/web/`);
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const { bootstrap } = await loadModules();

    const entry = bootstrap.applyProxyEntryBootstrap();
    expect(entry).toEqual({ serviceId: SERVICE_ID });
    bootstrap.startProxyEntrySession();

    expect(localStorage.getItem("conductor.servers")).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("Site session verification", () => {
  it("redirects only after the business request and Site check both return 401", async () => {
    const location = stubLocation(`/p/${SERVICE_ID}/web/`, "", "#/session/cs_1");
    const { bootstrap, request } = await loadModules();
    const fetchMock = stubFetchQueue([
      { status: 401, body: { error: { code: "unauthorized", message: "podium says no" } } },
      { status: 401, body: { error: { code: "unauthorized", message: "authentication required" } } },
    ]);

    bootstrap.startProxyEntrySession();
    await expect(request.request(makeServer(), "/api/sessions")).rejects.toMatchObject({ status: 401 });

    await vi.waitFor(() => {
      expect(location.assign).toHaveBeenCalledWith(
        `/login?next=${encodeURIComponent(`/p/${SERVICE_ID}/web/#/session/cs_1`)}`,
      );
    });
    expect(fetchMock.mock.calls.map(([url]) => String(url))).toEqual([
      `${ORIGIN}/p/${SERVICE_ID}/api/sessions`,
      "/api/conductor/me",
    ]);
    request.setUnauthorizedHandler(null);
  });

  it("keeps Musical open when the Site session remains valid", async () => {
    const location = stubLocation(`/p/${SERVICE_ID}/web/`);
    const { bootstrap, request } = await loadModules();
    const fetchMock = stubFetchQueue([
      { status: 401, body: { error: { code: "unauthorized", message: "podium says no" } } },
      { status: 200, body: { user: { id: "u" } } },
    ]);

    bootstrap.startProxyEntrySession();
    await expect(request.request(makeServer(), "/api/sessions")).rejects.toMatchObject({ status: 401 });
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));

    expect(location.assign).not.toHaveBeenCalled();
    request.setUnauthorizedHandler(null);
  });

  it("keeps Musical open when the Site check fails on the network", async () => {
    const location = stubLocation(`/p/${SERVICE_ID}/web/`);
    const { bootstrap, request } = await loadModules();
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ error: { code: "unauthorized" } }), { status: 401 }),
      )
      .mockRejectedValueOnce(new Error("network down"));
    vi.stubGlobal("fetch", fetchMock);

    bootstrap.startProxyEntrySession();
    await expect(request.request(makeServer(), "/api/sessions")).rejects.toMatchObject({ status: 401 });
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));

    expect(location.assign).not.toHaveBeenCalled();
    request.setUnauthorizedHandler(null);
  });
});
