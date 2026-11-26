


import { afterEach, describe, expect, it, vi } from "vitest";

import { listOpenedSessions, registerOpenedSession, removeOpenedSession } from "./openedSessions";
import type { ServerEntry } from "./types";

const SERVER: ServerEntry = {
  id: "srv_f",
  name: "F",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-11-04T00:00:00.000Z",
};

function stubFetch(payload: unknown, status = 200): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn().mockImplementation(
    () =>
      Promise.resolve(
        new Response(status === 204 ? null : JSON.stringify(payload), { status }),
      ),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("openedSessions endpoint", () => {
  it("GET /api/opened-sessions: (without)", async () => {
    const fetchMock = stubFetch({ items: [], total: 0 });
    const result = await listOpenedSessions(SERVER);
    expect(fetchMock.mock.calls[0][0]).toBe("http://127.0.0.1:4099/api/opened-sessions");
    expect(result).toEqual({ items: [], total: 0 });
  });

  it("POST /api/opened-sessions:body {session_id}", async () => {
    const fetchMock = stubFetch({ session_id: "cs_1", opened_at: "2026-11-04T01:00:00.000Z" });
    const result = await registerOpenedSession(SERVER, "cs_1");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://127.0.0.1:4099/api/opened-sessions");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({ session_id: "cs_1" });
    expect(result.session_id).toBe("cs_1");
  });

  it("DELETE /api/opened-sessions/{sid}:204 parse as null", async () => {
    const fetchMock = stubFetch(null, 204);
    const result = await removeOpenedSession(SERVER, "cs_1");
    expect(fetchMock.mock.calls[0][0]).toBe("http://127.0.0.1:4099/api/opened-sessions/cs_1");
    expect(fetchMock.mock.calls[0][1].method).toBe("DELETE");
    expect(result).toBeNull();
  });
});
