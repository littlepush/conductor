// Vitest for the proxied-entry bootstrap: entry registration / correction,
// name alignment, and the expired-session redirect. The re-entry guard of
// redirectToLoginForExpiredSession is module state, so every case reloads
// the module graph via loadModules() and gets a clean flag plus a matching
// store / request instance (static imports would reach across resetModules
// into stale instances and the assertions would miss).

import { beforeEach, describe, expect, it, vi } from "vitest";

const SERVICE_ID = "0f4c9b2e-8a31-4d6f-9a52-1b7c3e5d4a10";
const SERVER_ID = `srv_p_${SERVICE_ID}`;
const ORIGIN = "http://127.0.0.1:8420";

interface TestModules {
  bootstrap: typeof import("./proxyEntryBootstrap");
  request: typeof import("../lib/api/request");
  servers: typeof import("../stores/servers");
  storage: typeof import("../lib/storage/servers");
}

/** Reset the module graph and return one coherent set: the bootstrap and the
 *  store / request modules it depends on, all from the same fresh graph. */
async function loadModules(): Promise<TestModules> {
  vi.resetModules();
  const [bootstrap, request, servers, storage] = await Promise.all([
    import("./proxyEntryBootstrap"),
    import("../lib/api/request"),
    import("../stores/servers"),
    import("../lib/storage/servers"),
  ]);
  return { bootstrap, request, servers, storage };
}

function makeServer(): import("../lib/api/types").ServerEntry {
  return {
    id: SERVER_ID,
    name: "REMOTE",
    baseUrl: `${ORIGIN}/p/${SERVICE_ID}`,
    auth: { type: "none" },
    createdAt: "2026-11-01T00:00:00.000Z",
  };
}

/** Replace the jsdom window.location (assign is not implemented; tests supply
 *  their own location object). */
function stubLocation(pathname: string, search = "", hash = ""): { assign: ReturnType<typeof vi.fn> } {
  const assign = vi.fn();
  Object.defineProperty(window, "location", {
    value: { assign, pathname, search, hash, origin: ORIGIN },
    writable: true,
    configurable: true,
  });
  return { assign };
}

/** Sequential fetch stub: responses come back in call order (the services
 *  prefetch of startProxyEntrySession consumes one, then the business
 *  request, then the /me verification). */
