

import { beforeEach, describe, expect, it } from "vitest";

import { MAX_SESSION_INSTANCES, useSessionInstancesStore } from "./sessionInstances";

describe("sessionInstances store", () => {
  beforeEach(() => {
    useSessionInstancesStore.setState({ instances: [] });
  });

  it("touch mount new", () => {
    useSessionInstancesStore.getState().touch({ serverId: "srv_a", sessionId: "s1" });
    expect(useSessionInstancesStore.getState().instances).toEqual([{ serverId: "srv_a", sessionId: "s1" }]);
  });

  it("moves a touched instance to the end without duplicating it", () => {
    const { touch } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "s1" });
    touch({ serverId: "srv_a", sessionId: "s2" });
    touch({ serverId: "srv_a", sessionId: "s1" });
    expect(useSessionInstancesStore.getState().instances.map((i) => i.sessionId)).toEqual(["s2", "s1"]);
  });

  it("same session different server", () => {
    const { touch } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "s1" });
    touch({ serverId: "srv_b", sessionId: "s1" });
    expect(useSessionInstancesStore.getState().instances).toHaveLength(2);
  });

  it("(), touch of does not", () => {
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

  it("evicts the requested instance immediately", () => {
    const { touch, evict } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "s1" });
    touch({ serverId: "srv_a", sessionId: "s2" });
    evict({ serverId: "srv_a", sessionId: "s1" });
    expect(useSessionInstancesStore.getState().instances.map((i) => i.sessionId)).toEqual(["s2"]);
  });

  it("touch return LRU (without evict return null)", () => {
    const { touch } = useSessionInstancesStore.getState();
    expect(touch({ serverId: "srv_a", sessionId: "s0" })).toBeNull();
    for (let i = 1; i < MAX_SESSION_INSTANCES; i += 1) {
      expect(touch({ serverId: "srv_a", sessionId: `s${i}` })).toBeNull();
    }
    const evicted = touch({ serverId: "srv_a", sessionId: "s_new" });
    expect(evicted).toEqual({ serverId: "srv_a", sessionId: "s0" });
  });

  it("nextActivate: close (current) after return new ()", () => {
    const { touch, nextActivate } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "s1" });
    touch({ serverId: "srv_a", sessionId: "s2" });
    touch({ serverId: "srv_a", sessionId: "s3" });

    expect(nextActivate({ serverId: "srv_a", sessionId: "s3" })).toEqual({
      serverId: "srv_a",
      sessionId: "s2",
    });
  });

  it("nextActivate: table empty (only) return null(return empty)", () => {
    const { touch, nextActivate } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "s1" });
    expect(nextActivate({ serverId: "srv_a", sessionId: "s1" })).toBeNull();
  });

  it("chooses the next instance while excluding the closing instance", () => {
    const { touch, nextActivate } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "s1" });
    touch({ serverId: "srv_b", sessionId: "s1" });
    touch({ serverId: "srv_a", sessionId: "s2" });

    expect(nextActivate({ serverId: "srv_a", sessionId: "s1" })).toEqual({
      serverId: "srv_a",
      sessionId: "s2",
    });
  });

  it("does not mutate the instance list while choosing the next instance", () => {
    const { touch, nextActivate } = useSessionInstancesStore.getState();
    touch({ serverId: "srv_a", sessionId: "s1" });
    touch({ serverId: "srv_a", sessionId: "s2" });
    nextActivate({ serverId: "srv_a", sessionId: "s2" });
    expect(useSessionInstancesStore.getState().instances.map((i) => i.sessionId)).toEqual([
      "s1",
      "s2",
    ]);
  });
});
