


import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ServerEntry } from "../api/types";
import type { ClientFrame, ServerListFrame } from "./frames";
import { buildWsUrl } from "./frames";
import { PING_INTERVAL_MS } from "./heartbeat";
import {
  connectionCount,
  ensureTurnHistoryFor,
  lastConnectionState,
  onConnectionState,
  resetConnectionsForTest,
  resyncQueueForSession,
  subscribeServerEvents,
  subscribeSession,
} from "./client";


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
  it("TOKEN type composition?token=(URL encode)", () => {
    const url = buildWsUrl(
      { baseUrl: "http://127.0.0.1:4099", auth: { type: "token", token: "tk 123&x" } },
      "/ws/client",
    );
    expect(url).toBe("ws://127.0.0.1:4099/ws/client?token=tk%20123%26x");
  });

  it("uses ws for HTTP servers and wss for HTTPS servers without authentication", () => {
    expect(buildWsUrl({ baseUrl: "http://h:1", auth: { type: "none" } }, "/ws/client")).toBe("ws://h:1/ws/client");
    expect(buildWsUrl({ baseUrl: "https://h:1", auth: { type: "none" } }, "/ws/client")).toBe("wss://h:1/ws/client");
  });

  it("baseUrl when", () => {
    expect(buildWsUrl({ baseUrl: "http://h:1/", auth: { type: "none" } }, "/ws/client")).toBe("ws://h:1/ws/client");
  });
});

describe("subscribeSession select", () => {
  it("Basic server automatic select REST (§3.3-④)", () => {
    const server = makeServer({ type: "basic", username: "u", password: "p" });
    const channel = subscribeSession(server, "cs_x", () => {}, { pollIntervalMs: 60_000 });
    expect(channel.mode).toBe("polling");
    channel.close();
  });

  it("NONE server run WS", () => {
    const server = makeServer({ type: "none" });
    const channel = subscribeSession(server, "cs_x", () => {}, { WebSocketImpl: FakeWebSocket as never });
    expect(channel.mode).toBe("ws");
    expect(FakeWebSocket.instances.length).toBe(1);
    channel.close();
  });

  it("TOKEN server WS?token=", () => {
    const server = makeServer({ type: "token", token: "tk" });
    const channel = subscribeSession(server, "cs_x", () => {}, { WebSocketImpl: FakeWebSocket as never });
    expect(FakeWebSocket.instances[0].url).toBe("ws://127.0.0.1:4099/ws/client?token=tk");
    channel.close();
  });
});

