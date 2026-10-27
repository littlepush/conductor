// TEST CONNECTION 探测逻辑的 vitest 覆盖（U4 验证表第 1 项：
// TOKEN 型 REST / WS 两行都通，BASIC 型 WS 行明确不可用并按 §3.3-④ 提示）。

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

/** 假 WebSocket：open 立即触发的实现。 */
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

/** 假 WebSocket：立即报错的实现。 */
class FakeErrorWs {
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(url: string) {
    void url;
    queueMicrotask(() => this.onerror?.());
  }
  close() {}
}

describe("testConnection", () => {
  it("TOKEN 型：REST 与 WS 两行都通", async () => {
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

  it("NONE 型：WS 不带 token 也能建连", async () => {
    const server: ServerEntry = { ...tokenServer(), auth: { type: "none" } };
    const result = await testConnection(server, {
      fetchHealthImpl: okHealth,
      WebSocketImpl: FakeOpenWs as unknown as typeof WebSocket,
    });
    expect(result.rest.ok).toBe(true);
    expect(result.ws?.ok).toBe(true);
  });

  it("BASIC 型：WS 行明确不可用并按定稿提示，且不尝试建连", async () => {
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
    // Basic 型不试建连（浏览器握手带不了 Authorization 头，必失败）
    expect(FakeOpenWs.OPEN_INSTANCES.length).toBe(0);
  });

  it("REST 失败：✕ 行带错误码", async () => {
    const failHealth = () => Promise.reject(new Error("network down"));
    const result = await testConnection(tokenServer(), {
      fetchHealthImpl: failHealth,
      WebSocketImpl: FakeOpenWs as unknown as typeof WebSocket,
    });
    expect(result.rest.ok).toBe(false);
    expect(result.rest.line).toBe("✕ GET /api/health · unreachable");
    // 两行相互独立：REST 挂了 WS 照常探测
    expect(result.ws?.ok).toBe(true);
  });

  it("WS 握手失败：WS 行 ✕", async () => {
    const result = await testConnection(tokenServer(), {
      fetchHealthImpl: okHealth,
      WebSocketImpl: FakeErrorWs as unknown as typeof WebSocket,
    });
    expect(result.rest.ok).toBe(true);
    expect(result.ws?.ok).toBe(false);
    expect(result.ws?.line).toBe("✕ WS /ws/client · handshake failed");
  });
});
