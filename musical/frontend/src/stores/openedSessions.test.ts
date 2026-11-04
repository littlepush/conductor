// 已打开会话清单的顺序语义测试（2026-11-04 用户反馈改版：按打开时间倒排）：
// - 首次登记插到表头（最新打开在最上，最老在最下）；
// - 点击切换已登记的会话（路由同步再次 register）保持原位与原时间，
//   不改变列表顺序（2026-11-03 用户反馈保留：切换不应引起整个列表重排）；
// - × 移除后重新打开 = 重新登记，插到表头（最上）；
// - 旧版本存量的「早打开在上」顺序，读入时归一为倒序（升级后列表立即正确）；
// - 登记与移除都持久化到 localStorage（刷新不丢）。

import { beforeEach, describe, expect, it } from "vitest";

import { OPENED_SESSIONS_KEY } from "../lib/storage/keys";
import { loadOpenedSessions, saveOpenedSessions } from "../lib/storage/openedSessions";
import { useOpenedSessionsStore } from "./openedSessions";

function items() {
  return useOpenedSessionsStore.getState().items;
}

beforeEach(() => {
  localStorage.clear();
  useOpenedSessionsStore.setState({ items: [] });
});

describe("openedSessions 清单顺序（打开时间倒序）", () => {
  it("首次登记插到表头，最新打开在最上", () => {
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    useOpenedSessionsStore.getState().register("srv_a", "cs_2");
    useOpenedSessionsStore.getState().register("srv_b", "cs_3");
    expect(items().map((item) => `${item.serverId}/${item.sid}`)).toEqual([
      "srv_b/cs_3",
      "srv_a/cs_2",
      "srv_a/cs_1",
    ]);
  });

  it("切换已登记的会话（重复 register）保持原位与原时间，不重排列表", () => {
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    useOpenedSessionsStore.getState().register("srv_a", "cs_2");
    useOpenedSessionsStore.getState().register("srv_a", "cs_3");
    const before = items();
    // 用户点侧栏中间一条：路由同步再次登记 cs_2
    useOpenedSessionsStore.getState().register("srv_a", "cs_2");
    expect(items()).toEqual(before);
    expect(items().length).toBe(3);
    // 时间不刷新（倒序依据不被扰动）
    expect(items()[1].sid).toBe("cs_2");
    expect(items()[1].openedAt).toBe(before[1].openedAt);
  });

  it("× 移除后重新打开 = 重新登记，插到表头（最上）", () => {
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    useOpenedSessionsStore.getState().register("srv_a", "cs_2");
    useOpenedSessionsStore.getState().remove("srv_a", "cs_1");
    expect(items().map((item) => item.sid)).toEqual(["cs_2"]);
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    expect(items().map((item) => item.sid)).toEqual(["cs_1", "cs_2"]);
  });

  it("读入归一：旧版本存量的早打开在上顺序，loadOpenedSessions 读出即倒序", () => {
    // 旧版本登记顺序 = 早打开在上（cs_old1 最先打开，却存成了第一条）
    saveOpenedSessions([
      { serverId: "srv_a", sid: "cs_old1", openedAt: "2026-11-01T09:00:00.000Z" },
      { serverId: "srv_a", sid: "cs_old2", openedAt: "2026-11-02T09:00:00.000Z" },
      { serverId: "srv_b", sid: "cs_old3", openedAt: "2026-11-03T09:00:00.000Z" },
    ]);
    expect(loadOpenedSessions().map((item) => item.sid)).toEqual(["cs_old3", "cs_old2", "cs_old1"]);
    // store 初始化走同一读入口：升级后第一屏列表即为倒序
    useOpenedSessionsStore.setState({ items: loadOpenedSessions() });
    expect(items().map((item) => item.sid)).toEqual(["cs_old3", "cs_old2", "cs_old1"]);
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
