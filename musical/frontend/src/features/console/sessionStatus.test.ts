// S2 侧栏会话条目的状态圆点映射（sessionStatus.ts）。

import { describe, expect, it } from "vitest";

import type { SessionItem, Turn } from "../../lib/api/types";
import { sessionDot } from "./sessionStatus";

function makeSession(activeTurn: Partial<Turn> | null): SessionItem {
  return {
    session_id: "cs_x",
    title: "t",
    default_provider: "opencode",
    default_workdir: "~/p",
    created_at: "2026-10-27T10:00:00",
    updated_at: "2026-10-27T10:00:00",
    active_turn: activeTurn ? ({ status: "running", ...activeTurn } as Turn) : null,
  };
}

describe("sessionDot", () => {
  it("空白草稿 → warn（设计稿 S2.4 橙色圆点）", () => {
    expect(sessionDot(null, true)).toBe("warn");
  });

  it("在途 turn running → warn", () => {
    expect(sessionDot(makeSession({ status: "running" }), false)).toBe("warn");
  });

  it("在途 turn waiting_human → warn", () => {
    expect(sessionDot(makeSession({ status: "waiting_human" }), false)).toBe("warn");
  });

  it("在途快照 failed / error → err", () => {
    expect(sessionDot(makeSession({ status: "failed" }), false)).toBe("err");
    expect(sessionDot(makeSession({ status: "error" }), false)).toBe("err");
  });

  it("无在途 turn → ok", () => {
    expect(sessionDot(makeSession(null), false)).toBe("ok");
  });
});
