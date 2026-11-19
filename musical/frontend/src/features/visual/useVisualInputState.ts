import type { SessionItem } from "../../lib/api/types";
import { latestActiveTurn, type SessionTimeline } from "../console/timeline/model";
import type { SessionWaitObservation } from "../console/timeline/waitOrdering";
import { visualInputState } from "./model";

/** Compare request start order so late older responses cannot change the current wait. */
export function useVisualInputState(
  timeline: SessionTimeline | undefined,
  session: (Pick<SessionItem, "waiting_human"> & {
    waitObservation?: SessionWaitObservation;
  }) | null,
): ReturnType<typeof visualInputState> {
  const latestEntry = latestActiveTurn(timeline);
  const sessionWaiting = session?.waiting_human === true;
  const observation = session?.waitObservation;
  const liveWaitJobUpdateOrder = latestEntry?.liveWaitJobUpdateOrder ?? 0;
  const jobSnapshotStartedOrder = latestEntry?.jobSnapshotStartedOrder ?? 0;
  const sessionWaitPending = sessionWaiting && (
    observation === undefined
    || (
      liveWaitJobUpdateOrder <= observation.requestStartedOrder
      && jobSnapshotStartedOrder <= observation.responseReceivedOrder
    )
  );

  return visualInputState(timeline, session, sessionWaitPending);
}
