import { describe, expect, it, vi } from "vitest";

import { getSession } from "../../../lib/api/sessions";
import type { ServerEntry, SessionDetail } from "../../../lib/api/types";
import { getSessionWithWaitObservation } from "./waitOrdering";

vi.mock("../../../lib/api/sessions", () => ({ getSession: vi.fn() }));

const SERVER = { id: "srv_1" } as ServerEntry;
const SESSION = { session_id: "cs_1", waiting_human: true } as SessionDetail;

function deferredSession() {
  let resolve!: (session: SessionDetail) => void;
  const promise = new Promise<SessionDetail>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

describe("getSessionWithWaitObservation", () => {
  it("records request start order separately from reversed response order", async () => {
    const first = deferredSession();
    const second = deferredSession();
    vi.mocked(getSession)
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise);

    const firstRequest = getSessionWithWaitObservation(SERVER, "cs_1");
    const secondRequest = getSessionWithWaitObservation(SERVER, "cs_1");
    second.resolve(SESSION);
    const secondResult = await secondRequest;
    first.resolve(SESSION);
    const firstResult = await firstRequest;

    expect(firstResult.waitObservation.requestStartedOrder)
      .toBeLessThan(secondResult.waitObservation.requestStartedOrder);
    expect(secondResult.waitObservation.responseReceivedOrder)
      .toBeLessThan(firstResult.waitObservation.responseReceivedOrder);
  });
});
