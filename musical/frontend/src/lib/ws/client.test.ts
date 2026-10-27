// WS 客户端的 vitest：?token= 拼接、Basic 服务器自动选轮询通道、订阅 / 引用计数、
// 实时帧去重、断线指数退避重连后重新订阅。

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ServerEntry } from "../api/types";
import type { ClientFrame } from "./frames";
import { buildWsUrl } from "./frames";
import { connectionCount, resetConnectionsForTest, subscribeSession } from "./client";

/** 假 WebSocket：记录发出的帧，测试手动触发 open / 收帧 / 断线。 */
class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  readyState = 0; // 0=CONNECTING 1=OPEN 3=CLOSED
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: (() => void) | null = null;
  readonly sent: string[] = [];
  closed = false;

  constructor(readonly url: string) {
    FakeWebSocket.instances.push(this);
  }

  send(data: string): void {
    this.sent.push(data);
  }

  close(): void {
    this.closed = true;
  }

  // —— 测试辅助 ——
  doOpen(): void {
    this.readyState = 1;
    this.onopen?.();
  }

  receive(frame: unknown): void {
    this.onmessage?.({ data: JSON.stringify(frame) });
  }

  doClose(): void {
    this.readyState = 3;
    this.onclose?.();
  }
}

function makeServer(auth: ServerEntry["auth"], id = "srv_ws"): ServerEntry {
  return { id, name: id, baseUrl: "http://127.0.0.1:4099", auth, createdAt: "2026-10-28T00:00:00.000Z" };
}

/** 拉历史的 REST 全部给空结果（本组用例只关心帧流行为）。 */
function stubHistoryFetch(): void {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation((url: string) => {
      let body: unknown = { items: [], total: 0 };
      if (url.includes("/events")) {
        body = { items: [] };
      }
      return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
    }),
  );
}

function turnFrame(turnId: string): unknown {
  return { frame: "turn", turn_id: turnId, turn: { turn_id: turnId, session_id: "cs_x", status: "running" } };
}

function eventFrame(turnId: string, eventId: string): unknown {
  return {
    frame: "event",
    turn_id: turnId,
    event: { frame: "event", protocol: 1, event: "message_chunk", event_id: eventId, ts: "", baton_instance: "", session_id: "cs_x", agent_session_id: "", provider: "opencode", subagent: null, cmd_id: null, data: {} },
  };
}

