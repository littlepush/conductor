import { renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { SessionTimeline, TurnTimeline } from "../console/timeline/model";
import { useVisualInputState } from "./useVisualInputState";

function makeTimeline(waitStateRevision: number, status: string | null = null): SessionTimeline {
  const entry: TurnTimeline = {
    turn: {
      turn_id: "tn_1",
      session_id: "cs_1",
      status: "running",
      wait_kind: null,
      waiting_request: null,
    } as never,
    jobs: status === null ? [] : [{ job_id: "jb_1", turn_id: "tn_1", status } as never],
    waitStateRevision,
    messages: [],
    toolCalls: [],
    live: {},
    humanRequestId: null,
    humanRequests: [],
    usage: [],
    artifacts: null,
    transitions: null,
    collapsed: false,
  };
  return { turns: { tn_1: entry }, order: ["tn_1"], queue: [] };
}

describe("useVisualInputState", () => {
  it("waits for a new job transition after each session wait notification", () => {
    const { result, rerender } = renderHook(
      ({ timeline, waiting, sessionRevision }) =>
        useVisualInputState(
          timeline,
          { waiting_human: waiting },
          "srv_1/cs_1",
          sessionRevision,
        ),
      { initialProps: { timeline: makeTimeline(5), waiting: false, sessionRevision: 1 } },
    );

    expect(result.current.composerVisible).toBe(true);

    rerender({ timeline: makeTimeline(5), waiting: true, sessionRevision: 2 });
    expect(result.current).toEqual({
      waitingRequestCount: 1,
      waitingDetailsPending: true,
      composerVisible: false,
    });

    rerender({ timeline: makeTimeline(6, "waiting_human"), waiting: true, sessionRevision: 2 });
    expect(result.current).toEqual({
      waitingRequestCount: 1,
      waitingDetailsPending: false,
      composerVisible: false,
    });

    rerender({ timeline: makeTimeline(7, "completed"), waiting: true, sessionRevision: 2 });
    expect(result.current).toEqual({
      waitingRequestCount: 0,
      waitingDetailsPending: false,
      composerVisible: true,
    });

    rerender({ timeline: makeTimeline(7, "completed"), waiting: false, sessionRevision: 3 });
    rerender({ timeline: makeTimeline(7, "completed"), waiting: true, sessionRevision: 4 });
    expect(result.current.waitingDetailsPending).toBe(true);
    expect(result.current.composerVisible).toBe(false);
  });

  it("accepts a complete job snapshot as evidence that an earlier wait ended", () => {
    const { result, rerender } = renderHook(
      ({ timeline, sessionRevision }) =>
        useVisualInputState(
          timeline,
          { waiting_human: true },
          "srv_1/cs_1",
          sessionRevision,
        ),
      { initialProps: { timeline: makeTimeline(0), sessionRevision: 1 } },
    );

    expect(result.current.waitingDetailsPending).toBe(true);

    rerender({ timeline: makeTimeline(1, "completed"), sessionRevision: 1 });
    expect(result.current).toEqual({
      waitingRequestCount: 0,
      waitingDetailsPending: false,
      composerVisible: true,
    });
  });

  it("treats a refreshed true session value as a later wait notification", () => {
    const { result, rerender } = renderHook(
      ({ timeline, sessionRevision }) =>
        useVisualInputState(
          timeline,
          { waiting_human: true },
          "srv_1/cs_1",
          sessionRevision,
        ),
      { initialProps: { timeline: makeTimeline(1, "waiting_human"), sessionRevision: 1 } },
    );

    expect(result.current.waitingDetailsPending).toBe(false);

    rerender({ timeline: makeTimeline(2, "completed"), sessionRevision: 1 });
    expect(result.current.composerVisible).toBe(true);

    rerender({ timeline: makeTimeline(2, "completed"), sessionRevision: 2 });
    expect(result.current.waitingDetailsPending).toBe(true);
    expect(result.current.composerVisible).toBe(false);

    rerender({ timeline: makeTimeline(3, "waiting_human"), sessionRevision: 2 });
    expect(result.current.waitingDetailsPending).toBe(false);
    expect(result.current.composerVisible).toBe(false);
  });
});
