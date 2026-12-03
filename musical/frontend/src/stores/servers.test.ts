import { beforeEach, describe, expect, it } from "vitest";

import { loadActiveServerId, loadServers } from "../lib/storage/servers";
import { initServers, selectActiveServer, useServersStore } from "./servers";

const ORIGIN = "http://localhost:5173";
const SERVICE_ID = "0f4c9b2e-8a31-4d6f-9a52-1b7c3e5d4a10";

beforeEach(() => {
  localStorage.clear();
  useServersStore.setState({ servers: [], activeServerId: null });
});

describe("initServers", () => {
  it("uses one current Podium and ignores the saved active server", () => {
    localStorage.setItem(
      "conductor.servers",
      JSON.stringify({
        version: 1,
        items: [
          {
            id: "srv_local",
            name: "LOCAL",
            baseUrl: ORIGIN,
            auth: { type: "token", token: "local-token" },
            createdAt: "2026-11-01T00:00:00.000Z",
          },
          {
            id: "srv_remote",
            name: "REMOTE",
            baseUrl: "http://remote.invalid",
            auth: { type: "token", token: "remote-token" },
            createdAt: "2026-11-02T00:00:00.000Z",
          },
        ],
      }),
    );
    localStorage.setItem("conductor.activeServer", JSON.stringify("srv_remote"));

    initServers(ORIGIN, "/web/");

    const state = useServersStore.getState();
    expect(state.servers).toEqual([
      {
        id: "srv_local",
        name: "LOCAL",
        baseUrl: ORIGIN,
        auth: { type: "token", token: "local-token" },
        createdAt: "2026-11-01T00:00:00.000Z",
      },
    ]);
    expect(state.activeServerId).toBe("srv_local");
    expect(selectActiveServer(state)).toEqual(state.servers[0]);
    expect(loadServers()).toHaveLength(2);
    expect(loadActiveServerId()).toBe("srv_remote");
  });

  it("does not reuse credentials from a local entry for another origin", () => {
    localStorage.setItem(
      "conductor.servers",
      JSON.stringify({
        version: 1,
        items: [
          {
            id: "srv_local",
            name: "LOCAL",
            baseUrl: "http://another.invalid",
            auth: { type: "token", token: "wrong-origin" },
            createdAt: "2026-11-01T00:00:00.000Z",
          },
        ],
      }),
    );

    initServers(ORIGIN, "/web/");

    expect(useServersStore.getState().servers[0]).toMatchObject({
      id: "srv_local",
      baseUrl: ORIGIN,
      auth: { type: "none" },
    });
  });

  it("keeps the Site service prefix and uses the Site session for authentication", () => {
    localStorage.setItem(
      "conductor.servers",
      JSON.stringify({
        version: 1,
        items: [
          {
            id: "srv_local",
            name: "LOCAL",
            baseUrl: ORIGIN,
            auth: { type: "token", token: "direct-only" },
            createdAt: "2026-11-01T00:00:00.000Z",
          },
        ],
      }),
    );

    initServers(ORIGIN, `/p/${SERVICE_ID}/web/`);

    expect(useServersStore.getState()).toMatchObject({
      activeServerId: "srv_local",
      servers: [
        {
          id: "srv_local",
          baseUrl: `${ORIGIN}/p/${SERVICE_ID}`,
          auth: { type: "none" },
        },
      ],
    });
  });

  it("does not allow legacy server actions to change the current target", () => {
    initServers(ORIGIN, "/web/");
    const before = useServersStore.getState();

    before.addServer({
      name: "REMOTE",
      baseUrl: "http://remote.invalid",
      auth: { type: "none" },
    });
    before.updateServer("srv_local", { baseUrl: "http://remote.invalid" });
    before.setActiveServer("srv_remote");
    before.removeServer("srv_local");

    expect(useServersStore.getState().servers).toEqual(before.servers);
    expect(useServersStore.getState().activeServerId).toBe("srv_local");
  });
});
