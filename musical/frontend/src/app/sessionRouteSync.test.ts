


import { beforeEach, describe, expect, it } from "vitest";

import { sessionRouteWithServerParam, syncSessionRoute } from "./sessionRouteSync";
import type { ServerEntry } from "../lib/api/types";
import { useFileViewerStore } from "../stores/fileViewer";
import { useServersStore } from "../stores/servers";
import { MAX_SESSION_INSTANCES, useSessionInstancesStore } from "../stores/sessionInstances";

const SERVER_A: ServerEntry = {
  id: "srv_a",
  name: "A",
  baseUrl: "http://a.local",
  auth: { type: "none" },
  createdAt: "2026-10-29T00:00:00.000Z",
};
const SERVER_B: ServerEntry = {
  id: "srv_b",
  name: "B",
  baseUrl: "http://b.local",
  auth: { type: "none" },
  createdAt: "2026-10-29T00:00:00.000Z",
};

describe("session route synchronization", () => {
  beforeEach(() => {
    useServersStore.setState({ servers: [SERVER_A, SERVER_B], activeServerId: "srv_a" });
    useSessionInstancesStore.setState({ instances: [] });
    useFileViewerStore.setState({ target: null });
  });

  it("/session/:sid?server= trigger touch + current server follow (D2)", () => {
    const hit = syncSessionRoute({ pathname: "/session/cs_1", search: "?server=srv_b" });
    expect(hit).toBe(true);
    expect(useSessionInstancesStore.getState().instances).toEqual([
      { serverId: "srv_b", sessionId: "cs_1" },
    ]);
    expect(useServersStore.getState().activeServerId).toBe("srv_b");
  });

  it("default server current server,activeServer unchanged (not-found)", () => {
    const hit = syncSessionRoute({ pathname: "/session/cs_unknown", search: "" });
    expect(hit).toBe(true);

    expect(useSessionInstancesStore.getState().instances).toEqual([
      { serverId: "srv_a", sessionId: "cs_unknown" },
    ]);
    expect(useServersStore.getState().activeServerId).toBe("srv_a");
  });

  it("empty (/) touch, server", () => {
    useSessionInstancesStore.getState().touch({ serverId: "srv_a", sessionId: "cs_1" });
    const hit = syncSessionRoute({ pathname: "/", search: "" });
    expect(hit).toBe(false);
    expect(useSessionInstancesStore.getState().instances).toHaveLength(1);
    expect(useServersStore.getState().activeServerId).toBe("srv_a");
  });

  it("settings during path touch", () => {
    const hit = syncSessionRoute({ pathname: "/settings/servers", search: "" });
    expect(hit).toBe(false);
    expect(useSessionInstancesStore.getState().instances).toHaveLength(0);
  });

  it("server () server", () => {
    const hit = syncSessionRoute({ pathname: "/session/cs_1", search: "?server=srv_fake" });
    expect(hit).toBe(false);
    expect(useSessionInstancesStore.getState().instances).toHaveLength(0);
    expect(useServersStore.getState().activeServerId).toBe("srv_a");
  });

  it("during same session:touch", () => {
    syncSessionRoute({ pathname: "/session/cs_1", search: "?server=srv_a" });
    syncSessionRoute({ pathname: "/session/cs_2", search: "?server=srv_a" });
    syncSessionRoute({ pathname: "/session/cs_1", search: "?server=srv_a" });
    expect(useSessionInstancesStore.getState().instances.map((i) => i.sessionId)).toEqual([
      "cs_2",
      "cs_1",
    ]);
  });

  it("LRU evict: when return (draft preserve)", () => {

    useFileViewerStore.getState().open({
      kind: "path",
      serverId: "srv_a",
      sessionId: "cs_0",
      path: "src/a.py",
      workdir: "/repo",
      diff: null,
    });
    for (let i = 0; i < MAX_SESSION_INSTANCES; i += 1) {
      syncSessionRoute({ pathname: `/session/cs_${i}`, search: "?server=srv_a" });
    }

    syncSessionRoute({ pathname: "/session/cs_new", search: "?server=srv_a" });
    expect(useSessionInstancesStore.getState().instances.map((i) => i.sessionId)[0]).toBe("cs_1");
    expect(useFileViewerStore.getState().target).toBeNull();
  });

  it("LRU evict: when", () => {
    useFileViewerStore.getState().open({
      kind: "path",
      serverId: "srv_a",
      sessionId: "cs_kept",
      path: "src/b.py",
      workdir: "/repo",
      diff: null,
    });
    for (let i = 0; i < MAX_SESSION_INSTANCES; i += 1) {
      syncSessionRoute({ pathname: `/session/cs_${i}`, search: "?server=srv_a" });
    }
    syncSessionRoute({ pathname: "/session/cs_kept", search: "?server=srv_a" });
    syncSessionRoute({ pathname: "/session/cs_new", search: "?server=srv_a" });

    expect(useFileViewerStore.getState().target?.sessionId).toBe("cs_kept");
  });
});

describe("sessionRouteWithServerParam(without URL phase 2 review P2 fix)", () => {
  beforeEach(() => {
    useServersStore.setState({ servers: [SERVER_A, SERVER_B], activeServerId: "srv_a" });
    useSessionInstancesStore.setState({ instances: [] });
  });

  it("without server session route: current server return replace path", () => {
    expect(sessionRouteWithServerParam({ pathname: "/session/cs_1", search: "" })).toBe(
      "/session/cs_1?server=srv_a",
    );
  });

  it("with server leave unchanged (null)", () => {
    expect(sessionRouteWithServerParam({ pathname: "/session/cs_1", search: "?server=srv_b" })).toBeNull();
  });

  it("non- session route / empty leave unchanged (null)", () => {
    expect(sessionRouteWithServerParam({ pathname: "/", search: "" })).toBeNull();
    expect(sessionRouteWithServerParam({ pathname: "/settings/servers", search: "" })).toBeNull();
  });

  it("current server (not-found rule,)", () => {
    useServersStore.setState({ activeServerId: "srv_fake" });
    expect(sessionRouteWithServerParam({ pathname: "/session/cs_1", search: "" })).toBeNull();
    useServersStore.setState({ activeServerId: null });
    expect(sessionRouteWithServerParam({ pathname: "/session/cs_1", search: "" })).toBeNull();
  });

  it("server and syncSessionRoute", () => {
    const target = sessionRouteWithServerParam({ pathname: "/session/cs_1", search: "" });
    expect(target).toBe("/session/cs_1?server=srv_a");

    syncSessionRoute({ pathname: "/session/cs_1", search: "?server=srv_a" });
    expect(useSessionInstancesStore.getState().instances).toEqual([
      { serverId: "srv_a", sessionId: "cs_1" },
    ]);
  });
});
