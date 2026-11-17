import { describe, expect, it } from "vitest";

import type { TurnTimeline } from "../console/timeline/model";
import { turnElapsed } from "./model";

function makeEntry(turn: Record<string, unknown>): TurnTimeline {
  return {
    turn: {
      turn_id: "tn_1",
      session_id: "cs_1",
      status: "completed",
      started_at: "2026-11-18T10:00:00Z",
      finished_at: "2026-11-18T10:00:30Z",
      duration_ms: null,
      ...turn,
    } as never,
    jobs: [],
    messages: [],
    toolCalls: [],
    live: {},
    visualChunks: [],
    humanRequestId: null,
    humanRequests: [],
    usage: [],
    artifacts: [],
    transitions: [],
    collapsed: false,
  };
}

describe("Visual turn elapsed time", () => {
  it("prefers the stored duration", () => {
    expect(turnElapsed(makeEntry({ duration_ms: 72_000 }), Date.now())).toBe("01:12");
  });

  it("uses timestamps for a finished turn and never keeps it running", () => {
    expect(turnElapsed(makeEntry({}), new Date("2026-11-18T12:00:00Z").getTime())).toBe("00:30");
  });

  it("shows an unavailable value when terminal timing facts are incomplete", () => {
    expect(turnElapsed(makeEntry({ started_at: null, finished_at: null }), Date.now())).toBe("—");
  });
});
