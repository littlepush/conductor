


import { describe, expect, it } from "vitest";

import type { HealthInfo, ServerEntry } from "../../../lib/api/types";
import { BASIC_WS_HINT, testConnection } from "./testConnection";

const HEALTH: HealthInfo = { status: "ok", version: "0.1.0", protocol: 1, baton_version: "1.0.0" };

const okHealth = () => Promise.resolve(HEALTH);

function tokenServer(): ServerEntry {
  return {
    id: "srv_t",
    name: "t",
    baseUrl: "http://t.local:4099",
    auth: { type: "token", token: "tok" },
    createdAt: "2026-10-28T00:00:00.000Z",
  };
}


class FakeOpenWs {
  static OPEN_INSTANCES: FakeOpenWs[] = [];
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  closed = false;
  constructor(url: string) {
    void url;
    FakeOpenWs.OPEN_INSTANCES.push(this);
    queueMicrotask(() => this.onopen?.());
  }
  close() {
    this.closed = true;
  }
}


class FakeErrorWs {
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(url: string) {
    void url;
    queueMicrotask(() => this.onerror?.());
  }
  close() {}
}

describe("documented behavior", () => {
  it("TOKEN type:REST and WS", async () => {
    FakeOpenWs.OPEN_INSTANCES = [];
    const result = await testConnection(tokenServer(), {
      fetchHealthImpl: okHealth,
      WebSocketImpl: FakeOpenWs as unknown as typeof WebSocket,
    });
    expect(result.rest.ok).toBe(true);
    expect(result.rest.line).toBe("✓ GET /api/health · v0.1.0 · protocol 1");
    expect(result.ws?.ok).toBe(true);
    expect(result.ws?.line).toBe("✓ WS /ws/client · connected");
    expect(FakeOpenWs.OPEN_INSTANCES[0]?.closed).toBe(true);
  });

  it("NONE type:WS without token", async () => {
    const server: ServerEntry = { ...tokenServer(), auth: { type: "none" } };
    const result = await testConnection(server, {
      fetchHealthImpl: okHealth,
      WebSocketImpl: FakeOpenWs as unknown as typeof WebSocket,
    });
    expect(result.rest.ok).toBe(true);
    expect(result.ws?.ok).toBe(true);
  });

  it("BASIC type:WS", async () => {
    FakeOpenWs.OPEN_INSTANCES = [];
    const server: ServerEntry = {
      ...tokenServer(),
      auth: { type: "basic", username: "u", password: "p" },
    };
    const result = await testConnection(server, {
      fetchHealthImpl: okHealth,
      WebSocketImpl: FakeOpenWs as unknown as typeof WebSocket,
    });
    expect(result.rest.ok).toBe(true);
    expect(result.ws?.ok).toBe(false);
    expect(result.ws?.line).toBe(`✕ WS /ws/client · ${BASIC_WS_HINT}`);

    expect(FakeOpenWs.OPEN_INSTANCES.length).toBe(0);
  });

  it("REST failure:✕ error code", async () => {
    const failHealth = () => Promise.reject(new Error("network down"));
    const result = await testConnection(tokenServer(), {
      fetchHealthImpl: failHealth,
      WebSocketImpl: FakeOpenWs as unknown as typeof WebSocket,
    });
    expect(result.rest.ok).toBe(false);
    expect(result.rest.line).toBe("✕ GET /api/health · unreachable");

    expect(result.ws?.ok).toBe(true);
  });

  it("WS failure:WS ✕", async () => {
    const result = await testConnection(tokenServer(), {
      fetchHealthImpl: okHealth,
      WebSocketImpl: FakeErrorWs as unknown as typeof WebSocket,
    });
    expect(result.rest.ok).toBe(true);
    expect(result.ws?.ok).toBe(false);
    expect(result.ws?.line).toBe("✕ WS /ws/client · handshake failed");
  });
});