beforeEach(() => {
  FakeWebSocket.instances = [];
  resetConnectionsForTest();
  stubHistoryFetch();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("buildWsUrl", () => {
  it("TOKEN 型拼 ?token=（URL 编码）", () => {
    const url = buildWsUrl(
      { baseUrl: "http://127.0.0.1:4099", auth: { type: "token", token: "tk 123&x" } },
      "/ws/client",
    );
    expect(url).toBe("ws://127.0.0.1:4099/ws/client?token=tk%20123%26x");
  });

  it("NONE 型不带查询参数；https → wss", () => {
    expect(buildWsUrl({ baseUrl: "http://h:1", auth: { type: "none" } }, "/ws/client")).toBe("ws://h:1/ws/client");
    expect(buildWsUrl({ baseUrl: "https://h:1", auth: { type: "none" } }, "/ws/client")).toBe("wss://h:1/ws/client");
  });

  it("baseUrl 带尾斜杠时不产生双斜杠", () => {
    expect(buildWsUrl({ baseUrl: "http://h:1/", auth: { type: "none" } }, "/ws/client")).toBe("ws://h:1/ws/client");
  });
});

describe("subscribeSession 通道选择", () => {
  it("Basic 服务器自动选 REST 轮询降级通道（§3.3-④）", () => {
    const server = makeServer({ type: "basic", username: "u", password: "p" });
    const channel = subscribeSession(server, "cs_x", () => {}, { pollIntervalMs: 60_000 });
    expect(channel.mode).toBe("polling");
    channel.close();
  });

  it("NONE 服务器走 WS 通道并懒建连", () => {
    const server = makeServer({ type: "none" });
    const channel = subscribeSession(server, "cs_x", () => {}, { WebSocketImpl: FakeWebSocket as never });
    expect(channel.mode).toBe("ws");
    expect(FakeWebSocket.instances.length).toBe(1);
    channel.close();
  });

  it("TOKEN 服务器 WS 建连带 ?token=", () => {
    const server = makeServer({ type: "token", token: "tk" });
    const channel = subscribeSession(server, "cs_x", () => {}, { WebSocketImpl: FakeWebSocket as never });
    expect(FakeWebSocket.instances[0].url).toBe("ws://127.0.0.1:4099/ws/client?token=tk");
    channel.close();
  });
});

describe("WS 连接行为", () => {
  it("连接打开后重新订阅全部会话（onopen 补发 subscribe）", () => {
    const server = makeServer({ type: "none" });
    const channel = subscribeSession(server, "cs_x", () => {}, { WebSocketImpl: FakeWebSocket as never });
    const ws = FakeWebSocket.instances[0];
    ws.doOpen();
    expect(ws.sent.some((data) => data.includes('"subscribe"') && data.includes("cs_x"))).toBe(true);
    channel.close();
  });

  it("实时 event 帧按 event_id 去重", () => {
    const server = makeServer({ type: "none" });
    const received: ClientFrame[] = [];
    const channel = subscribeSession(server, "cs_x", (frame) => received.push(frame), {
      WebSocketImpl: FakeWebSocket as never,
    });
    const ws = FakeWebSocket.instances[0];
    ws.doOpen();
    ws.receive(eventFrame("tn_x", "e1"));
    ws.receive(eventFrame("tn_x", "e1"));
    ws.receive(eventFrame("tn_x", "e2"));
    expect(received.filter((frame) => frame.frame === "event")).toHaveLength(2);
    channel.close();
  });

  it("turn / job 帧直接透传", () => {
    const server = makeServer({ type: "none" });
    const received: ClientFrame[] = [];
    const channel = subscribeSession(server, "cs_x", (frame) => received.push(frame), {
      WebSocketImpl: FakeWebSocket as never,
    });
    const ws = FakeWebSocket.instances[0];
    ws.doOpen();
    ws.receive(turnFrame("tn_x"));
    ws.receive({ frame: "job", turn_id: "tn_x", job: { job_id: "jb_1", session_id: "cs_x" } });
    expect(received.filter((frame) => frame.frame === "turn")).toHaveLength(1);
    expect(received.filter((frame) => frame.frame === "job")).toHaveLength(1);
    channel.close();
  });

  it("引用计数：同一会话多次订阅共享连接，退订到零才关闭", () => {
    const server = makeServer({ type: "none" });
    const options = { WebSocketImpl: FakeWebSocket as never };
    const first = subscribeSession(server, "cs_x", () => {}, options);
    const second = subscribeSession(server, "cs_x", () => {}, options);
    expect(FakeWebSocket.instances.length).toBe(1);
    first.close();
    expect(FakeWebSocket.instances[0].closed).toBe(false);
    second.close();
    expect(FakeWebSocket.instances[0].closed).toBe(true);
    expect(connectionCount()).toBe(0);
  });

  it("断线后指数退避重连，重连成功重新订阅", async () => {
    vi.useFakeTimers();
    const server = makeServer({ type: "none" });
    const channel = subscribeSession(server, "cs_x", () => {}, {
      WebSocketImpl: FakeWebSocket as never,
      backoffBaseMs: 100,
      backoffMaxMs: 1000,
    });
    const first = FakeWebSocket.instances[0];
    first.doOpen();
    first.doClose();

    // 退避起步 100ms（±10% 抖动）：推进 150ms 应触发重连
    await vi.advanceTimersByTimeAsync(150);
    expect(FakeWebSocket.instances.length).toBe(2);
    const second = FakeWebSocket.instances[1];
    second.doOpen();
    expect(second.sent.some((data) => data.includes('"subscribe"'))).toBe(true);
    channel.close();
  });
});
