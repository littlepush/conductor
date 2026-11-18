import { getSession } from "../../../lib/api/sessions";
import type { ServerEntry, SessionDetail } from "../../../lib/api/types";

let waitObservationOrder = 0;

export interface SessionWaitObservation {
  requestStartedOrder: number;
  responseReceivedOrder: number;
}

export type SessionWithWaitObservation = SessionDetail & {
  waitObservation: SessionWaitObservation;
};

/** Return a process-local order for comparing wait observations from independent requests. */
export function nextWaitObservationOrder(): number {
  waitObservationOrder += 1;
  return waitObservationOrder;
}

/** Load session details with the request ordering needed by Visual wait handling. */
export async function getSessionWithWaitObservation(
  server: ServerEntry,
  sessionId: string,
): Promise<SessionWithWaitObservation> {
  const requestStartedOrder = nextWaitObservationOrder();
  const session = await getSession(server, sessionId);
  return {
    ...session,
    waitObservation: {
      requestStartedOrder,
      responseReceivedOrder: nextWaitObservationOrder(),
    },
  };
}
