// 服务器 store 的 vitest：同源自动登记（§3.3-①）、当前服务器切换、
// 删除回退（删当前 → 剩余首条；删空 → 重建同源 LOCAL）、localStorage 落盘。

import { beforeEach, describe, expect, it } from "vitest";

import { loadActiveServerId, loadServers } from "../lib/storage/servers";
import { initServers, selectActiveServer, useServersStore } from "./servers";

const ORIGIN = "http://localhost:5173";

beforeEach(() => {
  localStorage.clear();
  useServersStore.setState({ servers: [], activeServerId: null });
});

describe("initServers（同源自动登记）", () => {
  it("首次打开：登记同源 LOCAL 并设为当前", () => {
    initServers(ORIGIN);
    const state = useServersStore.getState();
    expect(state.servers.length).toBe(1);
    // createdAt 是实时时间戳，断言其余字段
    expect(state.servers[0]).toMatchObject({ id: "srv_local", name: "LOCAL", baseUrl: ORIGIN, auth: { type: "none" } });
    expect(state.activeServerId).toBe("srv_local");
    // 落盘正确
    expect(loadServers()[0]).toMatchObject({ id: "srv_local", name: "LOCAL", baseUrl: ORIGIN });
    expect(loadActiveServerId()).toBe("srv_local");
  });

  it("再次启动：沿用已有清单，不重复登记", () => {
    initServers(ORIGIN);
    useServersStore.getState().addServer({ name: "REMOTE", baseUrl: "http://h:2", auth: { type: "none" } });
    const before = useServersStore.getState().servers;
    initServers(ORIGIN);
    expect(useServersStore.getState().servers).toEqual(before);
    expect(useServersStore.getState().servers.length).toBe(2);
  });

  it("当前服务器指针指向不存在的条目 → 回落清单首条", () => {
    initServers(ORIGIN);
    localStorage.setItem("conductor.activeServer", "srv_gone");
    useServersStore.setState({ servers: [], activeServerId: null });
    initServers(ORIGIN);
    expect(useServersStore.getState().activeServerId).toBe("srv_local");
  });
});

describe("addServer / setActiveServer", () => {
  it("添加服务器进清单并落盘；首台自动设为当前", () => {
    initServers(ORIGIN);
    const entry = useServersStore.getState().addServer({ name: "B", baseUrl: "http://h:9", auth: { type: "none" } });
    expect(useServersStore.getState().servers.length).toBe(2);
    expect(loadServers().some((server) => server.id === entry.id)).toBe(true);
  });

  it("CONNECT 切换当前服务器并落盘", () => {
    initServers(ORIGIN);
    const entry = useServersStore.getState().addServer({ name: "B", baseUrl: "http://h:9", auth: { type: "none" } });
    useServersStore.getState().setActiveServer(entry.id);
    expect(useServersStore.getState().activeServerId).toBe(entry.id);
    expect(loadActiveServerId()).toBe(entry.id);
    expect(selectActiveServer(useServersStore.getState())?.name).toBe("B");
  });

  it("切换不存在的 id 无效", () => {
    initServers(ORIGIN);
    useServersStore.getState().setActiveServer("srv_nope");
    expect(useServersStore.getState().activeServerId).toBe("srv_local");
  });

  it("切到当前服务器：相等短路，不重复持久化保存", () => {
    initServers(ORIGIN);
    const entry = useServersStore.getState().addServer({ name: "B", baseUrl: "http://h:9", auth: { type: "none" } });
    useServersStore.getState().setActiveServer(entry.id);
    // 回到 srv_local 后，再把 activeServerId 直接拨回 entry.id（绕过持久化保存），
    // 验证 setActiveServer 对「已是当前」的调用完全无副作用
    localStorage.setItem("conductor.activeServer", "srv_local");
    useServersStore.setState({ activeServerId: entry.id });
    const before = localStorage.getItem("conductor.activeServer");
    useServersStore.getState().setActiveServer(entry.id);
    expect(useServersStore.getState().activeServerId).toBe(entry.id);
    expect(localStorage.getItem("conductor.activeServer")).toBe(before);
  });
});

describe("removeServer（删除回退）", () => {
  it("删除非当前服务器：当前指针不动", () => {
    initServers(ORIGIN);
    const entry = useServersStore.getState().addServer({ name: "B", baseUrl: "http://h:9", auth: { type: "none" } });
    useServersStore.getState().removeServer(entry.id);
    expect(useServersStore.getState().activeServerId).toBe("srv_local");
    expect(useServersStore.getState().servers.length).toBe(1);
  });

  it("删除当前服务器 → 自动回退清单剩余首条", () => {
    initServers(ORIGIN);
    const entry = useServersStore.getState().addServer({ name: "B", baseUrl: "http://h:9", auth: { type: "none" } });
    useServersStore.getState().setActiveServer(entry.id);
    useServersStore.getState().removeServer(entry.id);
    expect(useServersStore.getState().activeServerId).toBe("srv_local");
    expect(loadActiveServerId()).toBe("srv_local");
  });

  it("删空 → 重建同源 LOCAL（当前页面 origin）并设为当前", () => {
    initServers(ORIGIN);
    useServersStore.getState().removeServer("srv_local");
    const state = useServersStore.getState();
    expect(state.servers.length).toBe(1);
    // 重建取当前页面 origin（store 内读 window.location.origin）
    expect(state.servers[0]).toMatchObject({ id: "srv_local", name: "LOCAL", baseUrl: window.location.origin });
    expect(state.activeServerId).toBe("srv_local");
  });
});
