


import { beforeEach, describe, expect, it, vi } from "vitest";

import { closeInstance, closeServerInstances, currentInstanceFromLocation } from "./closeInstance";
import type { ServerEntry } from "../../lib/api/types";
import { useDraftStore } from "../../stores/draft";
import { useFileViewerStore } from "../../stores/fileViewer";
import { useServersStore } from "../../stores/servers";
import { useSessionInstancesStore } from "../../stores/sessionInstances";
import { useTerminalSessionsStore } from "../../stores/terminalSessions";

const SERVER_A: ServerEntry = {
  id: "srv_a",
  name: "A",
  baseUrl: "http://a.local",
  auth: { type: "none" },
  createdAt: "2026-10-29T00:00:00.000Z",
};

function fakeNavigate() {
  return vi.fn<(to: string) => void>();
}

describe("closeInstance(× close tab)", () => {
  beforeEach(() => {
    useServersStore.setState({ servers: [SERVER_A], activeServerId: "srv_a" });
    useSessionInstancesStore.setState({ instances: [] });
    useDraftStore.setState({ drafts: {} });
    useFileViewerStore.setState({ target: null });
  });

  it("close current instance: + uninstall, (D1, non-empty)", () => {
    const { touch } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "cs_1" });
    touch({ serverId: "srv_a", sessionId: "cs_2" });
    touch({ serverId: "srv_a", sessionId: "cs_3" });
    useDraftStore.getState().updateDraft("cs_3", { text: "draft" });
    const navigate = fakeNavigate();

    closeInstance({ serverId: "srv_a", sessionId: "cs_3" }, { serverId: "srv_a", sessionId: "cs_3" }, navigate);

    const nav = navigate as unknown as ReturnType<typeof vi.fn>;
    expect(nav).toHaveBeenCalledWith("/session/cs_2?server=srv_a");
    expect(useSessionInstancesStore.getState().instances.map((i) => i.sessionId)).toEqual([
      "cs_1",
      "cs_2",
    ]);
    expect(useDraftStore.getState().drafts["cs_3"]).toBeUndefined();
  });

  it("empty (#/)", () => {
    useSessionInstancesStore.getState().touch({ serverId: "srv_a", sessionId: "cs_1" });
    const navigate = fakeNavigate();

    closeInstance({ serverId: "srv_a", sessionId: "cs_1" }, { serverId: "srv_a", sessionId: "cs_1" }, navigate);

    expect(navigate).toHaveBeenCalledWith("/");
  });

  it("close non- current instance: + uninstall, ()", () => {
    const { touch } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "cs_1" });
    touch({ serverId: "srv_a", sessionId: "cs_2" });
    useDraftStore.getState().updateDraft("cs_1", { text: "draft" });
    const navigate = fakeNavigate();

    closeInstance(
      { serverId: "srv_a", sessionId: "cs_1" },
      { serverId: "srv_a", sessionId: "cs_2" },
      navigate,
    );

    expect(navigate).not.toHaveBeenCalled();
    expect(useSessionInstancesStore.getState().instances.map((i) => i.sessionId)).toEqual(["cs_2"]);
    expect(useDraftStore.getState().drafts["cs_1"]).toBeUndefined();
  });

  it("when close drawer; when leave unchanged", () => {
    const { touch } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "cs_1" });
    touch({ serverId: "srv_a", sessionId: "cs_2" });
    useFileViewerStore.getState().open({
      kind: "path",
      serverId: "srv_a",
      sessionId: "cs_1",
      path: "src/a.py",
      workdir: "/repo",
      diff: null,
    });

    closeInstance({ serverId: "srv_a", sessionId: "cs_2" }, { serverId: "srv_a", sessionId: "cs_2" }, fakeNavigate());

    expect(useFileViewerStore.getState().target?.sessionId).toBe("cs_1");

    closeInstance({ serverId: "srv_a", sessionId: "cs_1" }, { serverId: "srv_a", sessionId: "cs_1" }, fakeNavigate());

    expect(useFileViewerStore.getState().target).toBeNull();
  });
});

describe("closeServerInstances(server delete synchronize)", () => {
  beforeEach(() => {
    useServersStore.setState({ servers: [SERVER_A], activeServerId: "srv_a" });
    useSessionInstancesStore.setState({ instances: [] });
    useDraftStore.setState({ drafts: {} });
    useFileViewerStore.setState({ target: null });
    useTerminalSessionsStore.setState({ open: false, sessions: [], activeId: null, counters: {} });
  });

  it("delete server: the server other server terminal preserve", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.ensure("srv_b");
    store.ensure("srv_c");

    closeServerInstances("srv_a", null, fakeNavigate());

    expect(useTerminalSessionsStore.getState().sessions.map((item) => item.serverId)).toEqual(["srv_b", "srv_c"]);
  });

  it("delete server: the server clear draft", () => {
    const { touch } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "cs_1" });
    touch({ serverId: "srv_a", sessionId: "cs_2" });
    touch({ serverId: "srv_b", sessionId: "cs_9" });
    useDraftStore.getState().updateDraft("cs_1", { text: "a" });
    useDraftStore.getState().updateDraft("cs_2", { text: "b" });
    useDraftStore.getState().updateDraft("cs_9", { text: "keep" });
    const navigate = fakeNavigate();

    closeServerInstances("srv_a", null, navigate);

    expect(useSessionInstancesStore.getState().instances).toEqual([
      { serverId: "srv_b", sessionId: "cs_9" },
    ]);
    expect(useDraftStore.getState().drafts["cs_1"]).toBeUndefined();
    expect(useDraftStore.getState().drafts["cs_2"]).toBeUndefined();

    expect(useDraftStore.getState().drafts["cs_9"]).toBeDefined();
    expect(navigate).not.toHaveBeenCalled();
  });

  it("server during", () => {
    const { touch } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "cs_1" });
    touch({ serverId: "srv_b", sessionId: "cs_8" });
    touch({ serverId: "srv_a", sessionId: "cs_2" });
    const navigate = fakeNavigate();

    closeServerInstances("srv_a", { serverId: "srv_a", sessionId: "cs_2" }, navigate);


    expect(navigate).toHaveBeenCalledWith(
      "/session/cs_8?server=srv_b",
    );
  });

  it("server during without return empty", () => {
    useSessionInstancesStore.getState().touch({ serverId: "srv_a", sessionId: "cs_1" });
    const navigate = fakeNavigate();

    closeServerInstances("srv_a", { serverId: "srv_a", sessionId: "cs_1" }, navigate);

    expect(navigate).toHaveBeenCalledWith("/");
  });

  it("current server ()", () => {
    const navigate = fakeNavigate();

    closeServerInstances("srv_a", { serverId: "srv_a", sessionId: "cs_x" }, navigate);

    expect(navigate).toHaveBeenCalledWith("/");
  });
});

describe("currentInstanceFromLocation", () => {
  beforeEach(() => {
    useServersStore.setState({ servers: [SERVER_A], activeServerId: "srv_a" });
  });

  it("session default server fall back current server", () => {
    expect(currentInstanceFromLocation({ pathname: "/session/cs_1", search: "" })).toEqual({
      serverId: "srv_a",
      sessionId: "cs_1",
    });
    expect(
      currentInstanceFromLocation({ pathname: "/session/cs_1", search: "?server=srv_b" }),
    ).toEqual({ serverId: "srv_b", sessionId: "cs_1" });
  });

  it("empty return null", () => {
    expect(currentInstanceFromLocation({ pathname: "/", search: "" })).toBeNull();
  });
});
