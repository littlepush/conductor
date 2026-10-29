// 服务器删除联动（app/serverRemovalSync.ts）：清单里消失的服务器 →
// 其全部实例关闭 + 草稿清除 + 导航离开该服务器路由。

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

describe("installServerRemovalSync（服务器删除联动）", () => {
  beforeEach(() => {
    useServersStore.setState({ servers: [SERVER_A], activeServerId: "srv_a" });
    useSessionInstancesStore.setState({ instances: [] });
    useDraftStore.setState({ drafts: {} });
  });

  it("removeServer 后该服务器的实例全部出表、草稿清除，导航回空白页", async () => {
    installServerRemovalSync();
    useSessionInstancesStore.getState().touch({ serverId: "srv_a", sessionId: "cs_1" });
    useSessionInstancesStore.getState().touch({ serverId: "srv_a", sessionId: "cs_2" });
    useDraftStore.getState().updateDraft("cs_1", { text: "a" });
    // 当前路由指向被删服务器的会话
    await router.navigate("/session/cs_2?server=srv_a");

    useServersStore.getState().removeServer("srv_a");

    expect(useSessionInstancesStore.getState().instances).toHaveLength(0);
    expect(useDraftStore.getState().drafts["cs_1"]).toBeUndefined();
    // 导航是异步的：等路由状态落定后应离开被删服务器的会话路由
    await router.state.navigation;
    expect(router.state.location.pathname).toBe("/");
  });

  it("删除无实例的服务器：实例表不动、不导航", async () => {
    installServerRemovalSync();
    await router.navigate("/");
    const before = router.state.location.pathname;

    useServersStore.getState().removeServer("srv_a");

    expect(useSessionInstancesStore.getState().instances).toHaveLength(0);
    await router.state.navigation;
    expect(router.state.location.pathname).toBe(before);
  });
});
