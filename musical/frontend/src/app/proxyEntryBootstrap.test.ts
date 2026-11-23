// 代理入口引导的 vitest：条目登记 / 校正、名称对齐、401 会话过期跳登录。
// redirectToLoginForExpiredSession 的防重入标记是模块级状态：每个用例通过
// loadModules() 重置模块图并动态 import，拿到干净的标记与同图的 store /
// request 实例（静态 import 会跨 resetModules 引到旧实例，断言对不上）。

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

/** 重置模块图后取一组同图模块：bootstrap 与它依赖的 store / request 同源。 */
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

/** 替换 jsdom 的 window.location（assign 默认未实现；测试自己给假 location）。 */
function stubLocation(pathname: string, search = ""): { assign: ReturnType<typeof vi.fn> } {
  const assign = vi.fn();
  Object.defineProperty(window, "location", {
    value: { assign, pathname, search, origin: ORIGIN },
    writable: true,
    configurable: true,
  });
  return { assign };
}

/** 顺序 fetch 桩：按调用次序逐个返回（startProxyEntrySession 的 services 预取
 *  会先消费一条，随后是业务请求与 /me 核实）。 */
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

describe("applyProxyEntryBootstrap（登记代理条目）", () => {
  it("本地路径返回 null，清单不动", async () => {
    stubLocation("/web/");
    const { bootstrap, storage } = await loadModules();
    expect(bootstrap.applyProxyEntryBootstrap()).toBeNull();
    expect(storage.loadServers()).toEqual([]);
  });

  it("代理入口：登记「来源 + /p/{id}」条目并设为当前", async () => {
    stubLocation(`/p/${SERVICE_ID}/web/`);
    const { bootstrap, servers, storage } = await loadModules();
    const entry = bootstrap.applyProxyEntryBootstrap();
    expect(entry).toEqual({ serviceId: SERVICE_ID });
    // initServers 在引导之后调用（main.tsx 顺序），读到的清单已含条目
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

  it("已有时不重复登记：校正 baseUrl 并固定 NONE 鉴权", async () => {
    stubLocation(`/p/${SERVICE_ID}/web/`);
    const { bootstrap, storage } = await loadModules();
    // 预置一个旧条目：baseUrl 漂移 + 带 token 鉴权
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
      name: "studio", // 名称保留，等 refreshProxyServerName 对齐
      baseUrl: `${ORIGIN}/p/${SERVICE_ID}`,
      auth: { type: "none" },
    });
    expect(storage.loadServers().length).toBe(1);
  });
});

describe("refreshProxyServerName（名称对齐）", () => {
  it("服务列表命中 → 名称写入条目", async () => {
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

  it("401 → 跳登录并携带回跳地址", async () => {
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

  it("网络失败：保留占位名，不跳转", async () => {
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

describe("401 兜底（startProxyEntrySession）", () => {
  it("API 收到 401 → 向 conductor 核实 → 会话过期才跳登录", async () => {
    const location = stubLocation(`/p/${SERVICE_ID}/web/`);
    const { bootstrap, request } = await loadModules();
    // 队列：① startProxyEntrySession 的 services 预取（200，不触发跳转）
    //        ② 业务 API（401）→ 触发兜底
    //        ③ /me 核实（401）→ 确认会话过期 → 跳登录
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

  it("会话有效（/me 200）→ 不跳转", async () => {
    const location = stubLocation(`/p/${SERVICE_ID}/web/`);
    const { bootstrap, request } = await loadModules();
    // 队列：① services 预取（200）② 业务 API（401，podium 侧）③ /me（200，会话有效）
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
    // /me 核实完成且给出 200 之后，仍然停留在本页
    await vi.waitFor(() => {
      expect(fetchMock.mock.calls.some(([url]) => String(url) === "/api/conductor/me")).toBe(true);
    });
    expect(location.assign).not.toHaveBeenCalled();
    request.setUnauthorizedHandler(null);
  });
});
