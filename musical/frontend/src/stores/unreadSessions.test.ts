// 会话未读标记 store 测试（stores/unreadSessions.ts，2026-11-06 用户需求）：
// - 首帧基线：第一次 sync 到的快照全部视为已读，不标未读；
// - 非当前会话的 updated_at 变化 → 未读（isUnread）；
// - 当前打开的会话（openKey 命中）恒为已读，未读立即清除；
// - updated_at 没变的会话不会误标；
// - 快照里消失的会话（× 关闭 / 服务器删除）记录连带清掉；
// - 内容没变化时 sync 不触发更新（同一状态引用），调用方 effect 常跑不死循环。

import { beforeEach, describe, expect, it } from "vitest";

import { isUnread, unreadItemKey, useUnreadSessionsStore } from "./unreadSessions";
import type { UnreadSnapshotItem } from "./unreadSessions";

function snapshot(sessionId: string, updatedAt: string): UnreadSnapshotItem {
  return { sessionId, updatedAt };
}

beforeEach(() => {
  useUnreadSessionsStore.setState({ seenAt: {} });
});

describe("unreadSessions 首帧基线", () => {
  it("第一次 sync 全部视为已读（不标未读）", () => {
    useUnreadSessionsStore.getState().sync(
      { srv_a: [snapshot("cs_1", "2026-11-06T10:00:00.000Z"), snapshot("cs_2", "2026-11-06T10:01:00.000Z")] },
      null,
    );
    const seenAt = useUnreadSessionsStore.getState().seenAt;
    expect(seenAt[unreadItemKey("srv_a", "cs_1")]).toBe("2026-11-06T10:00:00.000Z");
    expect(isUnread(seenAt, unreadItemKey("srv_a", "cs_1"), "2026-11-06T10:00:00.000Z")).toBe(false);
    expect(isUnread(seenAt, unreadItemKey("srv_a", "cs_2"), "2026-11-06T10:01:00.000Z")).toBe(false);
  });
});

describe("unreadSessions 差分与已读", () => {
  /** 基线：两台服务器各一个会话，已 sync 过一次。 */
  function seedBaseline() {
    useUnreadSessionsStore.getState().sync(
      {
        srv_a: [snapshot("cs_1", "2026-11-06T10:00:00.000Z")],
        srv_b: [snapshot("cs_9", "2026-11-06T10:00:00.000Z")],
      },
      null,
    );
  }

  it("非当前会话 updated_at 变了 → 未读（后台收工场景）", () => {
    seedBaseline();
    const key = unreadItemKey("srv_a", "cs_1");
    useUnreadSessionsStore.getState().sync(
      { srv_a: [snapshot("cs_1", "2026-11-06T10:05:00.000Z")], srv_b: [snapshot("cs_9", "2026-11-06T10:00:00.000Z")] },
      null,
    );
    expect(isUnread(useUnreadSessionsStore.getState().seenAt, key, "2026-11-06T10:05:00.000Z")).toBe(true);
  });

  it("updated_at 没变的会话不误标", () => {
    seedBaseline();
    const key = unreadItemKey("srv_a", "cs_1");
    useUnreadSessionsStore.getState().sync(
      { srv_a: [snapshot("cs_1", "2026-11-06T10:00:00.000Z")], srv_b: [snapshot("cs_9", "2026-11-06T10:00:00.000Z")] },
      null,
    );
    expect(isUnread(useUnreadSessionsStore.getState().seenAt, key, "2026-11-06T10:00:00.000Z")).toBe(false);
  });

  it("当前打开的会话恒为已读：updated_at 变了但 openKey 命中也记录为最新值", () => {
    seedBaseline();
    const key = unreadItemKey("srv_a", "cs_1");
    useUnreadSessionsStore.getState().sync(
      { srv_a: [snapshot("cs_1", "2026-11-06T10:06:00.000Z")], srv_b: [snapshot("cs_9", "2026-11-06T10:00:00.000Z")] },
      key,
    );
    expect(isUnread(useUnreadSessionsStore.getState().seenAt, key, "2026-11-06T10:06:00.000Z")).toBe(false);
  });

  it("点开未读会话（openKey 切过去）即清除未读", () => {
    seedBaseline();
    const key = unreadItemKey("srv_a", "cs_1");
    // 后台收工 → 未读
    useUnreadSessionsStore.getState().sync(
      { srv_a: [snapshot("cs_1", "2026-11-06T10:05:00.000Z")], srv_b: [snapshot("cs_9", "2026-11-06T10:00:00.000Z")] },
      null,
    );
    expect(isUnread(useUnreadSessionsStore.getState().seenAt, key, "2026-11-06T10:05:00.000Z")).toBe(true);
    // 点开（路由切过去）：同一份还没刷新的快照也算已读
    useUnreadSessionsStore.getState().sync(
      { srv_a: [snapshot("cs_1", "2026-11-06T10:05:00.000Z")], srv_b: [snapshot("cs_9", "2026-11-06T10:00:00.000Z")] },
      key,
    );
    expect(isUnread(useUnreadSessionsStore.getState().seenAt, key, "2026-11-06T10:05:00.000Z")).toBe(false);
  });

  it("多服务器键互不干扰：srv_b 的更新不影响 srv_a 的判定", () => {
    seedBaseline();
    const keyA = unreadItemKey("srv_a", "cs_1");
    const keyB = unreadItemKey("srv_b", "cs_9");
    useUnreadSessionsStore.getState().sync(
      { srv_a: [snapshot("cs_1", "2026-11-06T10:00:00.000Z")], srv_b: [snapshot("cs_9", "2026-11-06T10:09:00.000Z")] },
      null,
    );
    const seenAt = useUnreadSessionsStore.getState().seenAt;
    expect(isUnread(seenAt, keyA, "2026-11-06T10:00:00.000Z")).toBe(false);
    expect(isUnread(seenAt, keyB, "2026-11-06T10:09:00.000Z")).toBe(true);
  });

  it("从没记录过的键（含同服务器新会话）视为已读", () => {
    seedBaseline();
    useUnreadSessionsStore.getState().sync(
      {
        srv_a: [snapshot("cs_1", "2026-11-06T10:00:00.000Z"), snapshot("cs_new", "2026-11-06T10:10:00.000Z")],
        srv_b: [snapshot("cs_9", "2026-11-06T10:00:00.000Z")],
      },
      null,
    );
    expect(isUnread(useUnreadSessionsStore.getState().seenAt, unreadItemKey("srv_a", "cs_new"), "2026-11-06T10:10:00.000Z")).toBe(false);
    // 从没出现过的键同理（元数据缺失等）
    expect(isUnread(useUnreadSessionsStore.getState().seenAt, unreadItemKey("srv_z", "cs_ghost"), "2026-11-06T10:10:00.000Z")).toBe(false);
  });
});

