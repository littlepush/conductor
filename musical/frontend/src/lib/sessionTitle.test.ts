import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import type { Paged, SessionItem } from "./api/types";
import { patchSessionTitle } from "./sessionTitle";

function item(sessionId: string, title: string): SessionItem {
  return {
    session_id: sessionId,
    title,
    default_provider: null,
    default_workdir: null,
    default_model: null,
    created_at: "2026-11-06T00:00:00.000Z",
    updated_at: "2026-11-06T00:00:00.000Z",
    active_turn: null,
  };
}

describe("documented behavior", () => {
  it("list cache during during and during leave unchanged", () => {
    const queryClient = new QueryClient();
    const paged: Paged<SessionItem> = {
      items: [item("cs_1", "old title one"), item("cs_2", "old title two")],
      total: 2,
    };
    queryClient.setQueryData(["srv_1", "sessions"], paged);
    queryClient.setQueryData(["srv_1", "sessions", "cs_1"], {
      ...item("cs_1", "old title one"),
      queued_count: 0,
    });

    patchSessionTitle(queryClient, "srv_1", "cs_1", "fix login timeout when");

    const list = queryClient.getQueryData<Paged<SessionItem>>(["srv_1", "sessions"]);
    expect(list?.items[0].title).toBe("fix login timeout when");
    expect(list?.items[1].title).toBe("old title two");
    const detail = queryClient.getQueryData<{ title: string; queued_count: number }>([
      "srv_1",
      "sessions",
      "cs_1",
    ]);
    expect(detail?.title).toBe("fix login timeout when");
    expect(detail?.queued_count).toBe(0);
  });

  it("when empty", () => {
    const queryClient = new QueryClient();
    expect(() => patchSessionTitle(queryClient, "srv_1", "cs_x", "new title")).not.toThrow();
    expect(queryClient.getQueryData(["srv_1", "sessions"])).toBeUndefined();
  });
});