function stubFetchQueue(responses: { status: number; body?: unknown }[]): ReturnType<typeof vi.fn> {
  const queue = responses.map(
    (item) =>
      new Response(item.status === 204 ? null : JSON.stringify(item.body ?? {}), {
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

describe("applyProxyEntryBootstrap (entry registration)", () => {
  it("local path returns null and leaves the list untouched", async () => {
    stubLocation("/web/");
    const { bootstrap, storage } = await loadModules();
    expect(bootstrap.applyProxyEntryBootstrap()).toBeNull();
    expect(storage.loadServers()).toEqual([]);
  });

  it("proxied entry: registers origin + /p/{id} and makes it active", async () => {
    stubLocation(`/p/${SERVICE_ID}/web/`);
    const { bootstrap, servers, storage } = await loadModules();
    const entry = bootstrap.applyProxyEntryBootstrap();
    expect(entry).toEqual({ serviceId: SERVICE_ID });
    // initServers runs after the bootstrap (main.tsx order) and reads the
    // list that already contains the entry.
    servers.initServers(ORIGIN);
    const state = servers.useServersStore.getState();
    expect(state.activeServerId).toBe(SERVER_ID);
    const proxy = state.servers.find((server) => server.id === SERVER_ID);
    expect(proxy).toMatchObject({
      name: "REMOTE",
      baseUrl: `${ORIGIN}/p/${SERVICE_ID}`,
      auth: { type: "none" },
    });
    expect(storage.loadActiveServerId()).toBe(SERVER_ID);
  });

  it("existing entry is corrected, not duplicated: baseUrl fixed, auth pinned to NONE", async () => {
    stubLocation(`/p/${SERVICE_ID}/web/`);
    const { bootstrap, storage } = await loadModules();
    // Seed a stale entry: drifted baseUrl + token auth.
    localStorage.setItem(
      "conductor.servers",
      JSON.stringify({
        version: 1,
        items: [
          {
            id: SERVER_ID,
            name: "studio",
            baseUrl: `${ORIGIN}/p/stale`,
            auth: { type: "token", token: "t" },
            createdAt: "2026-11-01T00:00:00.000Z",
          },
        ],
      }),
    );
    bootstrap.applyProxyEntryBootstrap();
    const proxy = storage.loadServers().find((server) => server.id === SERVER_ID);
    expect(proxy).toMatchObject({
      name: "studio", // name kept until refreshProxyServerName aligns it
      baseUrl: `${ORIGIN}/p/${SERVICE_ID}`,
      auth: { type: "none" },
    });
    expect(storage.loadServers().length).toBe(1);
  });
});

describe("refreshProxyServerName (name alignment)", () => {
  it("writes the matched service name into the entry", async () => {
    stubLocation(`/p/${SERVICE_ID}/web/`);
    const { bootstrap, servers } = await loadModules();
    bootstrap.applyProxyEntryBootstrap();
    servers.initServers(ORIGIN);
    stubFetchQueue([
      {
        status: 200,
        body: {
          items: [
            { id: "another", name: "elsewhere" },
            { id: SERVICE_ID, name: "studio" },
          ],
        },
      },
    ]);
    await bootstrap.refreshProxyServerName(SERVER_ID, SERVICE_ID);
    expect(servers.useServersStore.getState().servers.find((s) => s.id === SERVER_ID)?.name).toBe(
      "studio",
    );
  });

  it("401 jumps to login and carries the return address", async () => {
    const location = stubLocation(`/p/${SERVICE_ID}/web/`, "?x=1");
    const { bootstrap } = await loadModules();
    stubFetchQueue([
      { status: 401, body: { error: { code: "unauthorized", message: "authentication required" } } },
    ]);
    await bootstrap.refreshProxyServerName(SERVER_ID, SERVICE_ID);
    expect(location.assign).toHaveBeenCalledWith(
      `/login?next=${encodeURIComponent(`/p/${SERVICE_ID}/web/?x=1`)}`,
    );
  });

  it("401 return address keeps the hash route", async () => {
    const location = stubLocation(`/p/${SERVICE_ID}/web/`, "", "#/session/cs_1");
    const { bootstrap } = await loadModules();
    stubFetchQueue([
      { status: 401, body: { error: { code: "unauthorized", message: "authentication required" } } },
    ]);
    await bootstrap.refreshProxyServerName(SERVER_ID, SERVICE_ID);
    expect(location.assign).toHaveBeenCalledWith(
      `/login?next=${encodeURIComponent(`/p/${SERVICE_ID}/web/#/session/cs_1`)}`,
    );
  });

  it("network failure keeps the placeholder and stays on the page", async () => {
    const location = stubLocation(`/p/${SERVICE_ID}/web/`);
    const { bootstrap, servers } = await loadModules();
    bootstrap.applyProxyEntryBootstrap();
    servers.initServers(ORIGIN);
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("network down")));
    await bootstrap.refreshProxyServerName(SERVER_ID, SERVICE_ID);
    expect(location.assign).not.toHaveBeenCalled();
    expect(servers.useServersStore.getState().servers.find((s) => s.id === SERVER_ID)?.name).toBe(
      "REMOTE",
    );
  });
});

describe("401 fallback (startProxyEntrySession)", () => {
  it("API 401 -> verify against conductor -> confirmed expiry redirects", async () => {
    const location = stubLocation(`/p/${SERVICE_ID}/web/`);
    const { bootstrap, request } = await loadModules();
    // Queue: (1) the services prefetch of startProxyEntrySession (200, no
    // redirect), (2) the business API (401, triggers the fallback),
    // (3) the /me verification (401, confirms expiry -> redirect).
    const fetchMock = stubFetchQueue([
      { status: 200, body: { items: [{ id: SERVICE_ID, name: "studio" }] } },
      { status: 401, body: { error: { code: "unauthorized", message: "authentication required" } } },
      { status: 401, body: { error: { code: "unauthorized", message: "authentication required" } } },
    ]);
    bootstrap.applyProxyEntryBootstrap();
    bootstrap.startProxyEntrySession({ serviceId: SERVICE_ID });
    await expect(request.request(makeServer(), "/api/sessions")).rejects.toMatchObject({
      status: 401,
    });
    await vi.waitFor(() => {
      expect(location.assign).toHaveBeenCalledWith(
        `/login?next=${encodeURIComponent(`/p/${SERVICE_ID}/web/`)}`,
      );
    });
    expect(fetchMock.mock.calls.some(([url]) => String(url) === "/api/conductor/me")).toBe(true);
    request.setUnauthorizedHandler(null);
  });

  it("session still valid (/me 200) -> no redirect", async () => {
    const location = stubLocation(`/p/${SERVICE_ID}/web/`);
    const { bootstrap, request } = await loadModules();
    // Queue: (1) services prefetch (200), (2) business API (401, podium side),
    // (3) /me (200, session valid).
    const fetchMock = stubFetchQueue([
      { status: 200, body: { items: [{ id: SERVICE_ID, name: "studio" }] } },
      { status: 401, body: { error: { code: "unauthorized", message: "podium says no" } } },
      { status: 200, body: { user: { id: "u", email: "a@b.c" } } },
    ]);
    bootstrap.applyProxyEntryBootstrap();
    bootstrap.startProxyEntrySession({ serviceId: SERVICE_ID });
    await expect(request.request(makeServer(), "/api/sessions")).rejects.toMatchObject({
      status: 401,
    });
    // After the /me verification completed with 200 the page stays put.
    await vi.waitFor(() => {
      expect(fetchMock.mock.calls.some(([url]) => String(url) === "/api/conductor/me")).toBe(true);
    });
    expect(location.assign).not.toHaveBeenCalled();
    request.setUnauthorizedHandler(null);
  });
});
