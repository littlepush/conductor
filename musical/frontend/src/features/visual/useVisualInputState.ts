import { useState } from "react";

import type { SessionItem } from "../../lib/api/types";
import { latestActiveTurn, type SessionTimeline } from "../console/timeline/model";
import { visualInputState } from "./model";

interface WaitCheckpoint {
  sourceKey: string;
  sessionWaiting: boolean;
  waitStateRevision: number;
}

function waitCheckpoint(
  sourceKey: string,
  sessionWaiting: boolean,
  waitStateRevision: number,
): WaitCheckpoint {
  return { sourceKey, sessionWaiting, waitStateRevision };
}

/** Keep a new session wait active until a matching job wait transition arrives. */
export function useVisualInputState(
  timeline: SessionTimeline | undefined,
  session: Pick<SessionItem, "waiting_human"> | null,
  sessionKey: string,
): ReturnType<typeof visualInputState> {
  const latestEntry = latestActiveTurn(timeline);
  const sourceKey = `${sessionKey}/${latestEntry?.turn.turn_id ?? ""}`;
  const sessionWaiting = session?.waiting_human === true;
  const waitStateRevision = latestEntry?.waitStateRevision ?? 0;
  const [checkpoint, setCheckpoint] = useState<WaitCheckpoint>(() =>
    waitCheckpoint(sourceKey, sessionWaiting, waitStateRevision),
  );
  const notificationChanged = checkpoint.sourceKey !== sourceKey
    || checkpoint.sessionWaiting !== sessionWaiting;
  const sessionWaitPending = sessionWaiting
    && (notificationChanged || waitStateRevision <= checkpoint.waitStateRevision);

  if (notificationChanged) {
    setCheckpoint(waitCheckpoint(sourceKey, sessionWaiting, waitStateRevision));
  }

  return visualInputState(timeline, session, sessionWaitPending);
}
