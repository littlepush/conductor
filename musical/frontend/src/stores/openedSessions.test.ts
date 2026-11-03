// 已打开会话清单的顺序语义测试（2026-11-03 用户反馈）：
// - 首次登记追加到表尾（列表顺序 = 登记顺序，早打开在上）；
// - 点击切换已登记的会话（路由同步再次 register）保持原位与原时间，
//   不改变列表顺序——此前的实现会把条目移到表尾，导致整个列表重排；
// - × 移除后重新打开 = 重新登记，追加到表尾；
// - 登记与移除都持久化到 localStorage（刷新不丢）。

import { beforeEach, describe, expect, it } from "vitest";

import { OPENED_SESSIONS_KEY } from "../lib/storage/keys";
import { useOpenedSessionsStore } from "./openedSessions";

function items() {
  return useOpenedSessionsStore.getState().items;
}

beforeEach(() => {
  localStorage.clear();
  useOpenedSessionsStore.setState({ items: [] });
});

describe("openedSessions 清单顺序", () => {
  it("首次登记追加到表尾，登记顺序即列表顺序", () => {
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    useOpenedSessionsStore.getState().register("srv_a", "cs_2");
    useOpenedSessionsStore.getState().register("srv_b", "cs_3");
    expect(items().map((item) => `${item.serverId}/${item.sid}`)).toEqual([
      "srv_a/cs_1",
      "srv_a/cs_2",
      "srv_b/cs_3",
    ]);
  });

  it("切换已登记的会话（重复 register）保持原位与原时间，不重排列表", () => {
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    useOpenedSessionsStore.getState().register("srv_a", "cs_2");
    useOpenedSessionsStore.getState().register("srv_a", "cs_3");
    const before = items();
    // 用户点侧栏第一条：路由同步再次登记 cs_1
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    expect(items()).toEqual(before);
    expect(items()[0].sid).toBe("cs_1");
    expect(items()[0].openedAt).toBe(before[0].openedAt);
    // 不产生重复条目
    expect(items().length).toBe(3);
  });

  it("× 移除后重新打开 = 重新登记，追加到表尾", () => {
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    useOpenedSessionsStore.getState().register("srv_a", "cs_2");
    useOpenedSessionsStore.getState().remove("srv_a", "cs_1");
    expect(items().map((item) => item.sid)).toEqual(["cs_2"]);
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    expect(items().map((item) => item.sid)).toEqual(["cs_2", "cs_1"]);
  });

  it("登记与移除都持久化到 localStorage（刷新不丢）", () => {
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    const saved = JSON.parse(localStorage.getItem(OPENED_SESSIONS_KEY) ?? "null");
    expect(saved).toEqual({
      version: 1,
      items: [{ serverId: "srv_a", sid: "cs_1", openedAt: saved?.items?.[0]?.openedAt }],
    });
    useOpenedSessionsStore.getState().remove("srv_a", "cs_1");
    const afterRemove = JSON.parse(localStorage.getItem(OPENED_SESSIONS_KEY) ?? "null");
    expect(afterRemove.items).toEqual([]);
  });
});
