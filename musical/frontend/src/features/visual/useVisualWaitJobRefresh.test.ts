import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ServerEntry } from "../../lib/api/types";
import type { SessionTimeline, TurnTimeline } from "../console/timeline/model";
import { useTimelineStore } from "../console/timeline/store";
import {
  useVisualWaitJobRefresh,
  visualWaitRefreshTurnId,
} from "./useVisualWaitJobRefresh";

const SERVER: ServerEntry = {
  id: "srv_local",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-11-18T00:00:00Z",
};

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  useTimelineStore.setState({
    sessions: {},
    sessionVersions: {},
    hydrated: {},
    inflight: {},
  });
});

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

describe("useVisualWaitJobRefresh", () => {
  it("retries the same session response after a job request fails", async () => {
    vi.useFakeTimers();
    let jobRequestCount = 0;
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      if (!String(input).endsWith("/jobs")) {
        return {
          ok: true,
          status: 200,
          text: async () => JSON.stringify({ items: [] }),
        } as Response;
      }
      jobRequestCount += 1;
      if (jobRequestCount === 1) {
        throw new Error("job request failed");
      }
      return {
        ok: true,
        status: 200,
        text: async () => JSON.stringify({
          items: [{
            job_id: "jb_1",
            turn_id: "tn_1",
            status: "waiting_human",
          }],
        }),
      } as Response;
    }));
    const key = "srv_local/cs_1";
    useTimelineStore.setState({
      sessions: { [key]: makeTimeline(0, 25, "completed") },
      sessionVersions: { [key]: 0 },
      hydrated: { [`${key}/tn_1`]: true },
      inflight: {},
    });
    const session = waitingSession(20, 30);

    const { unmount } = renderHook(() => {
      const timeline = useTimelineStore((state) => state.sessions[key]);
      useVisualWaitJobRefresh(SERVER, "cs_1", timeline, session, true);
    });
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(jobRequestCount).toBe(1);
    expect(useTimelineStore.getState().inflight[`${key}/tn_1`]).toBe(false);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(999);
    });
    expect(jobRequestCount).toBe(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(jobRequestCount).toBe(2);
    expect(useTimelineStore.getState().sessions[key].turns.tn_1.jobs[0]?.status)
      .toBe("waiting_human");
    unmount();
  });
});
