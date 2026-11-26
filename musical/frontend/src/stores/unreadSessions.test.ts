







import { beforeEach, describe, expect, it } from "vitest";

import { isUnread, unreadItemKey, useUnreadSessionsStore } from "./unreadSessions";
import type { UnreadSnapshotItem } from "./unreadSessions";

function snapshot(sessionId: string, updatedAt: string): UnreadSnapshotItem {
  return { sessionId, updatedAt };
}

beforeEach(() => {
  useUnreadSessionsStore.setState({ seenAt: {} });
});

describe("unread session initial snapshot", () => {
  it("first time sync ()", () => {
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

describe("unreadSessions and", () => {

  function seedBaseline() {
    useUnreadSessionsStore.getState().sync(
      {
        srv_a: [snapshot("cs_1", "2026-11-06T10:00:00.000Z")],
        srv_b: [snapshot("cs_9", "2026-11-06T10:00:00.000Z")],
      },
      null,
    );
  }

  it("non- current session updated_at → unread (after)", () => {
    seedBaseline();
    const key = unreadItemKey("srv_a", "cs_1");
    useUnreadSessionsStore.getState().sync(
      { srv_a: [snapshot("cs_1", "2026-11-06T10:05:00.000Z")], srv_b: [snapshot("cs_9", "2026-11-06T10:00:00.000Z")] },
      null,
    );
    expect(isUnread(useUnreadSessionsStore.getState().seenAt, key, "2026-11-06T10:05:00.000Z")).toBe(true);
  });

  it("updated_at session", () => {
    seedBaseline();
    const key = unreadItemKey("srv_a", "cs_1");
    useUnreadSessionsStore.getState().sync(
      { srv_a: [snapshot("cs_1", "2026-11-06T10:00:00.000Z")], srv_b: [snapshot("cs_9", "2026-11-06T10:00:00.000Z")] },
      null,
    );
    expect(isUnread(useUnreadSessionsStore.getState().seenAt, key, "2026-11-06T10:00:00.000Z")).toBe(false);
  });

  it("keeps the currently open session read while recording its latest update", () => {
    seedBaseline();
    const key = unreadItemKey("srv_a", "cs_1");
    useUnreadSessionsStore.getState().sync(
      { srv_a: [snapshot("cs_1", "2026-11-06T10:06:00.000Z")], srv_b: [snapshot("cs_9", "2026-11-06T10:00:00.000Z")] },
      key,
    );
    expect(isUnread(useUnreadSessionsStore.getState().seenAt, key, "2026-11-06T10:06:00.000Z")).toBe(false);
  });

  it("session (openKey)", () => {
    seedBaseline();
    const key = unreadItemKey("srv_a", "cs_1");

    useUnreadSessionsStore.getState().sync(
      { srv_a: [snapshot("cs_1", "2026-11-06T10:05:00.000Z")], srv_b: [snapshot("cs_9", "2026-11-06T10:00:00.000Z")] },
      null,
    );
    expect(isUnread(useUnreadSessionsStore.getState().seenAt, key, "2026-11-06T10:05:00.000Z")).toBe(true);

    useUnreadSessionsStore.getState().sync(
      { srv_a: [snapshot("cs_1", "2026-11-06T10:05:00.000Z")], srv_b: [snapshot("cs_9", "2026-11-06T10:00:00.000Z")] },
      key,
    );
    expect(isUnread(useUnreadSessionsStore.getState().seenAt, key, "2026-11-06T10:05:00.000Z")).toBe(false);
  });

  it("tracks updates independently across servers", () => {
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

  it("(server new session)", () => {
    seedBaseline();
    useUnreadSessionsStore.getState().sync(
      {
        srv_a: [snapshot("cs_1", "2026-11-06T10:00:00.000Z"), snapshot("cs_new", "2026-11-06T10:10:00.000Z")],
        srv_b: [snapshot("cs_9", "2026-11-06T10:00:00.000Z")],
      },
      null,
    );
    expect(isUnread(useUnreadSessionsStore.getState().seenAt, unreadItemKey("srv_a", "cs_new"), "2026-11-06T10:10:00.000Z")).toBe(false);

    expect(isUnread(useUnreadSessionsStore.getState().seenAt, unreadItemKey("srv_z", "cs_ghost"), "2026-11-06T10:10:00.000Z")).toBe(false);
  });
});

describe("unread session record maintenance", () => {
  it("session (× close / server delete)", () => {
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

  it("session remove after again appear (again open) again", () => {
    useUnreadSessionsStore.getState().sync({ srv_a: [snapshot("cs_1", "2026-11-06T10:00:00.000Z")] }, null);
    useUnreadSessionsStore.getState().sync({ srv_a: [] }, null);
    useUnreadSessionsStore.getState().sync({ srv_a: [snapshot("cs_1", "2026-11-06T10:08:00.000Z")] }, null);
    expect(isUnread(useUnreadSessionsStore.getState().seenAt, unreadItemKey("srv_a", "cs_1"), "2026-11-06T10:08:00.000Z")).toBe(false);
  });

  it("content change when sync do not trigger update (same state reference,)", () => {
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