describe("WebSocket connection behavior", () => {
  it("loads every event page for a long running turn", async () => {
    const eventCursors: number[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string) => {
        if (url.includes("/events")) {
          const after = Number(new URL(url).searchParams.get("after_seq") ?? 0);
          eventCursors.push(after);
          const items = after >= 21_000
            ? []
            : Array.from({ length: 1000 }, (_, index) => {
                const seq = after + index + 1;
                return {
                  seq,
                  event_id: `ev_${seq}`,
                  turn_id: "tn_long",
                  session_id: "cs_x",
                  event: "notice",
                  ts: "2026-11-18T10:00:00Z",
                  job_id: null,
                  step_id: null,
                  payload: {
                    frame: "event",
                    protocol: 1,
                    event: "notice",
                    event_id: `ev_${seq}`,
                    ts: "2026-11-18T10:00:00Z",
                    session_id: "cs_x",
                    data: {},
                  },
                };
              });
          return Promise.resolve(new Response(JSON.stringify({ items }), { status: 200 }));
        }
        if (url.includes("/turns") && !url.includes("/messages") && !url.includes("/chunks")) {
          return Promise.resolve(new Response(JSON.stringify({
            items: [{
              turn_id: "tn_long",
              session_id: "cs_x",
              status: "running",
              created_at: "2026-11-18T10:00:00Z",
            }],
            total: 1,
          }), { status: 200 }));
        }
        return Promise.resolve(new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 }));
      }),
    );
    const channel = subscribeSession(makeServer({ type: "none" }), "cs_x", () => {}, {
      WebSocketImpl: FakeWebSocket as never,
    });
    await vi.waitFor(() => expect(eventCursors).toContain(21_000), { timeout: 5000 });
    expect(eventCursors.length).toBeGreaterThan(20);
    channel.close();
  });

  it("connection open after again session (onopen send later subscribe)", () => {
    const server = makeServer({ type: "none" });
    const channel = subscribeSession(server, "cs_x", () => {}, { WebSocketImpl: FakeWebSocket as never });
    const ws = FakeWebSocket.instances[0];
    ws.doOpen();
    expect(ws.sent.some((data) => data.includes('"subscribe"') && data.includes("cs_x"))).toBe(true);
    channel.close();
  });

  it("when event event_id deduplicate", () => {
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

  it("turn / job frame directly pass through", () => {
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

  it("session_title session_id route directly pass through (server without deduplicate)", () => {
    const server = makeServer({ type: "none" });
    const received: ClientFrame[] = [];
    const channel = subscribeSession(server, "cs_x", (frame) => received.push(frame), {
      WebSocketImpl: FakeWebSocket as never,
    });
    const ws = FakeWebSocket.instances[0];
    ws.doOpen();

    ws.receive({ frame: "session_title", session_id: "cs_x", title: "fix login timeout when", source: "generated" });
    ws.receive({ frame: "session_title", session_id: "cs_x", title: "fix login timeout when", source: "generated" });
    ws.receive({ frame: "session_title", session_id: "cs_other", title: "Other session", source: "generated" });
    const titles = received.filter((frame) => frame.frame === "session_title");
    expect(titles).toHaveLength(2);
    expect(titles[0]).toEqual({
      frame: "session_title",
      session_id: "cs_x",
      title: "fix login timeout when",
      source: "generated",
    });
    channel.close();
  });

  it("same session close", () => {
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

  it("after success again subscribe", async () => {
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


    await vi.advanceTimersByTimeAsync(150);
    expect(FakeWebSocket.instances.length).toBe(2);
    const second = FakeWebSocket.instances[1];
    second.doOpen();
    expect(second.sent.some((data) => data.includes('"subscribe"'))).toBe(true);
    channel.close();
  });

  it("reconnect reloads active jobs so missed execution data is delivered", async () => {
    vi.useFakeTimers();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string) => {
        if (url.includes("/jobs")) {
          return Promise.resolve(new Response(JSON.stringify({
            items: [{
              job_id: "jb_ready",
              turn_id: "tn_live",
              session_id: "cs_x",
              status: "completed",
              execution_data_ready: true,
            }],
            total: 1,
          }), { status: 200 }));
        }
        if (url.includes("/turns") && !url.includes("/messages")) {
          return Promise.resolve(new Response(JSON.stringify({
            items: [{
              turn_id: "tn_live",
              session_id: "cs_x",
              status: "running",
              created_at: "2026-11-18T10:00:00Z",
            }],
            total: 1,
          }), { status: 200 }));
        }
        return Promise.resolve(new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 }));
      }),
    );
    const received: ClientFrame[] = [];
    const server = makeServer({ type: "none" });
    const channel = subscribeSession(
      server,
      "cs_x",
      (frame) => received.push(frame),
      {
        WebSocketImpl: FakeWebSocket as never,
        backoffBaseMs: 100,
        backoffMaxMs: 1000,
      },
      (frames) => received.push(...frames),
    );
    const first = FakeWebSocket.instances[0];
    first.doOpen();
    await vi.advanceTimersByTimeAsync(0);
    expect(received.some((frame) => frame.frame === "job")).toBe(false);

    first.doClose();
    await vi.advanceTimersByTimeAsync(150);
    const second = FakeWebSocket.instances[1];
    second.doOpen();
    await vi.advanceTimersByTimeAsync(0);

    await vi.waitFor(() => {
      expect(received).toContainEqual({
        frame: "job",
        turn_id: "tn_live",
        job: expect.objectContaining({
          job_id: "jb_ready",
          execution_data_ready: true,
        }),
      });
    });
    channel.close();
  });
});

