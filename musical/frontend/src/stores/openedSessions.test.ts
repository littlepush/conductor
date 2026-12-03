








import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { listOpenedSessions, registerOpenedSession, removeOpenedSession } from "../lib/api/openedSessions";
import type { OpenedSessionEntry } from "../lib/api/openedSessions";
import type { ServerEntry } from "../lib/api/types";
import { refreshOpenedSessions, refreshOpenedSessionsFor, useOpenedSessionsStore } from "./openedSessions";
import { useServersStore } from "./servers";

vi.mock("../lib/api/openedSessions");

const SERVER_A: ServerEntry = {
  id: "srv_a",
  name: "A",
  baseUrl: "http://a.local",
  auth: { type: "none" },
  createdAt: "2026-11-04T00:00:00.000Z",
};
const SERVER_B: ServerEntry = {
  id: "srv_b",
  name: "B",
  baseUrl: "http://b.local",
  auth: { type: "none" },
  createdAt: "2026-11-04T00:00:00.000Z",
};

function items() {
  return useOpenedSessionsStore.getState().items;
}


function tick(iso: string) {
  vi.setSystemTime(new Date(iso));
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-11-04T10:00:00.000Z"));
  vi.clearAllMocks();
  useServersStore.setState({ servers: [SERVER_A, SERVER_B], activeServerId: SERVER_A.id });
  useOpenedSessionsStore.setState({ items: [] });
});

afterEach(() => {
  vi.useRealTimers();
});

