


import { beforeEach, describe, expect, it } from "vitest";

import { loadActiveServerId, loadServers } from "../lib/storage/servers";
import { initServers, selectActiveServer, useServersStore } from "./servers";

const ORIGIN = "http://localhost:5173";

beforeEach(() => {
  localStorage.clear();
  useServersStore.setState({ servers: [], activeServerId: null });
});

describe("initServers(automatic register)", () => {
  it("open: LOCAL current", () => {
    initServers(ORIGIN);
    const state = useServersStore.getState();
    expect(state.servers.length).toBe(1);

    expect(state.servers[0]).toMatchObject({ id: "srv_local", name: "LOCAL", baseUrl: ORIGIN, auth: { type: "none" } });
    expect(state.activeServerId).toBe("srv_local");

    expect(loadServers()[0]).toMatchObject({ id: "srv_local", name: "LOCAL", baseUrl: ORIGIN });
    expect(loadActiveServerId()).toBe("srv_local");
  });

  it("with list", () => {
    initServers(ORIGIN);
    useServersStore.getState().addServer({ name: "REMOTE", baseUrl: "http://h:2", auth: { type: "none" } });
    const before = useServersStore.getState().servers;
    initServers(ORIGIN);
    expect(useServersStore.getState().servers).toEqual(before);
    expect(useServersStore.getState().servers.length).toBe(2);
  });

  it("current server missing item →", () => {
    initServers(ORIGIN);
    localStorage.setItem("conductor.activeServer", "srv_gone");
    useServersStore.setState({ servers: [], activeServerId: null });
    initServers(ORIGIN);
    expect(useServersStore.getState().activeServerId).toBe("srv_local");
  });
});

describe("addServer / setActiveServer", () => {
  it("server automatic current", () => {
    initServers(ORIGIN);
    const entry = useServersStore.getState().addServer({ name: "B", baseUrl: "http://h:9", auth: { type: "none" } });
    expect(useServersStore.getState().servers.length).toBe(2);
    expect(loadServers().some((server) => server.id === entry.id)).toBe(true);
  });

  it("CONNECT switch current server", () => {
    initServers(ORIGIN);
    const entry = useServersStore.getState().addServer({ name: "B", baseUrl: "http://h:9", auth: { type: "none" } });
    useServersStore.getState().setActiveServer(entry.id);
    expect(useServersStore.getState().activeServerId).toBe(entry.id);
    expect(loadActiveServerId()).toBe(entry.id);
    expect(selectActiveServer(useServersStore.getState())?.name).toBe("B");
  });

  it("switch missing of id without", () => {
    initServers(ORIGIN);
    useServersStore.getState().setActiveServer("srv_nope");
    expect(useServersStore.getState().activeServerId).toBe("srv_local");
  });

  it("switch to current server: save", () => {
    initServers(ORIGIN);
    const entry = useServersStore.getState().addServer({ name: "B", baseUrl: "http://h:9", auth: { type: "none" } });
    useServersStore.getState().setActiveServer(entry.id);


    localStorage.setItem("conductor.activeServer", "srv_local");
    useServersStore.setState({ activeServerId: entry.id });
    const before = localStorage.getItem("conductor.activeServer");
    useServersStore.getState().setActiveServer(entry.id);
    expect(useServersStore.getState().activeServerId).toBe(entry.id);
    expect(localStorage.getItem("conductor.activeServer")).toBe(before);
  });
});

describe("removeServer(delete fall back)", () => {
  it("delete non- current server: current", () => {
    initServers(ORIGIN);
    const entry = useServersStore.getState().addServer({ name: "B", baseUrl: "http://h:9", auth: { type: "none" } });
    useServersStore.getState().removeServer(entry.id);
    expect(useServersStore.getState().activeServerId).toBe("srv_local");
    expect(useServersStore.getState().servers.length).toBe(1);
  });

  it("delete current server → automatic", () => {
    initServers(ORIGIN);
    const entry = useServersStore.getState().addServer({ name: "B", baseUrl: "http://h:9", auth: { type: "none" } });
    useServersStore.getState().setActiveServer(entry.id);
    useServersStore.getState().removeServer(entry.id);
    expect(useServersStore.getState().activeServerId).toBe("srv_local");
    expect(loadActiveServerId()).toBe("srv_local");
  });

  it("delete empty → LOCAL(current origin) current", () => {
    initServers(ORIGIN);
    useServersStore.getState().removeServer("srv_local");
    const state = useServersStore.getState();
    expect(state.servers.length).toBe(1);

    expect(state.servers[0]).toMatchObject({ id: "srv_local", name: "LOCAL", baseUrl: window.location.origin });
    expect(state.activeServerId).toBe("srv_local");
  });
});