describe("WS and connection state broadcast (2026-11-06 user without notice)", () => {
  it("connection open after send periodically ping(api.md §7 ping→pong),pong", async () => {
    vi.useFakeTimers();
    const server = makeServer({ type: "none" });
    const channel = subscribeSession(server, "cs_x", () => {}, { WebSocketImpl: FakeWebSocket as never });
    const ws = FakeWebSocket.instances[0];
    ws.doOpen();
    await vi.advanceTimersByTimeAsync(PING_INTERVAL_MS);
    expect(ws.sent).toContain(JSON.stringify({ frame: "ping" }));
    ws.receive({ frame: "pong" });
    await vi.advanceTimersByTimeAsync(PING_INTERVAL_MS);
    expect(ws.sent.filter((data) => data === JSON.stringify({ frame: "ping" }))).toHaveLength(2);
    expect(FakeWebSocket.instances).toHaveLength(1);
    channel.close();
  });

  it("ping without TCP timeout when", async () => {
    vi.useFakeTimers();
    const server = makeServer({ type: "none" });
    const channel = subscribeSession(server, "cs_x", () => {}, {
      WebSocketImpl: FakeWebSocket as never,
      backoffBaseMs: 100,
      backoffMaxMs: 1000,
    });
    const first = FakeWebSocket.instances[0];
    first.doOpen();
    await vi.advanceTimersByTimeAsync(PING_INTERVAL_MS);
    expect(first.sent).toContain(JSON.stringify({ frame: "ping" }));

    await vi.advanceTimersByTimeAsync(PING_INTERVAL_MS);
    expect(first.closed).toBe(true);

    await vi.advanceTimersByTimeAsync(150);
    expect(FakeWebSocket.instances).toHaveLength(2);
    const second = FakeWebSocket.instances[1];
    second.doOpen();
    await vi.advanceTimersByTimeAsync(PING_INTERVAL_MS);
    expect(second.sent).toContain(JSON.stringify({ frame: "ping" }));
    channel.close();
  });

  it("onConnectionState and restore;lastConnectionState state", () => {
    const server = makeServer({ type: "none" });
    const states: string[] = [];
    const unsubscribe = onConnectionState(server.id, (state) => states.push(state));
    expect(lastConnectionState(server.id)).toBeNull();

    const channel = subscribeSession(server, "cs_x", () => {}, { WebSocketImpl: FakeWebSocket as never });
    const ws = FakeWebSocket.instances[0];
    ws.doOpen();
    expect(states).toEqual(["connecting", "open"]);
    ws.doClose();
    expect(states).toEqual(["connecting", "open", "closed"]);
    expect(lastConnectionState(server.id)).toBe("closed");

    unsubscribe();

    expect(lastConnectionState(server.id)).toBe("closed");
    channel.close();
  });

  it("same server of multiple state broadcast ()", () => {
    const server = makeServer({ type: "none" });
    const firstStates: string[] = [];
    const secondStates: string[] = [];
    const unsubscribeFirst = onConnectionState(server.id, (state) => firstStates.push(state));
    const unsubscribeSecond = onConnectionState(server.id, (state) => secondStates.push(state));

    const channel = subscribeSession(server, "cs_x", () => {}, { WebSocketImpl: FakeWebSocket as never });
    FakeWebSocket.instances[0].doOpen();
    FakeWebSocket.instances[0].doClose();
    expect(firstStates).toEqual(["connecting", "open", "closed"]);
    expect(secondStates).toEqual(["connecting", "open", "closed"]);

    unsubscribeFirst();
    unsubscribeSecond();
    channel.close();
  });
});

