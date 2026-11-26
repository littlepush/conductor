import { renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { SessionTimeline, TurnTimeline } from "../console/timeline/model";
import { useVisualInputState } from "./useVisualInputState";

function makeTimeline(
  liveWaitJobUpdateOrder: number,
  jobSnapshotStartedOrder: number,
  status: string | null = null,
): SessionTimeline {
  const entry: TurnTimeline = {
    turn: {
      turn_id: "tn_1",
      session_id: "cs_1",
      status: "running",
      wait_kind: null,
      waiting_request: null,
    } as never,
    jobs: status === null ? [] : [{ job_id: "jb_1", turn_id: "tn_1", status } as never],
    liveWaitJobUpdateOrder,
    jobSnapshotStartedOrder,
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

function waitingSession(requestStartedOrder: number, responseReceivedOrder: number) {
  return {
    waiting_human: true,
    waitObservation: { requestStartedOrder, responseReceivedOrder },
  };
}

describe("useVisualInputState", () => {
  it("keeps each confirmed session wait pending until a later job update", () => {
    const { result, rerender } = renderHook(
      ({ timeline, session }) => useVisualInputState(timeline, session),
      {
        initialProps: {
          timeline: makeTimeline(0, 0),
          session: waitingSession(10, 11),
        },
      },
    );

    expect(result.current).toEqual({
      waitingRequestCount: 1,
      waitingDetailsPending: true,
      composerVisible: false,
    });

    rerender({
      timeline: makeTimeline(12, 0, "waiting_human"),
      session: waitingSession(10, 11),
    });
    expect(result.current.waitingDetailsPending).toBe(false);
    expect(result.current.composerVisible).toBe(false);

    rerender({
      timeline: makeTimeline(13, 0, "completed"),
      session: waitingSession(10, 11),
    });
    expect(result.current.composerVisible).toBe(true);

    rerender({
      timeline: makeTimeline(13, 0, "completed"),
      session: waitingSession(14, 15),
    });
    expect(result.current.waitingDetailsPending).toBe(true);
    expect(result.current.composerVisible).toBe(false);
  });

  it("does not let an older job snapshot clear a newer session wait", () => {
    const session = waitingSession(20, 21);
    const { result, rerender } = renderHook(
      ({ timeline }) => useVisualInputState(timeline, session),
      { initialProps: { timeline: makeTimeline(0, 0) } },
    );

    rerender({ timeline: makeTimeline(0, 19, "completed") });
    expect(result.current.waitingDetailsPending).toBe(true);
    expect(result.current.composerVisible).toBe(false);

    rerender({ timeline: makeTimeline(0, 22, "completed") });
    expect(result.current).toEqual({
      waitingRequestCount: 0,
      waitingDetailsPending: false,
      composerVisible: true,
    });
  });

  it("ignores an older true session response after a later job completion", () => {
    const { result, rerender } = renderHook(
      ({ timeline, session }) => useVisualInputState(timeline, session),
      {
        initialProps: {
          timeline: makeTimeline(31, 0, "completed"),
          session: waitingSession(30, 32),
        },
      },
    );

    expect(result.current).toEqual({
      waitingRequestCount: 0,
      waitingDetailsPending: false,
      composerVisible: true,
    });

    rerender({
      timeline: makeTimeline(31, 0, "completed"),
      session: waitingSession(33, 34),
    });
    expect(result.current.waitingDetailsPending).toBe(true);
    expect(result.current.composerVisible).toBe(false);
  });

  it("keeps unversioned session waits pending until job details are present", () => {
    const { result } = renderHook(() =>
      useVisualInputState(makeTimeline(0, 0), { waiting_human: true }),
    );

    expect(result.current.waitingDetailsPending).toBe(true);
    expect(result.current.composerVisible).toBe(false);
  });
});
