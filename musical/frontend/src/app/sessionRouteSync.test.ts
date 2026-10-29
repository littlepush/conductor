// 路由订阅同步激活（app/sessionRouteSync.ts）：/session/:sid 命中注册表
// touch + 当前服务器跟随；空白页与其余路径不动；无效服务器参数不进注册表。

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

describe("syncSessionRoute（路由订阅同步激活）", () => {
  beforeEach(() => {
    useServersStore.setState({ servers: [SERVER_A, SERVER_B], activeServerId: "srv_a" });
    useSessionInstancesStore.setState({ instances: [] });
    useFileViewerStore.setState({ target: null });
  });

  it("/session/:sid?server= 触发 touch + 当前服务器跟随（D2）", () => {
    const hit = syncSessionRoute({ pathname: "/session/cs_1", search: "?server=srv_b" });
    expect(hit).toBe(true);
    expect(useSessionInstancesStore.getState().instances).toEqual([
      { serverId: "srv_b", sessionId: "cs_1" },
    ]);
    expect(useServersStore.getState().activeServerId).toBe("srv_b");
  });

  it("缺省 server 参数回退当前服务器，activeServer 不变（not-found 行为锁定防误伤）", () => {
    const hit = syncSessionRoute({ pathname: "/session/cs_unknown", search: "" });
    expect(hit).toBe(true);
    // 会话不属于当前服务器时按既有 not-found 呈现，activeServer 留在当前服务器
    expect(useSessionInstancesStore.getState().instances).toEqual([
      { serverId: "srv_a", sessionId: "cs_unknown" },
    ]);
    expect(useServersStore.getState().activeServerId).toBe("srv_a");
  });

  it("空白草稿页（/）不 touch、不切服务器", () => {
    useSessionInstancesStore.getState().touch({ serverId: "srv_a", sessionId: "cs_1" });
    const hit = syncSessionRoute({ pathname: "/", search: "" });
    expect(hit).toBe(false);
    expect(useSessionInstancesStore.getState().instances).toHaveLength(1);
    expect(useServersStore.getState().activeServerId).toBe("srv_a");
  });

  it("设置中心等其余路径不 touch", () => {
    const hit = syncSessionRoute({ pathname: "/settings/servers", search: "" });
    expect(hit).toBe(false);
    expect(useSessionInstancesStore.getState().instances).toHaveLength(0);
  });

  it("服务器不在清单内（伪造参数）不进注册表、不切服务器", () => {
    const hit = syncSessionRoute({ pathname: "/session/cs_1", search: "?server=srv_fake" });
    expect(hit).toBe(false);
    expect(useSessionInstancesStore.getState().instances).toHaveLength(0);
    expect(useServersStore.getState().activeServerId).toBe("srv_a");
  });

  it("重复命中同一会话：touch 幂等移位不重复", () => {
    syncSessionRoute({ pathname: "/session/cs_1", search: "?server=srv_a" });
    syncSessionRoute({ pathname: "/session/cs_2", search: "?server=srv_a" });
    syncSessionRoute({ pathname: "/session/cs_1", search: "?server=srv_a" });
    expect(useSessionInstancesStore.getState().instances.map((i) => i.sessionId)).toEqual([
      "cs_2",
      "cs_1",
    ]);
  });

  it("LRU 淘汰：超出上限时返回淘汰项并做抽屉归属清理（草稿保留）", () => {
    // 抽屉打开着 A 会话的文件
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
    // 第 9 个打开：最久未看的 cs_0 被淘汰，抽屉归属它 → 关闭
    syncSessionRoute({ pathname: "/session/cs_new", search: "?server=srv_a" });
    expect(useSessionInstancesStore.getState().instances.map((i) => i.sessionId)[0]).toBe("cs_1");
    expect(useFileViewerStore.getState().target).toBeNull();
  });

  it("LRU 淘汰：抽屉属于其他实例时不关", () => {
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
    // 被淘汰的是 cs_0，抽屉属于 cs_kept → 不动
    expect(useFileViewerStore.getState().target?.sessionId).toBe("cs_kept");
  });
});

describe("sessionRouteWithServerParam（无参 URL 规范化，阶段 2 审阅 P2 修复）", () => {
  beforeEach(() => {
    useServersStore.setState({ servers: [SERVER_A, SERVER_B], activeServerId: "srv_a" });
    useSessionInstancesStore.setState({ instances: [] });
  });

  it("无 server 参数的会话路由：补写当前服务器返回替换路径", () => {
    expect(sessionRouteWithServerParam({ pathname: "/session/cs_1", search: "" })).toBe(
      "/session/cs_1?server=srv_a",
    );
  });

  it("已有 server 参数：不动（null）", () => {
    expect(sessionRouteWithServerParam({ pathname: "/session/cs_1", search: "?server=srv_b" })).toBeNull();
  });

  it("非会话路由 / 空白页：不动（null）", () => {
    expect(sessionRouteWithServerParam({ pathname: "/", search: "" })).toBeNull();
    expect(sessionRouteWithServerParam({ pathname: "/settings/servers", search: "" })).toBeNull();
  });

  it("当前服务器不在清单内：不补参（not-found 口径，路由级提示由页面渲染）", () => {
    useServersStore.setState({ activeServerId: "srv_fake" });
    expect(sessionRouteWithServerParam({ pathname: "/session/cs_1", search: "" })).toBeNull();
    useServersStore.setState({ activeServerId: null });
    expect(sessionRouteWithServerParam({ pathname: "/session/cs_1", search: "" })).toBeNull();
  });

  it("补参不改变行为：补写的服务器与 syncSessionRoute 缺省回退的解析一致", () => {
    const target = sessionRouteWithServerParam({ pathname: "/session/cs_1", search: "" });
    expect(target).toBe("/session/cs_1?server=srv_a");
    // 用规范化后的 URL 再走一次同步，touch 的服务器与无参直达相同
    syncSessionRoute({ pathname: "/session/cs_1", search: "?server=srv_a" });
    expect(useSessionInstancesStore.getState().instances).toEqual([
      { serverId: "srv_a", sessionId: "cs_1" },
    ]);
  });
});