describe("openedSessions list order and server synchronize", () => {
  it("(new open), server request", async () => {
    vi.mocked(registerOpenedSession).mockResolvedValue({ session_id: "cs_1", opened_at: "" });
    tick("2026-11-04T10:00:01.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    tick("2026-11-04T10:00:02.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_2");
    tick("2026-11-04T10:00:03.000Z");
    useOpenedSessionsStore.getState().register("srv_b", "cs_3");
    expect(items().map((item) => `${item.serverId}/${item.sid}`)).toEqual([
      "srv_b/cs_3",
      "srv_a/cs_2",
      "srv_a/cs_1",
    ]);
    await vi.waitFor(() => expect(vi.mocked(registerOpenedSession).mock.calls.length).toBe(3));
    expect(vi.mocked(registerOpenedSession).mock.calls[0]).toEqual([SERVER_A, "cs_1"]);
    expect(vi.mocked(registerOpenedSession).mock.calls[2]).toEqual([SERVER_B, "cs_3"]);
  });

  it("session (duplicate register) keep and original when server", async () => {
    vi.mocked(registerOpenedSession).mockResolvedValue({ session_id: "", opened_at: "" });
    tick("2026-11-04T10:00:01.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    tick("2026-11-04T10:00:02.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_2");
    tick("2026-11-04T10:00:03.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_3");
    await vi.waitFor(() => expect(vi.mocked(registerOpenedSession).mock.calls.length).toBe(3));
    const before = items();

    useOpenedSessionsStore.getState().register("srv_a", "cs_2");
    expect(items()).toEqual(before);
    expect(vi.mocked(registerOpenedSession).mock.calls.length).toBe(3);
  });

  it("× remove after again open = again register", async () => {
    vi.mocked(registerOpenedSession).mockResolvedValue({ session_id: "", opened_at: "" });
    vi.mocked(removeOpenedSession).mockResolvedValue(null);
    tick("2026-11-04T10:00:01.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    tick("2026-11-04T10:00:02.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_2");
    useOpenedSessionsStore.getState().remove("srv_a", "cs_1");
    expect(items().map((item) => item.sid)).toEqual(["cs_2"]);
    await vi.waitFor(() => expect(vi.mocked(removeOpenedSession)).toHaveBeenCalledWith(SERVER_A, "cs_1"));
    tick("2026-11-04T10:00:03.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    expect(items().map((item) => item.sid)).toEqual(["cs_1", "cs_2"]);
  });

  it("removeServer server (), server", async () => {
    vi.mocked(registerOpenedSession).mockResolvedValue({ session_id: "", opened_at: "" });
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");
    useOpenedSessionsStore.getState().register("srv_b", "cs_2");
    useOpenedSessionsStore.getState().removeServer("srv_a");
    expect(items().map((item) => `${item.serverId}/${item.sid}`)).toEqual(["srv_b/cs_2"]);
    expect(vi.mocked(removeOpenedSession)).not.toHaveBeenCalled();
  });

  it("with of server id: do not send server request", async () => {
    useOpenedSessionsStore.getState().register("srv_gone", "cs_9");
    expect(items().map((item) => item.sid)).toEqual(["cs_9"]);
    expect(vi.mocked(registerOpenedSession)).not.toHaveBeenCalled();
  });
});

describe("refreshOpenedSessions", () => {
  it("loads opened sessions only from the current Podium", async () => {
    vi.mocked(listOpenedSessions).mockImplementation(async (server) => {
      if (server.id === "srv_a") {
        return {
          items: [
            { session_id: "cs_1", opened_at: "2026-11-04T09:00:00.000Z" },
            { session_id: "cs_2", opened_at: "2026-11-04T11:00:00.000Z" },
          ],
          total: 2,
        };
      }
      return { items: [{ session_id: "cs_3", opened_at: "2026-11-04T10:00:00.000Z" }], total: 1 };
    });
    await refreshOpenedSessions();
    expect(items().map((item) => `${item.serverId}/${item.sid}`)).toEqual([
      "srv_a/cs_2",
      "srv_a/cs_1",
    ]);
    expect(vi.mocked(listOpenedSessions)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(listOpenedSessions)).toHaveBeenCalledWith(SERVER_A);
  });

  it("does not fall through to another saved server when the current Podium is offline", async () => {
    vi.mocked(listOpenedSessions).mockImplementation(async (server) => {
      if (server.id === "srv_a") {
        throw new Error("offline");
      }
      return { items: [{ session_id: "cs_3", opened_at: "2026-11-04T10:00:00.000Z" }], total: 1 };
    });
    await refreshOpenedSessions();
    expect(items()).toEqual([]);
    expect(vi.mocked(listOpenedSessions)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(listOpenedSessions)).toHaveBeenCalledWith(SERVER_A);
  });

  it("new response return, register success after", async () => {
    let resolvePost: ((entry: OpenedSessionEntry) => void) | undefined;
    vi.mocked(registerOpenedSession).mockReturnValue(
      new Promise<OpenedSessionEntry>((resolve) => {
        resolvePost = resolve;
      }),
    );
    vi.mocked(listOpenedSessions).mockResolvedValue({ items: [], total: 0 });

    tick("2026-11-04T10:00:01.000Z");
    useOpenedSessionsStore.getState().register("srv_a", "cs_1");

    expect(items().map((item) => item.sid)).toEqual(["cs_1"]);

    await refreshOpenedSessions();
    expect(items()).toEqual([]);

    resolvePost?.({ session_id: "cs_1", opened_at: "2026-11-04T10:00:01.000Z" });
    await Promise.resolve();
    await Promise.resolve();
    expect(items().map((item) => item.sid)).toEqual(["cs_1"]);
  });
});

describe("dropLocal and follow server new (2026-11-08 when synchronize)", () => {
  it("dropLocal only server API(remove)", () => {
    useOpenedSessionsStore.setState({
      items: [
        { serverId: "srv_a", sid: "cs_1", openedAt: "2026-11-04T10:00:01.000Z" },
        { serverId: "srv_b", sid: "cs_2", openedAt: "2026-11-04T10:00:02.000Z" },
      ],
    });
    useOpenedSessionsStore.getState().dropLocal("srv_a", "cs_1");
    expect(items()).toEqual([{ serverId: "srv_b", sid: "cs_2", openedAt: "2026-11-04T10:00:02.000Z" }]);

    useOpenedSessionsStore.getState().dropLocal("srv_a", "cs_404");
    expect(items()).toHaveLength(1);
    expect(vi.mocked(removeOpenedSession)).not.toHaveBeenCalled();
  });

  it("refreshOpenedSessionsFor only server item, other server keep", async () => {
    vi.mocked(listOpenedSessions).mockResolvedValue({
      items: [{ session_id: "cs_9", opened_at: "2026-11-04T11:00:00.000Z" }],
      total: 1,
    });
    useOpenedSessionsStore.setState({
      items: [
        { serverId: "srv_a", sid: "cs_old_a", openedAt: "2026-11-04T09:00:00.000Z" },
        { serverId: "srv_b", sid: "cs_keep", openedAt: "2026-11-04T10:00:00.000Z" },
      ],
    });
    await refreshOpenedSessionsFor("srv_a");


    expect(items()).toEqual([
      { serverId: "srv_a", sid: "cs_9", openedAt: "2026-11-04T11:00:00.000Z" },
      { serverId: "srv_b", sid: "cs_keep", openedAt: "2026-11-04T10:00:00.000Z" },
    ]);
    expect(vi.mocked(listOpenedSessions)).toHaveBeenCalledWith(SERVER_A);
  });

  it("refreshOpenedSessionsFor failure keep", async () => {
    vi.mocked(listOpenedSessions).mockRejectedValue(new Error("offline"));
    const before = items();
    await refreshOpenedSessionsFor("srv_a");
    expect(items()).toEqual(before);
  });

  it("refreshOpenedSessionsFor server delete when", async () => {
    useOpenedSessionsStore.setState({
      items: [{ serverId: "srv_ghost", sid: "cs_g", openedAt: "2026-11-04T10:00:00.000Z" }],
    });
    await refreshOpenedSessionsFor("srv_ghost");
    expect(items()).toEqual([]);
  });
});