describe("unreadSessions 记录维护", () => {
  it("快照里消失的会话记录连带清掉（× 关闭 / 服务器删除不残留）", () => {
    useUnreadSessionsStore.getState().sync(
      { srv_a: [snapshot("cs_1", "2026-11-06T10:00:00.000Z"), snapshot("cs_2", "2026-11-06T10:00:00.000Z")] },
      null,
    );
    useUnreadSessionsStore.getState().sync(
      { srv_a: [snapshot("cs_1", "2026-11-06T10:00:00.000Z")] },
      null,
    );
    const seenAt = useUnreadSessionsStore.getState().seenAt;
    expect(unreadItemKey("srv_a", "cs_1") in seenAt).toBe(true);
    expect(unreadItemKey("srv_a", "cs_2") in seenAt).toBe(false);
  });

  it("会话移除后重新出现（重新打开）重新走首帧基线", () => {
    useUnreadSessionsStore.getState().sync({ srv_a: [snapshot("cs_1", "2026-11-06T10:00:00.000Z")] }, null);
    useUnreadSessionsStore.getState().sync({ srv_a: [] }, null);
    useUnreadSessionsStore.getState().sync({ srv_a: [snapshot("cs_1", "2026-11-06T10:08:00.000Z")] }, null);
    expect(isUnread(useUnreadSessionsStore.getState().seenAt, unreadItemKey("srv_a", "cs_1"), "2026-11-06T10:08:00.000Z")).toBe(false);
  });

  it("内容没变化时 sync 不触发更新（同一状态引用，防渲染循环）", () => {
    const snapshots = {
      srv_a: [snapshot("cs_1", "2026-11-06T10:00:00.000Z")],
      srv_b: [snapshot("cs_9", "2026-11-06T10:00:00.000Z")],
    };
    useUnreadSessionsStore.getState().sync(snapshots, null);
    const before = useUnreadSessionsStore.getState().seenAt;
    useUnreadSessionsStore.getState().sync(snapshots, null);
    expect(useUnreadSessionsStore.getState().seenAt).toBe(before);
  });
});
