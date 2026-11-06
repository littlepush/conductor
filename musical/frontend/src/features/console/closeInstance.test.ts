// 统一关闭动作（features/console/closeInstance.ts）：× 关闭与服务器删除的
// 关闭动作层断言——草稿清除、抽屉归属清理、下一激活目标与导航（D1）。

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

describe("closeInstance（× 关闭页签）", () => {
  beforeEach(() => {
    useServersStore.setState({ servers: [SERVER_A], activeServerId: "srv_a" });
    useSessionInstancesStore.setState({ instances: [] });
    useDraftStore.setState({ drafts: {} });
    useFileViewerStore.setState({ target: null });
  });

  it("关闭当前实例：清草稿 + 卸载，导航到最近使用的剩余实例（D1，非空白页）", () => {
    const { touch } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "cs_1" });
    touch({ serverId: "srv_a", sessionId: "cs_2" });
    touch({ serverId: "srv_a", sessionId: "cs_3" });
    useDraftStore.getState().updateDraft("cs_3", { text: "草稿" });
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

  it("全部关完：导航回空白草稿页（#/）", () => {
    useSessionInstancesStore.getState().touch({ serverId: "srv_a", sessionId: "cs_1" });
    const navigate = fakeNavigate();

    closeInstance({ serverId: "srv_a", sessionId: "cs_1" }, { serverId: "srv_a", sessionId: "cs_1" }, navigate);

    expect(navigate).toHaveBeenCalledWith("/");
  });

  it("关闭非当前实例：清草稿 + 卸载，路由不动（不导航）", () => {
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

  it("抽屉归属于被关实例时关闭抽屉；属于其他实例时不动", () => {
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
    // 关的是 cs_2，抽屉属于 cs_1 → 不动
    expect(useFileViewerStore.getState().target?.sessionId).toBe("cs_1");

    closeInstance({ serverId: "srv_a", sessionId: "cs_1" }, { serverId: "srv_a", sessionId: "cs_1" }, fakeNavigate());
    // 现在关 cs_1，抽屉归属它 → 关闭
    expect(useFileViewerStore.getState().target).toBeNull();
  });
});

describe("closeServerInstances（服务器删除联动）", () => {
  beforeEach(() => {
    useServersStore.setState({ servers: [SERVER_A], activeServerId: "srv_a" });
    useSessionInstancesStore.setState({ instances: [] });
    useDraftStore.setState({ drafts: {} });
    useFileViewerStore.setState({ target: null });
    useTerminalSessionsStore.setState({ open: false, sessions: [], activeId: null, counters: {} });
  });

  it("删除服务器：该服务器的终端从保活表挂断，其他服务器的终端保留", () => {
    const store = useTerminalSessionsStore.getState();
    store.ensure("srv_a");
    store.ensure("srv_b");
    store.ensure("srv_c");

    closeServerInstances("srv_a", null, fakeNavigate());

    expect(useTerminalSessionsStore.getState().sessions.map((item) => item.serverId)).toEqual(["srv_b", "srv_c"]);
  });

  it("删除服务器：该服务器全部实例出表、草稿清除", () => {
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
    // 其他服务器的草稿不动
    expect(useDraftStore.getState().drafts["cs_9"]).toBeDefined();
    expect(navigate).not.toHaveBeenCalled();
  });

  it("激活实例在被删服务器中：导航到剩余最近使用实例", () => {
    const { touch } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "cs_1" });
    touch({ serverId: "srv_b", sessionId: "cs_8" });
    touch({ serverId: "srv_a", sessionId: "cs_2" });
    const navigate = fakeNavigate();

    closeServerInstances("srv_a", { serverId: "srv_a", sessionId: "cs_2" }, navigate);

    // cs_1 / cs_2 全部出表，剩余最末位是 srv_b/cs_8
    expect(navigate).toHaveBeenCalledWith(
      "/session/cs_8?server=srv_b",
    );
  });

  it("激活实例在被删服务器中且再无剩余实例：回空白草稿页", () => {
    useSessionInstancesStore.getState().touch({ serverId: "srv_a", sessionId: "cs_1" });
    const navigate = fakeNavigate();

    closeServerInstances("srv_a", { serverId: "srv_a", sessionId: "cs_1" }, navigate);

    expect(navigate).toHaveBeenCalledWith("/");
  });

  it("当前路由指向被删服务器但实例未挂载（离线直达）：仍导航离开该路由", () => {
    const navigate = fakeNavigate();

    closeServerInstances("srv_a", { serverId: "srv_a", sessionId: "cs_x" }, navigate);

    expect(navigate).toHaveBeenCalledWith("/");
  });
});

describe("currentInstanceFromLocation", () => {
  beforeEach(() => {
    useServersStore.setState({ servers: [SERVER_A], activeServerId: "srv_a" });
  });

  it("会话路由解析出实例；缺省 server 回退当前服务器", () => {
    expect(currentInstanceFromLocation({ pathname: "/session/cs_1", search: "" })).toEqual({
      serverId: "srv_a",
      sessionId: "cs_1",
    });
    expect(
      currentInstanceFromLocation({ pathname: "/session/cs_1", search: "?server=srv_b" }),
    ).toEqual({ serverId: "srv_b", sessionId: "cs_1" });
  });

  it("空白草稿页返回 null", () => {
    expect(currentInstanceFromLocation({ pathname: "/", search: "" })).toBeNull();
  });
});