describe("(2026-11-03 user panel lose)", () => {
  it("resyncQueueForSession: diff, structure change send later snapshot frame", async () => {
    let queueCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string) => {
        let body: unknown = { items: [], total: 0 };
        if (url.includes("/queue")) {
          queueCalls += 1;
          body = {
            items:
              queueCalls >= 3
                ? [
                    {
                      queue_id: "qu_1",
                      session_id: "cs_x",
                      created_at: "2026-11-03T00:00:00Z",
                      provider: "opencode",
                      agent: null,
                      thought_level: null,
                      model: null,
                      workdir: "/repo",
                      prompt: [{ type: "text", text: "queued item" }],
                      conductor_template: null,
                      preferred: false,
                    },
                  ]
                : [],
            total: queueCalls >= 3 ? 1 : 0,
          };
        }
        return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
      }),
    );
    const server = makeServer({ type: "none" });
    const received: ClientFrame[] = [];
    const channel = subscribeSession(server, "cs_x", (frame) => received.push(frame), {
      WebSocketImpl: FakeWebSocket as never,
    });
    const ws = FakeWebSocket.instances.at(-1)!;
    ws.doOpen();

    await new Promise((resolve) => setTimeout(resolve, 200));
    const baselineCalls = queueCalls;

    resyncQueueForSession(server.id, "cs_x");
    await vi.waitFor(() => {
      const snapshots = received.filter((frame) => frame.frame === "queue" && frame.action === "snapshot");
      const queueIds = [...new Set(snapshots.flatMap((frame) => (frame as { items?: { queue_id: string }[] }).items?.map((item) => item.queue_id)))];
      expect(queueIds).toEqual(["qu_1"]);
    });

    resyncQueueForSession(server.id, "cs_x");
    await vi.waitFor(() => expect(queueCalls).toBeGreaterThan(baselineCalls + 1));
    const snapshotsAfter = received.filter((frame) => frame.frame === "queue" && frame.action === "snapshot");
    const idsAfter = [...new Set(snapshotsAfter.flatMap((frame) => (frame as { items?: { queue_id: string }[] }).items?.map((item) => item.queue_id)))];
    expect(idsAfter).toEqual(["qu_1"]);
    channel.close();
  });

  it("syncSession:turn failure (queue and turn)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string) => {
        if (url.includes("/turns")) {
          return Promise.resolve(new Response(JSON.stringify({ detail: "boom" }), { status: 500 }));
        }
        const body = url.includes("/queue")
          ? {
              items: [
                {
                  queue_id: "qu_9",
                  session_id: "cs_x",
                  created_at: "2026-11-03T00:00:00Z",
                  provider: "opencode",
                  agent: null,
                  thought_level: null,
                  model: null,
                  workdir: "/repo",
                  prompt: [{ type: "text", text: "queued item" }],
                  conductor_template: null,
                  preferred: false,
                },
              ],
              total: 1,
            }
          : { items: [], total: 0 };
        return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
      }),
    );
    const server = makeServer({ type: "none" });
    const received: ClientFrame[] = [];
    const channel = subscribeSession(server, "cs_x", (frame) => received.push(frame), {
      WebSocketImpl: FakeWebSocket as never,
    });
    const ws = FakeWebSocket.instances.at(-1)!;
    ws.doOpen();
    await vi.waitFor(() => {
      const snapshots = received.filter((frame) => frame.frame === "queue" && frame.action === "snapshot");
      const queueIds = [...new Set(snapshots.flatMap((frame) => (frame as { items?: { queue_id: string }[] }).items?.map((item) => item.queue_id)))];
      expect(queueIds).toEqual(["qu_9"]);
    });
    channel.close();
  });

  it("terminal state turn run snapshot during of turn run events replay", async () => {
    const urls: string[] = [];
    const completedTurn = {
      turn_id: "tn_done",
      session_id: "cs_x",
      status: "completed",
      created_at: "2026-11-04T09:00:00Z",
    };
    const runningTurn = {
      turn_id: "tn_live",
      session_id: "cs_x",
      status: "running",
      created_at: "2026-11-04T10:00:00Z",
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string) => {
        urls.push(url);
        if (url.includes("/snapshot")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                tool_calls: [
                  {
                    tool_call_id: "call_1",
                    title: "Bash",
                    status: "completed",
                    started_at: "2026-11-04T09:00:05.000Z",
                    ended_at: "2026-11-04T09:00:09.000Z",
                    job_id: "jb_1",
                    step_id: "_main",
                    subagent: null,
                  },
                ],
                usage: [{ ts: "2026-11-04T09:00:10Z", used: 24122, size: 1000000, cost: null }],
                human_requests: [],
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes("tn_done") && url.includes("/chunks")) {
          return Promise.resolve(new Response(JSON.stringify({
            items: [{
              seq: 1,
              event_id: "ev_done_chunk",
              turn_id: "tn_done",
              session_id: "cs_x",
              event: "message_chunk",
              ts: "2026-11-04T09:00:08Z",
              job_id: "jb_1",
              payload: {
                event: "message_chunk",
                event_id: "ev_done_chunk",
                ts: "2026-11-04T09:00:08Z",
                data: { message_id: "m_done", role: "assistant", content: { type: "text", text: "done" } },
              },
            }],
            identities: [
              { message_id: "m_older", role: "assistant", subagent: null, job_id: "jb_1" },
              { message_id: "m_done", role: "assistant", subagent: null, job_id: "jb_1" },
            ],
          }), { status: 200 }));
        }
        if (url.includes("/events")) {
          return Promise.resolve(new Response(JSON.stringify({ items: [] }), { status: 200 }));
        }
        if (url.includes("/messages") || url.includes("/jobs")) {
          return Promise.resolve(new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 }));
        }
        if (url.includes("/turns")) {

          return Promise.resolve(
            new Response(JSON.stringify({ items: [completedTurn], total: 1 }), { status: 200 }),
          );
        }
        return Promise.resolve(new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 }));
      }),
    );
    const server = makeServer({ type: "none" });
    const received: ClientFrame[] = [];
    const channel = subscribeSession(
      server,
      "cs_x",
      (frame) => received.push(frame),
      { WebSocketImpl: FakeWebSocket as never },
      (frames) => received.push(...frames),
    );
    const ws = FakeWebSocket.instances.at(-1)!;
    ws.doOpen();
    // A terminal turn loads structured state from the snapshot and recent real chunks from the chunks endpoint.
    await vi.waitFor(() => {
      expect(urls.some((url) => url.includes("tn_done") && url.includes("/snapshot"))).toBe(true);
    });
    await vi.waitFor(() => {
      expect(urls.some((url) => url.includes("tn_done") && url.includes("/chunks"))).toBe(true);
    });

    await vi.waitFor(() => {
      const toolFrames = received.filter(
        (frame) =>
          frame.frame === "event" &&
          (frame as unknown as { event: { event?: string } }).event.event === "tool_call",
      );
      expect(toolFrames.length).toBeGreaterThanOrEqual(1);
      expect(
        (toolFrames[0] as unknown as { event: { data: { started_at: string } } }).event.data
          .started_at,
      ).toBe("2026-11-04T09:00:05.000Z");
    });
    expect(
      received.some(
        (frame) =>
          frame.frame === "event" &&
          (frame as unknown as { event: { event?: string } }).event.event === "usage",
      ),
    ).toBe(true);
    expect(received).toContainEqual({
      frame: "chunk_history",
      session_id: "cs_x",
      turn_id: "tn_done",
      identities: [
        { message_id: "m_older", role: "assistant", subagent: null, job_id: "jb_1" },
        { message_id: "m_done", role: "assistant", subagent: null, job_id: "jb_1" },
      ],
    });
    expect(
      received.some(
        (frame) =>
          frame.frame === "event" &&
          (frame as unknown as { event: { event?: string } }).event.event === "message_chunk",
      ),
    ).toBe(true);


    ensureTurnHistoryFor(server.id, "cs_x", runningTurn as never);
    await vi.waitFor(() => {
      expect(urls.some((url) => url.includes("tn_live") && url.includes("/events"))).toBe(true);
    });
    await vi.waitFor(() => {
      expect(urls.some((url) => url.includes("tn_live") && url.includes("/chunks"))).toBe(true);
    });
    expect(urls.some((url) => url.includes("tn_live") && url.includes("/snapshot"))).toBe(false);
    channel.close();
  });

  it("old podium without snapshot endpoint (404)→ fall back events", async () => {
    const completedTurn = {
      turn_id: "tn_old",
      session_id: "cs_x",
      status: "completed",
      created_at: "2026-11-04T09:00:00Z",
    };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string) => {
        if (url.includes("/snapshot")) {
          return Promise.resolve(new Response(JSON.stringify({ error: { code: "not_found" } }), { status: 404 }));
        }
        if (url.includes("/events")) {
          return Promise.resolve(
            new Response(
              JSON.stringify({
                items: [
                  {
                    seq: 1,
                    event_id: "ev_1",
                    turn_id: "tn_old",
                    session_id: "cs_x",
                    event: "tool_call",
                    ts: "2026-11-04T09:00:05Z",
                    job_id: null,
                    step_id: null,
                    payload: { frame: "event", protocol: 1, event: "tool_call", event_id: "ev_1", ts: "2026-11-04T09:00:05Z", session_id: "cs_x", provider: "fake", subagent: null, cmd_id: null, data: { tool_call_id: "call_9", status: "completed" } },
                  },
                ],
              }),
              { status: 200 },
            ),
          );
        }
        if (url.includes("/messages") || url.includes("/jobs")) {
          return Promise.resolve(new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 }));
        }
        if (url.includes("/turns")) {
          return Promise.resolve(
            new Response(JSON.stringify({ items: [completedTurn], total: 1 }), { status: 200 }),
          );
        }
        return Promise.resolve(new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 }));
      }),
    );
    const server = makeServer({ type: "none" });
    const received: ClientFrame[] = [];
    const channel = subscribeSession(
      server,
      "cs_x",
      (frame) => received.push(frame),
      { WebSocketImpl: FakeWebSocket as never },
      (frames) => received.push(...frames),
    );
    const ws = FakeWebSocket.instances.at(-1)!;
    ws.doOpen();

    await vi.waitFor(() => {
      expect(
        received.some(
          (frame) =>
            frame.frame === "event" &&
            (frame as unknown as { event: { data?: { tool_call_id?: string } } }).event.data
              ?.tool_call_id === "call_9",
        ),
      ).toBe(true);
    });
    channel.close();
  });
});

