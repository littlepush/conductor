import { describe, expect, it } from "vitest";

import type { SessionItem as SessionItemData } from "../../lib/api/types";
import { sidebarSortKey, sortByLastInputDesc, type SidebarEntryItem } from "./sidebarOrder";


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

describe("documented behavior", () => {
  it("with input session new turn when", () => {
    const item = makeItem({ sid: "a", openedAt: "2026-11-06T08:00:00.000Z", lastTurnCreatedAt: "2026-11-06T09:00:00.000Z" });
    expect(sidebarSortKey(item)).toBe("2026-11-06T09:00:00.000Z");
  });

  it("with input session (meta null / null or missing) open when", () => {
    const noMeta = makeItem({ sid: "a", openedAt: "2026-11-06T08:00:00.000Z", noMeta: true });
    expect(sidebarSortKey(noMeta)).toBe("2026-11-06T08:00:00.000Z");
    const noTurn = makeItem({ sid: "b", openedAt: "2026-11-06T08:00:00.000Z", lastTurnCreatedAt: null });
    expect(sidebarSortKey(noTurn)).toBe("2026-11-06T08:00:00.000Z");

    const oldServer = makeItem({ sid: "c", openedAt: "2026-11-06T08:00:00.000Z" });
    delete (oldServer.meta as Partial<SessionItemData>).last_turn_created_at;
    expect(sidebarSortKey(oldServer)).toBe("2026-11-06T08:00:00.000Z");
  });
});

describe("documented behavior", () => {
  it("follow last input when input", () => {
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

  it("turn position: input when (terminal state only new updated_at, and sort)", () => {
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

    items[0].meta = { ...items[0].meta!, updated_at: "2026-11-06T10:00:00.000Z" };
    expect(sortByLastInputDesc(items).map((item) => item.entry.sid)).toEqual([
      "input-later",
      "input-earlier",
    ]);
  });

  it("with input session follow open when with input after; open of (open when new) before", () => {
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

  it("server (missing) open when", () => {
    const items = [
      makeItem({ sid: "a", openedAt: "2026-11-06T08:00:00.000Z" }),
      makeItem({ sid: "b", openedAt: "2026-11-06T09:00:00.000Z" }),
    ];
    for (const item of items) {
      delete (item.meta as Partial<SessionItemData>).last_turn_created_at;
    }
    expect(sortByLastInputDesc(items).map((item) => item.entry.sid)).toEqual(["b", "a"]);
  });

  it("key same keep order ()", () => {
    const items = [
      makeItem({ sid: "a", openedAt: "2026-11-06T08:00:00.000Z", lastTurnCreatedAt: "2026-11-06T09:00:00.000Z" }),
      makeItem({ sid: "b", openedAt: "2026-11-06T07:00:00.000Z", lastTurnCreatedAt: "2026-11-06T09:00:00.000Z" }),
    ];
    const snapshot = [...items];
    expect(sortByLastInputDesc(items).map((item) => item.entry.sid)).toEqual(["a", "b"]);
    expect(items).toEqual(snapshot);
  });
});
