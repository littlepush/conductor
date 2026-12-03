


import { beforeEach, describe, expect, it, vi } from "vitest";

import { closeInstance, currentInstanceFromLocation } from "./closeInstance";
import type { ServerEntry } from "../../lib/api/types";
import { useDraftStore } from "../../stores/draft";
import { useFileViewerStore } from "../../stores/fileViewer";
import { useServersStore } from "../../stores/servers";
import { useSessionInstancesStore } from "../../stores/sessionInstances";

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
    useDraftStore.getState().updateDraft("cs_3", { text: "草稿" });
    const navigate = fakeNavigate();

    closeInstance({ serverId: "srv_a", sessionId: "cs_3" }, { serverId: "srv_a", sessionId: "cs_3" }, navigate);

    const nav = navigate as unknown as ReturnType<typeof vi.fn>;
    expect(nav).toHaveBeenCalledWith("/session/cs_2");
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
    useDraftStore.getState().updateDraft("cs_1", { text: "草稿" });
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

describe("currentInstanceFromLocation", () => {
  beforeEach(() => {
    useServersStore.setState({ servers: [SERVER_A], activeServerId: "srv_a" });
  });

  it("session routes always use the current Podium", () => {
    expect(currentInstanceFromLocation({ pathname: "/session/cs_1", search: "" })).toEqual({
      serverId: "srv_a",
      sessionId: "cs_1",
    });
    expect(
      currentInstanceFromLocation({ pathname: "/session/cs_1", search: "?server=srv_b" }),
    ).toEqual({ serverId: "srv_a", sessionId: "cs_1" });
  });

  it("empty return null", () => {
    expect(currentInstanceFromLocation({ pathname: "/", search: "" })).toBeNull();
  });
});
