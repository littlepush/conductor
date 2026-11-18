import { useEffect, useRef } from "react";

import type { ServerEntry, SessionItem } from "../../lib/api/types";
import { latestActiveTurn, type SessionTimeline } from "../console/timeline/model";
import { useTimelineStore } from "../console/timeline/store";
import type { SessionWaitObservation } from "../console/timeline/waitOrdering";

type WaitSession = Pick<SessionItem, "waiting_human"> & {
  waitObservation?: SessionWaitObservation;
};

const RETRY_BASE_MS = 1_000;
const RETRY_MAX_MS = 10_000;

export function visualWaitRefreshTurnId(
  timeline: SessionTimeline | undefined,
  session: WaitSession | null,
): string | null {
  const entry = latestActiveTurn(timeline);
  const observation = session?.waitObservation;
  if (
    session?.waiting_human !== true
    || observation === undefined
    || entry === null
    || entry.jobs.some((job) => job.status === "waiting_human")
  ) {
    return null;
  }
  const liveWaitJobUpdateOrder = entry.liveWaitJobUpdateOrder ?? 0;
  const jobSnapshotStartedOrder = entry.jobSnapshotStartedOrder ?? 0;
  return liveWaitJobUpdateOrder <= observation.requestStartedOrder
    && jobSnapshotStartedOrder <= observation.responseReceivedOrder
    ? entry.turn.turn_id
    : null;
}

/** Retry job snapshots while a session response reports an unresolved wait. */
export function useVisualWaitJobRefresh(
  server: ServerEntry | null,
  sessionId: string | null,
  timeline: SessionTimeline | undefined,
  session: WaitSession | null,
  enabled = true,
): void {
  const turnId = visualWaitRefreshTurnId(timeline, session);
  const requestKey = server && sessionId && turnId
    ? `${server.id}/${sessionId}/${turnId}`
    : null;
  const requestInFlight = useTimelineStore((state) =>
    requestKey === null ? false : state.inflight[requestKey] === true,
  );
  const refreshTurnJobs = useTimelineStore((state) => state.refreshTurnJobs);
  const responseReceivedOrder = session?.waitObservation?.responseReceivedOrder ?? null;
  const attemptedRequestKey = useRef<string | null>(null);
  const attemptCount = useRef(0);

  useEffect(() => {
    if (
      !enabled
      || server === null
      || sessionId === null
      || turnId === null
      || requestKey === null
      || requestInFlight
      || responseReceivedOrder === null
      || useTimelineStore.getState().inflight[requestKey] === true
    ) {
      return;
    }
    const responseKey = `${requestKey}/${responseReceivedOrder}`;
    const requestJobs = () => {
      if (useTimelineStore.getState().inflight[requestKey] === true) {
        return;
      }
      attemptedRequestKey.current = responseKey;
      attemptCount.current += 1;
      refreshTurnJobs(server, sessionId, turnId);
    };

    if (attemptedRequestKey.current !== responseKey) {
      attemptCount.current = 0;
      requestJobs();
      return;
    }

    const retryDelay = Math.min(
      RETRY_BASE_MS * (2 ** Math.max(0, attemptCount.current - 1)),
      RETRY_MAX_MS,
    );
    const timeoutId = window.setTimeout(requestJobs, retryDelay);
    return () => window.clearTimeout(timeoutId);
  }, [
    enabled,
    refreshTurnJobs,
    requestInFlight,
    requestKey,
    responseReceivedOrder,
    server,
    sessionId,
    turnId,
  ]);
}
