// TerminalSession 帧协议测试（api.md §16.1）：hello/input/resize/output/exit/error、
// Basic 型服务器不可用、尺寸合法性、断线状态；心跳保活与断线归因（2026-11-06
// 用户反馈：断开无提示）。

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ServerEntry } from "../api/types";
import { PING_INTERVAL_MS } from "./heartbeat";
import { isValidPtySize, TerminalSession, type TerminalHello } from "./terminal";

const SERVER: ServerEntry = {
  id: "srv_x",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-10-28T00:00:00.000Z",
};

/** 最小假 WebSocket：记录 send、按脚本推送消息。 */
class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  readonly sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: (() => void) | null = null;
  readonly readyState = 1;
  readonly url: string;

  constructor(url: string) {
    this.url = url;
    FakeWebSocket.instances.push(this);
  }

  send(data: string): void {
    this.sent.push(data);
  }

  close(): void {
    this.onclose?.();
  }

  serverSends(frame: unknown): void {
    this.onmessage?.({ data: JSON.stringify(frame) });
  }
}

function makeSession(handlers = {}) {
  FakeWebSocket.instances = [];
  const session = new TerminalSession(SERVER, handlers, {
    WebSocketImpl: FakeWebSocket as unknown as typeof WebSocket,
  });
  return { session, ws: () => FakeWebSocket.instances[FakeWebSocket.instances.length - 1] };
}

describe("TerminalSession", () => {
  it("connect 走 /ws/terminal（NONE 型不带 token）", () => {
    const { session, ws } = makeSession();
    session.connect();
    expect(ws().url).toBe("ws://127.0.0.1:4099/ws/terminal");
  });

  it("TOKEN 型拼 ?token=", () => {
    FakeWebSocket.instances = [];
    const tokenServer: ServerEntry = { ...SERVER, auth: { type: "token", token: "t-1" } };
    const session = new TerminalSession(tokenServer, {}, {
      WebSocketImpl: FakeWebSocket as unknown as typeof WebSocket,
    });
    session.connect();
    const last = FakeWebSocket.instances[FakeWebSocket.instances.length - 1];
    expect(last.url).toBe("ws://127.0.0.1:4099/ws/terminal?token=t-1");
  });

  it("Basic 型直接报错且不建连（浏览器 WS 带不了 Basic 头）", () => {
    FakeWebSocket.instances = [];
    const basicServer: ServerEntry = { ...SERVER, auth: { type: "basic", username: "u", password: "p" } };
    const onError = vi.fn();
    const onStateChange = vi.fn();
    const session = new TerminalSession(basicServer, { onError, onStateChange }, {
      WebSocketImpl: FakeWebSocket as unknown as typeof WebSocket,
    });
    session.connect();
    expect(FakeWebSocket.instances).toHaveLength(0);
    expect(onError).toHaveBeenCalledOnce();
    expect(String(onError.mock.calls[0][0])).toMatch(/basic/i);
    expect(onStateChange).toHaveBeenCalledWith("closed");
  });

  it("hello 帧转 open 并回传 pid/version/protocol", () => {
    const onHello = vi.fn();
    const onStateChange = vi.fn();
    const { session, ws } = makeSession({ onHello, onStateChange });
    session.connect();
    expect(onStateChange).toHaveBeenCalledWith("connecting");
    ws().serverSends({ frame: "hello", version: "0.1.0", protocol: 1, pid: 12345 });
    expect(onStateChange).toHaveBeenCalledWith("open");
    expect(onHello).toHaveBeenCalledWith({ version: "0.1.0", protocol: 1, pid: 12345 } satisfies TerminalHello);
  });

  it("open 前 input/resize 不发送；open 后按帧协议发送", () => {
    const { session, ws } = makeSession();
    session.connect();
    session.sendInput("ls\n");
    session.resize(120, 40);
    expect(ws().sent).toHaveLength(0);
    ws().serverSends({ frame: "hello", version: "0.1.0", protocol: 1, pid: 1 });
    session.sendInput("ls\n");
    session.resize(120, 40);
    expect(ws().sent).toEqual([
      JSON.stringify({ frame: "input", data: "ls\n" }),
      JSON.stringify({ frame: "resize", cols: 120, rows: 40 }),
    ]);
  });

  it("空 input 按 no-op 忽略（§16.1）", () => {
    const { session, ws } = makeSession();
    session.connect();
    ws().serverSends({ frame: "hello", version: "", protocol: 1, pid: 1 });
    session.sendInput("");
    expect(ws().sent).toHaveLength(0);
  });

  it("output / exit / error 帧分发到回调", () => {
    const onOutput = vi.fn();
    const onExit = vi.fn();
    const onError = vi.fn();
    const { session, ws } = makeSession({ onOutput, onExit, onError });
    session.connect();
    ws().serverSends({ frame: "output", data: "hi\r\n" });
    ws().serverSends({ frame: "exit", code: 0 });
    ws().serverSends({ frame: "error", code: "protocol_error", message: "bad frame" });
    expect(onOutput).toHaveBeenCalledWith("hi\r\n");
    expect(onExit).toHaveBeenCalledWith(0);
    expect(onError).toHaveBeenCalledWith("[protocol_error] bad frame");
  });

  it("非法 resize 尺寸不发送（1–999 整数域）", () => {
    const { session, ws } = makeSession();
    session.connect();
    ws().serverSends({ frame: "hello", version: "", protocol: 1, pid: 1 });
    session.resize(0, 40);
    session.resize(1000, 40);
    session.resize(80.5, 40);
    expect(ws().sent).toHaveLength(0);
  });

  it("服务端关连接后状态 closed", () => {
    const onStateChange = vi.fn();
    const { session, ws } = makeSession({ onStateChange });
    session.connect();
    ws().serverSends({ frame: "hello", version: "", protocol: 1, pid: 1 });
    ws().close();
    expect(session.currentState).toBe("closed");
    expect(onStateChange).toHaveBeenLastCalledWith("closed");
  });

  it("reconnect 关旧连新建连（= 新终端）", () => {
    const { session, ws } = makeSession();
    session.connect();
    const first = ws();
    session.reconnect();
    expect(FakeWebSocket.instances).toHaveLength(2);
    expect(ws()).not.toBe(first);
  });

  it("close 后回调不再触发", () => {
    const onOutput = vi.fn();
    const { session, ws } = makeSession({ onOutput });
    session.connect();
    session.close();
    ws().serverSends({ frame: "output", data: "late" });
    expect(onOutput).not.toHaveBeenCalled();
  });
});

