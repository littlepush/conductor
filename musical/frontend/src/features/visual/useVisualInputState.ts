import { useState } from "react";

import type { SessionItem } from "../../lib/api/types";
import { latestActiveTurn, type SessionTimeline } from "../console/timeline/model";
import { visualInputState } from "./model";

interface WaitCheckpoint {
  sourceKey: string;
  sessionWaiting: boolean;
  sessionRevision: number;
  waitStateRevision: number;
}

function waitCheckpoint(
  sourceKey: string,
  sessionWaiting: boolean,
  sessionRevision: number,
  waitStateRevision: number,
): WaitCheckpoint {
  return { sourceKey, sessionWaiting, sessionRevision, waitStateRevision };
}

/** Keep a session wait active until a later job update or complete snapshot arrives. */
export function useVisualInputState(
  timeline: SessionTimeline | undefined,
  session: Pick<SessionItem, "waiting_human"> | null,
  sessionKey: string,
  sessionRevision: number,
): ReturnType<typeof visualInputState> {
  const latestEntry = latestActiveTurn(timeline);
  const sourceKey = `${sessionKey}/${latestEntry?.turn.turn_id ?? ""}`;
  const sessionWaiting = session?.waiting_human === true;
  const waitStateRevision = latestEntry?.waitStateRevision ?? 0;
  const [checkpoint, setCheckpoint] = useState<WaitCheckpoint>(() =>
    waitCheckpoint(sourceKey, sessionWaiting, sessionRevision, waitStateRevision),
  );
  const notificationChanged = checkpoint.sourceKey !== sourceKey
    || checkpoint.sessionWaiting !== sessionWaiting
    || checkpoint.sessionRevision !== sessionRevision;
  const sessionWaitPending = sessionWaiting
    && (notificationChanged || waitStateRevision <= checkpoint.waitStateRevision);

  if (notificationChanged) {
    setCheckpoint(waitCheckpoint(sourceKey, sessionWaiting, sessionRevision, waitStateRevision));
  }

  return visualInputState(timeline, session, sessionWaitPending);
}
