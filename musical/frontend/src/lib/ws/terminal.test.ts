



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

describe("documented behavior", () => {
  it("connect run /ws/terminal(NONE token)", () => {
    const { session, ws } = makeSession();
    session.connect();
    expect(ws().url).toBe("ws://127.0.0.1:4099/ws/terminal");
  });

  it("TOKEN type composition?token=", () => {
    FakeWebSocket.instances = [];
    const tokenServer: ServerEntry = { ...SERVER, auth: { type: "token", token: "t-1" } };
    const session = new TerminalSession(tokenServer, {}, {
      WebSocketImpl: FakeWebSocket as unknown as typeof WebSocket,
    });
    session.connect();
    const last = FakeWebSocket.instances[FakeWebSocket.instances.length - 1];
    expect(last.url).toBe("ws://127.0.0.1:4099/ws/terminal?token=t-1");
  });

  it("Basic type directly (browser WS Basic header)", () => {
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
    expect(onError).toHaveBeenCalledWith("basic-auth", expect.stringMatching(/basic/i));
    expect(onStateChange).toHaveBeenCalledWith("closed");
  });

  it("hello open pid/version/protocol", () => {
    const onHello = vi.fn();
    const onStateChange = vi.fn();
    const { session, ws } = makeSession({ onHello, onStateChange });
    session.connect();
    expect(onStateChange).toHaveBeenCalledWith("connecting");
    ws().serverSends({ frame: "hello", version: "0.1.0", protocol: 1, pid: 12345 });
    expect(onStateChange).toHaveBeenCalledWith("open");
    expect(onHello).toHaveBeenCalledWith({ version: "0.1.0", protocol: 1, pid: 12345 } satisfies TerminalHello);
  });

  it("open before input/resize send;open after send", () => {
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

  it("empty input follow no-op ignore (§16.1)", () => {
    const { session, ws } = makeSession();
    session.connect();
    ws().serverSends({ frame: "hello", version: "", protocol: 1, pid: 1 });
    session.sendInput("");
    expect(ws().sent).toHaveLength(0);
  });

  it("output / exit / error", () => {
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
    expect(onError).toHaveBeenCalledWith("protocol", "[protocol_error] bad frame");
  });

  it("invalid resize send (1–999)", () => {
    const { session, ws } = makeSession();
    session.connect();
    ws().serverSends({ frame: "hello", version: "", protocol: 1, pid: 1 });
    session.resize(0, 40);
    session.resize(1000, 40);
    session.resize(80.5, 40);
    expect(ws().sent).toHaveLength(0);
  });

  it("server after state closed", () => {
    const onStateChange = vi.fn();
    const { session, ws } = makeSession({ onStateChange });
    session.connect();
    ws().serverSends({ frame: "hello", version: "", protocol: 1, pid: 1 });
    ws().close();
    expect(session.currentState).toBe("closed");
    expect(onStateChange).toHaveBeenLastCalledWith("closed");
  });

  it("reconnect old new (= new terminal)", () => {
    const { session, ws } = makeSession();
    session.connect();
    const first = ws();
    session.reconnect();
    expect(FakeWebSocket.instances).toHaveLength(2);
    expect(ws()).not.toBe(first);
  });

  it("close after", () => {
    const onOutput = vi.fn();
    const { session, ws } = makeSession({ onOutput });
    session.connect();
    session.close();
    ws().serverSends({ frame: "output", data: "late" });
    expect(onOutput).not.toHaveBeenCalled();
  });
});

describe("documented behavior", () => {
  it("1–999", () => {
    expect(isValidPtySize(1, 1)).toBe(true);
    expect(isValidPtySize(999, 999)).toBe(true);
    expect(isValidPtySize(0, 40)).toBe(false);
    expect(isValidPtySize(1000, 40)).toBe(false);
    expect(isValidPtySize(80.5, 40)).toBe(false);
    expect(isValidPtySize(80, -1)).toBe(false);
  });
});

describe("TerminalSession and", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });


  function openSession(handlers = {}) {
    const made = makeSession(handlers);
    made.session.connect();
    made.ws().onopen?.();
    made.ws().serverSends({ frame: "hello", version: "0.1.0", protocol: 1, pid: 1 });
    return made;
  }

  it("open after send periodically ping(api.md §16 ping→pong),pong continue under", () => {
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

  it("hello before (PTY not ready) do not send ping", () => {
    const { session, ws } = makeSession();
    session.connect();
    ws().onopen?.();
    vi.advanceTimersByTime(PING_INTERVAL_MS * 2);
    expect(ws().sent).toHaveLength(0);
    session.close();
  });

  it("pong continue pong", () => {
    const { session, ws } = openSession();
    for (let round = 0; round < 5; round += 1) {
      vi.advanceTimersByTime(PING_INTERVAL_MS);
      ws().serverSends({ frame: "pong" });
    }
    expect(session.currentState).toBe("open");
    session.close();
  });

  it("output also (with)", () => {
    const { session, ws } = openSession();
    for (let round = 0; round < 3; round += 1) {
      vi.advanceTimersByTime(PING_INTERVAL_MS);
      ws().serverSends({ frame: "output", data: "x" });
    }
    expect(session.currentState).toBe("open");
    session.close();
  });

  it("ping without response (): report link lost", () => {
    const onError = vi.fn();
    const onStateChange = vi.fn();
    const { session, ws } = openSession({ onError, onStateChange });
    vi.advanceTimersByTime(PING_INTERVAL_MS);
    expect(ws().sent).toHaveLength(1);

    vi.advanceTimersByTime(PING_INTERVAL_MS);
    expect(onError).toHaveBeenCalledOnce();
    expect(onError).toHaveBeenCalledWith("link-lost", "terminal link lost");
    expect(session.currentState).toBe("closed");
    expect(onStateChange).toHaveBeenLastCalledWith("closed");
    vi.advanceTimersByTime(PING_INTERVAL_MS * 2);
    expect(ws().sent).toHaveLength(1);
  });

  it("TCP (without exit directly close):onclose link lost", () => {
    const onError = vi.fn();
    const { session, ws } = openSession({ onError });
    ws().close();
    expect(onError).toHaveBeenCalledWith("link-lost", "terminal link lost");
    expect(session.currentState).toBe("closed");
  });

  it("exit after server normal exit path", () => {
    const onExit = vi.fn();
    const onError = vi.fn();
    const { session, ws } = openSession({ onExit, onError });
    ws().serverSends({ frame: "exit", code: 0 });
    ws().close();
    expect(onExit).toHaveBeenCalledWith(0);
    expect(onError).not.toHaveBeenCalled();
    expect(session.currentState).toBe("closed");
  });

  it("close(disconnect / uninstall)", () => {
    const onError = vi.fn();
    const { session } = openSession({ onError });
    session.close();
    expect(onError).not.toHaveBeenCalled();
    expect(session.currentState).toBe("closed");
  });

  it("after reconnect: state new normal", () => {
    const onError = vi.fn();
    const { session, ws } = openSession({ onError });
    ws().close();
    expect(onError).toHaveBeenCalledTimes(1);
    session.reconnect();
    ws().onopen?.();

    ws().close();
    expect(onError).toHaveBeenCalledTimes(2);
    expect(onError).toHaveBeenLastCalledWith("link-lost", "terminal link lost");
  });
});