describe("isValidPtySize", () => {
  it("1–999 整数合法", () => {
    expect(isValidPtySize(1, 1)).toBe(true);
    expect(isValidPtySize(999, 999)).toBe(true);
    expect(isValidPtySize(0, 40)).toBe(false);
    expect(isValidPtySize(1000, 40)).toBe(false);
    expect(isValidPtySize(80.5, 40)).toBe(false);
    expect(isValidPtySize(80, -1)).toBe(false);
  });
});

describe("TerminalSession 心跳保活与断线归因", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  /** 建连并走到 open（onopen + hello），心跳起跑。 */
  function openSession(handlers = {}) {
    const made = makeSession(handlers);
    made.session.connect();
    made.ws().onopen?.();
    made.ws().serverSends({ frame: "hello", version: "0.1.0", protocol: 1, pid: 1 });
    return made;
  }

  it("open 后定期发 ping（api.md §16 ping→pong），pong 判活继续下一轮", () => {
    const { session, ws } = openSession();
    for (let round = 0; round < 3; round += 1) {
      vi.advanceTimersByTime(PING_INTERVAL_MS);
      ws().serverSends({ frame: "pong" });
    }
    expect(ws().sent).toEqual([
      JSON.stringify({ frame: "ping" }),
      JSON.stringify({ frame: "ping" }),
      JSON.stringify({ frame: "ping" }),
    ]);
    expect(session.currentState).toBe("open");
    session.close();
  });

  it("hello 前（PTY 未就绪）不发 ping", () => {
    const { session, ws } = makeSession();
    session.connect();
    ws().onopen?.();
    vi.advanceTimersByTime(PING_INTERVAL_MS * 2);
    expect(ws().sent).toHaveLength(0);
    session.close();
  });

  it("pong 回帧判活：持续 pong 不误杀", () => {
    const { session, ws } = openSession();
    for (let round = 0; round < 5; round += 1) {
      vi.advanceTimersByTime(PING_INTERVAL_MS);
      ws().serverSends({ frame: "pong" });
    }
    expect(session.currentState).toBe("open");
    session.close();
  });

  it("output 等业务帧同样判活（有流量的连接不心跳也不误杀）", () => {
    const { session, ws } = openSession();
    for (let round = 0; round < 3; round += 1) {
      vi.advanceTimersByTime(PING_INTERVAL_MS);
      ws().serverSends({ frame: "output", data: "x" });
    }
    expect(session.currentState).toBe("open");
    session.close();
  });

  it("ping 无应答（链路死亡）：报 connection lost 并主动断开", () => {
    const onError = vi.fn();
    const onStateChange = vi.fn();
    const { session, ws } = openSession({ onError, onStateChange });
    vi.advanceTimersByTime(PING_INTERVAL_MS);
    expect(ws().sent).toHaveLength(1);
    // 无任何回帧 → 判死：归因一次、状态转 closed、不再发 ping
    vi.advanceTimersByTime(PING_INTERVAL_MS);
    expect(onError).toHaveBeenCalledOnce();
    expect(onError).toHaveBeenCalledWith("connection lost — network interrupted or server offline");
    expect(session.currentState).toBe("closed");
    expect(onStateChange).toHaveBeenLastCalledWith("closed");
    vi.advanceTimersByTime(PING_INTERVAL_MS * 2);
    expect(ws().sent).toHaveLength(1);
  });

  it("TCP 静默掐断（无 exit 直接 close）：onclose 兜底报 connection lost", () => {
    const onError = vi.fn();
    const { session, ws } = openSession({ onError });
    ws().close();
    expect(onError).toHaveBeenCalledWith("connection lost — network interrupted or server offline");
    expect(session.currentState).toBe("closed");
  });

  it("exit 后服务端关连接：正常退出路径不归因为断线", () => {
    const onExit = vi.fn();
    const onError = vi.fn();
    const { session, ws } = openSession({ onExit, onError });
    ws().serverSends({ frame: "exit", code: 0 });
    ws().close();
    expect(onExit).toHaveBeenCalledWith(0);
    expect(onError).not.toHaveBeenCalled();
    expect(session.currentState).toBe("closed");
  });

  it("主动 close（挂断 / 卸载）不触发断线归因", () => {
    const onError = vi.fn();
    const { session } = openSession({ onError });
    session.close();
    expect(onError).not.toHaveBeenCalled();
    expect(session.currentState).toBe("closed");
  });

  it("断线归因后 reconnect：归因状态清零，新连接可正常报错", () => {
    const onError = vi.fn();
    const { session, ws } = openSession({ onError });
    ws().close();
    expect(onError).toHaveBeenCalledTimes(1);
    session.reconnect();
    ws().onopen?.();
    // 新连接被掐断同样能再报一次（每次连接独立归因）
    ws().close();
    expect(onError).toHaveBeenCalledTimes(2);
    expect(onError).toHaveBeenLastCalledWith("connection lost — network interrupted or server offline");
  });
});
