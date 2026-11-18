import { describe, expect, it } from "vitest";

import type { SessionTimeline, TurnTimeline } from "../console/timeline/model";
import { visualWaitRefreshTurnId } from "./useVisualWaitJobRefresh";

function makeTimeline(
  liveWaitJobUpdateOrder: number,
  jobSnapshotStartedOrder: number,
  jobStatus: string | null = null,
): SessionTimeline {
  const entry: TurnTimeline = {
    turn: {
      turn_id: "tn_1",
      session_id: "cs_1",
      status: "running",
    } as never,
    jobs: jobStatus === null
      ? []
      : [{ job_id: "jb_1", turn_id: "tn_1", status: jobStatus } as never],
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

describe("visualWaitRefreshTurnId", () => {
  it("requests a later job snapshot when the existing snapshot overlaps the session request", () => {
    const turnId = visualWaitRefreshTurnId(
      makeTimeline(0, 25, "completed"),
      waitingSession(20, 30),
    );

    expect(turnId).toBe("tn_1");
  });

  it("accepts a job snapshot that started after the session response", () => {
    const turnId = visualWaitRefreshTurnId(
      makeTimeline(0, 31, "completed"),
      waitingSession(20, 30),
    );

    expect(turnId).toBeNull();
  });

  it("accepts a live job update that followed the session request", () => {
    const turnId = visualWaitRefreshTurnId(
      makeTimeline(21, 0, "completed"),
      waitingSession(20, 30),
    );

    expect(turnId).toBeNull();
  });

  it("does not refresh while the waiting job is already present", () => {
    const turnId = visualWaitRefreshTurnId(
      makeTimeline(21, 0, "waiting_human"),
      waitingSession(20, 30),
    );

    expect(turnId).toBeNull();
  });
});
