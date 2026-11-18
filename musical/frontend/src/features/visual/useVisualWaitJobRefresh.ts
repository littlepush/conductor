import { useEffect, useRef } from "react";

import type { ServerEntry, SessionItem } from "../../lib/api/types";
import { latestActiveTurn, type SessionTimeline } from "../console/timeline/model";
import { useTimelineStore } from "../console/timeline/store";
import type { SessionWaitObservation } from "../console/timeline/waitOrdering";

type WaitSession = Pick<SessionItem, "waiting_human"> & {
  waitObservation?: SessionWaitObservation;
};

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

/** Request one job snapshot after a session response that reports an unresolved wait. */
export function useVisualWaitJobRefresh(
  server: ServerEntry | null,
  sessionId: string | null,
  timeline: SessionTimeline | undefined,
  session: WaitSession | null,
  enabled: boolean,
): void {
  const turnId = visualWaitRefreshTurnId(timeline, session);
  const requestKey = server && sessionId && turnId
    ? `${server.id}/${sessionId}/${turnId}`
    : null;
  const requestInFlight = useTimelineStore((state) =>
    requestKey === null ? false : state.inflight[requestKey] === true,
  );
  const refreshTurnJobs = useTimelineStore((state) => state.refreshTurnJobs);
  const requestedResponseOrder = useRef<number | null>(null);
  const responseReceivedOrder = session?.waitObservation?.responseReceivedOrder ?? null;

  useEffect(() => {
    if (
      !enabled
      || server === null
      || sessionId === null
      || turnId === null
      || requestKey === null
      || requestInFlight
      || responseReceivedOrder === null
      || requestedResponseOrder.current === responseReceivedOrder
      || useTimelineStore.getState().inflight[requestKey] === true
    ) {
      return;
    }
    refreshTurnJobs(server, sessionId, turnId);
    requestedResponseOrder.current = responseReceivedOrder;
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