describe("server-level session list synchronization", () => {
  function parseSent(ws: FakeWebSocket): unknown[] {
    return ws.sent.map((data) => JSON.parse(data) as unknown);
  }

  it("Basic server return empty unsubscribe (list 15s)", () => {
    const server = makeServer({ type: "basic", username: "u", password: "p" });
    const unsubscribe = subscribeServerEvents(server, () => {}, () => {});
    expect(FakeWebSocket.instances).toHaveLength(0);
    expect(() => unsubscribe()).not.toThrow();
  });

  it("subscribe after send subscribe {scope:\"server\"}, new (skip session route)", () => {
    const server = makeServer({ type: "none" });
    const received: ServerListFrame[] = [];
    const unsubscribe = subscribeServerEvents(server, (frame) => received.push(frame), () => {}, {
      WebSocketImpl: FakeWebSocket as never,
    });
    const ws = FakeWebSocket.instances[0];
    ws.doOpen();
    expect(parseSent(ws)).toContainEqual({ frame: "subscribe", scope: "server" });

    ws.receive({ frame: "sub_ack", sub_id: "sub_s1", scope: { server: true } });
    ws.receive({ frame: "sessions_changed", action: "created", session_id: "cs_new" });
    ws.receive({
      frame: "opened_sessions_changed",
      action: "registered",
      session_id: "cs_new",
      opened_at: "2026-11-08T03:00:00.000Z",
    });
    expect(received).toEqual([
      { frame: "sessions_changed", action: "created", session_id: "cs_new" },
      {
        frame: "opened_sessions_changed",
        action: "registered",
        session_id: "cs_new",
        opened_at: "2026-11-08T03:00:00.000Z",
      },
    ]);
    unsubscribe();
  });

  it("unsubscribe send unsubscribe(with sub_id); without session", () => {
    const server = makeServer({ type: "none" });
    const options = { WebSocketImpl: FakeWebSocket as never };
    const first = subscribeServerEvents(server, () => {}, () => {}, options);
    const second = subscribeServerEvents(server, () => {}, () => {}, options);
    const ws = FakeWebSocket.instances[0];
    ws.doOpen();
    ws.receive({ frame: "sub_ack", sub_id: "sub_s1", scope: { server: true } });
    expect(FakeWebSocket.instances).toHaveLength(1);

    first();
    expect(ws.closed).toBe(false);
    second();

    expect(parseSent(ws).filter((frame) => (frame as { frame: string }).frame === "unsubscribe")).toHaveLength(1);
    expect(ws.closed).toBe(true);
    expect(connectionCount()).toBe(0);
  });

  it("server session after close", () => {
    const server = makeServer({ type: "none" });
    const options = { WebSocketImpl: FakeWebSocket as never };
    const channel = subscribeSession(server, "cs_x", () => {}, options);
    const unsubscribe = subscribeServerEvents(server, () => {}, () => {}, options);
    const ws = FakeWebSocket.instances[0];
    ws.doOpen();
    channel.close();

    expect(ws.closed).toBe(false);
    expect(connectionCount()).toBe(1);
    unsubscribe();
    expect(ws.closed).toBe(true);
  });

  it("reconnect after resend server subscribe;onReconnected only restore when", async () => {
    vi.useFakeTimers();
    const server = makeServer({ type: "none" });
    const reconnected: number[] = [];
    const unsubscribe = subscribeServerEvents(server, () => {}, () => reconnected.push(1), {
      WebSocketImpl: FakeWebSocket as never,
      backoffBaseMs: 100,
      backoffMaxMs: 1000,
    });
    const first = FakeWebSocket.instances[0];
    first.doOpen();
    first.doClose();

    await vi.advanceTimersByTimeAsync(150);
    const second = FakeWebSocket.instances[1];
    second.doOpen();
    expect(parseSent(second)).toContainEqual({ frame: "subscribe", scope: "server" });
    expect(reconnected).toHaveLength(1);
    unsubscribe();
  });
});
