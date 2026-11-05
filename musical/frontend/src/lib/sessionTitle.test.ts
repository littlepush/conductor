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

describe("patchSessionTitle", () => {
  it("改写列表缓存中命中条目与详情缓存，未命中不动", () => {
    const queryClient = new QueryClient();
    const paged: Paged<SessionItem> = {
      items: [item("cs_1", "旧标题一"), item("cs_2", "旧标题二")],
      total: 2,
    };
    queryClient.setQueryData(["srv_1", "sessions"], paged);
    queryClient.setQueryData(["srv_1", "sessions", "cs_1"], {
      ...item("cs_1", "旧标题一"),
      queued_count: 0,
    });

    patchSessionTitle(queryClient, "srv_1", "cs_1", "修复登录超时");

    const list = queryClient.getQueryData<Paged<SessionItem>>(["srv_1", "sessions"]);
    expect(list?.items[0].title).toBe("修复登录超时");
    expect(list?.items[1].title).toBe("旧标题二");
    const detail = queryClient.getQueryData<{ title: string; queued_count: number }>([
      "srv_1",
      "sessions",
      "cs_1",
    ]);
    expect(detail?.title).toBe("修复登录超时");
    expect(detail?.queued_count).toBe(0);
  });

  it("缓存不在时是安全空操作", () => {
    const queryClient = new QueryClient();
    expect(() => patchSessionTitle(queryClient, "srv_1", "cs_x", "新标题")).not.toThrow();
    expect(queryClient.getQueryData(["srv_1", "sessions"])).toBeUndefined();
  });
});
