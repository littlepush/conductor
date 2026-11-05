import { describe, expect, it } from "vitest";

import type { SessionItem as SessionItemData } from "../../lib/api/types";
import { sidebarSortKey, sortByLastInputDesc, type SidebarEntryItem } from "./sidebarOrder";

// 造条目的小工具：meta 只给排序用得到的字段，其余给类型要求的占位值
function makeItem(opts: {
  sid: string;
  openedAt: string;
  lastTurnCreatedAt?: string | null;
  noMeta?: boolean;
}): SidebarEntryItem {
  const meta: SessionItemData | null = opts.noMeta
    ? null
    : {
        session_id: opts.sid,
        title: opts.sid,
        default_provider: null,
        default_workdir: null,
        default_model: null,
        created_at: opts.openedAt,
        updated_at: opts.openedAt,
        active_turn: null,
        last_turn_created_at: opts.lastTurnCreatedAt ?? null,
      };
  return { entry: { serverId: "srv", sid: opts.sid, openedAt: opts.openedAt }, meta };
}

describe("sidebarSortKey", () => {
  it("有输入历史的会话取最新 turn 发布时刻", () => {
    const item = makeItem({ sid: "a", openedAt: "2026-11-06T08:00:00.000Z", lastTurnCreatedAt: "2026-11-06T09:00:00.000Z" });
    expect(sidebarSortKey(item)).toBe("2026-11-06T09:00:00.000Z");
  });

  it("没有输入过的会话（meta 为 null / 字段为 null 或缺失）退回打开时间", () => {
    const noMeta = makeItem({ sid: "a", openedAt: "2026-11-06T08:00:00.000Z", noMeta: true });
    expect(sidebarSortKey(noMeta)).toBe("2026-11-06T08:00:00.000Z");
    const noTurn = makeItem({ sid: "b", openedAt: "2026-11-06T08:00:00.000Z", lastTurnCreatedAt: null });
    expect(sidebarSortKey(noTurn)).toBe("2026-11-06T08:00:00.000Z");
    // 老版本服务端不返回该字段（undefined），同样退回打开时间
    const oldServer = makeItem({ sid: "c", openedAt: "2026-11-06T08:00:00.000Z" });
    delete (oldServer.meta as Partial<SessionItemData>).last_turn_created_at;
    expect(sidebarSortKey(oldServer)).toBe("2026-11-06T08:00:00.000Z");
  });
});

describe("sortByLastInputDesc", () => {
  it("按最后输入时间倒排：刚输入的在最上", () => {
    const items = [
      makeItem({ sid: "old-input", openedAt: "2026-11-05T08:00:00.000Z", lastTurnCreatedAt: "2026-11-05T09:00:00.000Z" }),
      makeItem({ sid: "fresh-input", openedAt: "2026-11-05T07:00:00.000Z", lastTurnCreatedAt: "2026-11-06T10:00:00.000Z" }),
      makeItem({ sid: "mid-input", openedAt: "2026-11-05T09:00:00.000Z", lastTurnCreatedAt: "2026-11-06T08:00:00.000Z" }),
    ];
    expect(sortByLastInputDesc(items).map((item) => item.entry.sid)).toEqual([
      "fresh-input",
      "mid-input",
      "old-input",
    ]);
  });

  it("turn 结束不改变位置：输入时间晚的仍在上面（终态只刷新 updated_at，不参与排序）", () => {
    const items = [
      makeItem({
        sid: "input-earlier",
        openedAt: "2026-11-06T07:00:00.000Z",
        lastTurnCreatedAt: "2026-11-06T08:00:00.000Z",
      }),
      makeItem({
        sid: "input-later",
        openedAt: "2026-11-06T06:00:00.000Z",
        lastTurnCreatedAt: "2026-11-06T09:00:00.000Z",
      }),
    ];
    // input-earlier 的 updated_at 假设已被终态刷到 10:00，但排序键仍是 08:00 的输入时刻
    items[0].meta = { ...items[0].meta!, updated_at: "2026-11-06T10:00:00.000Z" };
    expect(sortByLastInputDesc(items).map((item) => item.entry.sid)).toEqual([
      "input-later",
      "input-earlier",
    ]);
  });

  it("没有输入过的会话按打开时间排在有输入条目之后；刚打开的（打开时间最新）排最前", () => {
    const items = [
      makeItem({ sid: "no-turn-old", openedAt: "2026-11-04T08:00:00.000Z", lastTurnCreatedAt: null }),
      makeItem({ sid: "input", openedAt: "2026-11-05T08:00:00.000Z", lastTurnCreatedAt: "2026-11-05T09:00:00.000Z" }),
      makeItem({ sid: "just-opened", openedAt: "2026-11-06T12:00:00.000Z", lastTurnCreatedAt: null }),
    ];
    expect(sortByLastInputDesc(items).map((item) => item.entry.sid)).toEqual([
      "just-opened",
      "input",
      "no-turn-old",
    ]);
  });

  it("老版本服务端（字段缺失）整列退回打开时间倒排", () => {
    const items = [
      makeItem({ sid: "a", openedAt: "2026-11-06T08:00:00.000Z" }),
      makeItem({ sid: "b", openedAt: "2026-11-06T09:00:00.000Z" }),
    ];
    for (const item of items) {
      delete (item.meta as Partial<SessionItemData>).last_turn_created_at;
    }
    expect(sortByLastInputDesc(items).map((item) => item.entry.sid)).toEqual(["b", "a"]);
  });

  it("键相同保持原相对顺序（排序稳定），且不改入参数组", () => {
    const items = [
      makeItem({ sid: "a", openedAt: "2026-11-06T08:00:00.000Z", lastTurnCreatedAt: "2026-11-06T09:00:00.000Z" }),
      makeItem({ sid: "b", openedAt: "2026-11-06T07:00:00.000Z", lastTurnCreatedAt: "2026-11-06T09:00:00.000Z" }),
    ];
    const snapshot = [...items];
    expect(sortByLastInputDesc(items).map((item) => item.entry.sid)).toEqual(["a", "b"]);
    expect(items).toEqual(snapshot);
  });
});
