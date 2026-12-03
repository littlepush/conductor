import { beforeEach, describe, expect, it } from "vitest";

import { sessionRouteWithoutServerParam, syncSessionRoute } from "./sessionRouteSync";
import type { ServerEntry } from "../lib/api/types";
import { useFileViewerStore } from "../stores/fileViewer";
import { useServersStore } from "../stores/servers";
import { MAX_SESSION_INSTANCES, useSessionInstancesStore } from "../stores/sessionInstances";

const LOCAL: ServerEntry = {
  id: "srv_local",
  name: "LOCAL",
  baseUrl: "http://local.test",
  auth: { type: "none" },
  createdAt: "2026-10-29T00:00:00.000Z",
};
const REMOTE: ServerEntry = {
  id: "srv_remote",
  name: "REMOTE",
  baseUrl: "http://remote.invalid",
  auth: { type: "none" },
  createdAt: "2026-10-29T00:00:00.000Z",
};

describe("session route synchronization", () => {
  beforeEach(() => {
    useServersStore.setState({ servers: [LOCAL, REMOTE], activeServerId: LOCAL.id });
    useSessionInstancesStore.setState({ instances: [] });
    useFileViewerStore.setState({ target: null });
  });

  it("ignores a saved remote server in the route", () => {
    const hit = syncSessionRoute({
      pathname: "/session/cs_1",
      search: "?server=srv_remote",
    });

    expect(hit).toBe(true);
    expect(useSessionInstancesStore.getState().instances).toEqual([
      { serverId: LOCAL.id, sessionId: "cs_1" },
    ]);
    expect(useServersStore.getState().activeServerId).toBe(LOCAL.id);
  });

  it("leaves non-session routes unchanged", () => {
    expect(syncSessionRoute({ pathname: "/", search: "?server=srv_remote" })).toBe(false);
    expect(useSessionInstancesStore.getState().instances).toEqual([]);
  });

  it("keeps the existing session instance order", () => {
    syncSessionRoute({ pathname: "/session/cs_1", search: "" });
    syncSessionRoute({ pathname: "/session/cs_2", search: "" });
    syncSessionRoute({ pathname: "/session/cs_1", search: "" });

    expect(useSessionInstancesStore.getState().instances.map((item) => item.sessionId)).toEqual([
      "cs_2",
      "cs_1",
    ]);
  });

  it("evicts the oldest session without changing the current Podium", () => {
    useFileViewerStore.getState().open({
      kind: "path",
      serverId: LOCAL.id,
      sessionId: "cs_0",
      path: "src/a.py",
      workdir: "/repo",
      diff: null,
    });
    for (let index = 0; index < MAX_SESSION_INSTANCES; index += 1) {
      syncSessionRoute({ pathname: `/session/cs_${index}`, search: "" });
    }

    syncSessionRoute({ pathname: "/session/cs_new", search: "" });

    expect(useSessionInstancesStore.getState().instances[0]).toEqual({
      serverId: LOCAL.id,
      sessionId: "cs_1",
    });
    expect(useFileViewerStore.getState().target).toBeNull();
  });
});

describe("sessionRouteWithoutServerParam", () => {
  it("removes only the obsolete server parameter", () => {
    expect(
      sessionRouteWithoutServerParam({
        pathname: "/session/cs_1",
        search: "?server=srv_remote&view=visual",
      }),
    ).toBe("/session/cs_1?view=visual");
  });

  it("returns the session path when server is the only parameter", () => {
    expect(
      sessionRouteWithoutServerParam({
        pathname: "/session/cs_1",
        search: "?server=srv_remote",
      }),
    ).toBe("/session/cs_1");
  });

  it("does not rewrite routes without an obsolete server parameter", () => {
    expect(sessionRouteWithoutServerParam({ pathname: "/session/cs_1", search: "" })).toBeNull();
    expect(sessionRouteWithoutServerParam({ pathname: "/", search: "?server=srv_remote" })).toBeNull();
  });
});
