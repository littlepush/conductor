// 会话页实例表（stores/sessionInstances.ts）：挂载 / 卸载 / 最近使用上限。

import { beforeEach, describe, expect, it } from "vitest";

import { MAX_SESSION_INSTANCES, useSessionInstancesStore } from "./sessionInstances";

describe("sessionInstances store", () => {
  beforeEach(() => {
    useSessionInstancesStore.setState({ instances: [] });
  });

  it("touch 挂载新实例到表尾", () => {
    useSessionInstancesStore.getState().touch({ serverId: "srv_a", sessionId: "s1" });
    expect(useSessionInstancesStore.getState().instances).toEqual([{ serverId: "srv_a", sessionId: "s1" }]);
  });

  it("touch 已挂载的实例移到表尾（同键不重复）", () => {
    const { touch } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "s1" });
    touch({ serverId: "srv_a", sessionId: "s2" });
    touch({ serverId: "srv_a", sessionId: "s1" });
    expect(useSessionInstancesStore.getState().instances.map((i) => i.sessionId)).toEqual(["s2", "s1"]);
  });

  it("同一会话不同服务器是两个实例", () => {
    const { touch } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "s1" });
    touch({ serverId: "srv_b", sessionId: "s1" });
    expect(useSessionInstancesStore.getState().instances).toHaveLength(2);
  });

  it("超出上限卸载最久没看的实例（表首），刚 touch 的不会被卸", () => {
    const { touch } = useSessionInstancesStore.getState();
    for (let i = 0; i < MAX_SESSION_INSTANCES; i += 1) {
      touch({ serverId: "srv_a", sessionId: `s${i}` });
    }
    touch({ serverId: "srv_a", sessionId: "s_new" });
    const ids = useSessionInstancesStore.getState().instances.map((i) => i.sessionId);
    expect(ids).toHaveLength(MAX_SESSION_INSTANCES);
    expect(ids[0]).toBe("s1");
    expect(ids).not.toContain("s0");
    expect(ids[ids.length - 1]).toBe("s_new");
  });

  it("evict 立即卸载指定实例", () => {
    const { touch, evict } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "s1" });
    touch({ serverId: "srv_a", sessionId: "s2" });
    evict({ serverId: "srv_a", sessionId: "s1" });
    expect(useSessionInstancesStore.getState().instances.map((i) => i.sessionId)).toEqual(["s2"]);
  });
});
