


import { beforeEach, describe, expect, it } from "vitest";

import { installServerRemovalSync } from "./serverRemovalSync";
import { router } from "../router";
import type { ServerEntry } from "../lib/api/types";
import { useDraftStore } from "../stores/draft";
import { useServersStore } from "../stores/servers";
import { useSessionInstancesStore } from "../stores/sessionInstances";

const SERVER_A: ServerEntry = {
  id: "srv_a",
  name: "A",
  baseUrl: "http://a.local",
  auth: { type: "none" },
  createdAt: "2026-10-29T00:00:00.000Z",
};

describe("installServerRemovalSync(server delete synchronize)", () => {
  beforeEach(() => {
    useServersStore.setState({ servers: [SERVER_A], activeServerId: "srv_a" });
    useSessionInstancesStore.setState({ instances: [] });
    useDraftStore.setState({ drafts: {} });
  });

  it("removeServer after the server clear draft, empty", async () => {
    installServerRemovalSync();
    useSessionInstancesStore.getState().touch({ serverId: "srv_a", sessionId: "cs_1" });
    useSessionInstancesStore.getState().touch({ serverId: "srv_a", sessionId: "cs_2" });
    useDraftStore.getState().updateDraft("cs_1", { text: "a" });

    await router.navigate("/session/cs_2?server=srv_a");

    useServersStore.getState().removeServer("srv_a");

    expect(useSessionInstancesStore.getState().instances).toHaveLength(0);
    expect(useDraftStore.getState().drafts["cs_1"]).toBeUndefined();

    await router.state.navigation;
    expect(router.state.location.pathname).toBe("/");
  });

  it("delete without server", async () => {
    installServerRemovalSync();
    await router.navigate("/");
    const before = router.state.location.pathname;

    useServersStore.getState().removeServer("srv_a");

    expect(useSessionInstancesStore.getState().instances).toHaveLength(0);
    await router.state.navigation;
    expect(router.state.location.pathname).toBe(before);
  });
});
