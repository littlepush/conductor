


import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ServerEntry } from "../api/types";
import type { ClientFrame } from "./frames";
import { POLL_INTERVAL_MS, PollChannel } from "./polling";


interface FakeState {
  turns: unknown[];
  turnTotal: number;
  jobs: unknown[];
  messages: unknown[];
  messageTotal: number;
  queue: unknown[];
}

function makeState(): FakeState {
  return { turns: [], turnTotal: 0, jobs: [], messages: [], messageTotal: 0, queue: [] };
}

function turn(turnId: string, status: string, createdAt = "2026-10-28T00:00:00.000Z"): Record<string, unknown> {
  return { turn_id: turnId, session_id: "cs_x", status, created_at: createdAt };
}

function queueItem(queueId: string): Record<string, unknown> {
  return {
    queue_id: queueId,
    session_id: "cs_x",
    created_at: "2026-10-28T00:00:00.000Z",
    provider: "opencode",
    agent: null,
    thought_level: null,
    workdir: "/repo",
    prompt: [{ type: "text", text: "hi" }],
    conductor_template: null,
    preferred: false,
  };
}

let state: FakeState;

function stubFetch(): void {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockImplementation((url: string) => {
      let body: unknown;
      if (url.includes("/queue")) {
        body = { items: state.queue, total: state.queue.length };
      } else if (url.includes("/jobs")) {
        body = { items: state.jobs, total: state.jobs.length };
      } else if (url.includes("/messages")) {
        body = { items: state.messages, total: state.messageTotal };
      } else if (url.includes("/turns")) {
        body = { items: state.turns, total: state.turnTotal };
      } else {
        body = { items: [], total: 0 };
      }
      return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
    }),
  );
}

const SERVER: ServerEntry = {
  id: "srv_poll",
  name: "P",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "basic", username: "u", password: "p" },
  createdAt: "2026-10-28T00:00:00.000Z",
};

beforeEach(() => {
  state = makeState();
  stubFetch();
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("PollChannel", () => {
  it("3 seconds (§3.3-④)", () => {
    expect(POLL_INTERVAL_MS).toBe(3000);
  });

  it("combines the initial turn history and queue snapshot into frames", async () => {
    state.turns = [turn("tn_1", "running")];
    state.turnTotal = 1;
    state.queue = [queueItem("qu_1")];
    const received: ClientFrame[] = [];
    const channel = new PollChannel(SERVER, "cs_x", (frame) => received.push(frame), { intervalMs: 1000 });
    channel.start();
    await vi.advanceTimersByTimeAsync(0);

    expect(received.some((frame) => frame.frame === "turn" && frame.turn_id === "tn_1")).toBe(true);
    const snapshot = received.find((frame) => frame.frame === "queue" && frame.action === "snapshot");
    expect(snapshot?.frame === "queue" && snapshot.items?.map((item) => item.queue_id)).toEqual(["qu_1"]);

    channel.close();
  });

  it("snapshot without change (3 seconds after only with with new)", async () => {
    state.turns = [turn("tn_1", "running")];
    state.turnTotal = 1;
    const received: ClientFrame[] = [];
    const channel = new PollChannel(SERVER, "cs_x", (frame) => received.push(frame), { intervalMs: 1000 });
    channel.start();
    await vi.advanceTimersByTimeAsync(0);
    const afterFirst = received.length;

    await vi.advanceTimersByTimeAsync(3000);
    expect(received.length).toBe(afterFirst);
    channel.close();
  });

  it("running turn emits a new job frame when saved execution data becomes ready", async () => {
    state.turns = [turn("tn_1", "running")];
    state.turnTotal = 1;
    state.jobs = [{
      job_id: "jb_1",
      turn_id: "tn_1",
      session_id: "cs_x",
      status: "completed",
      execution_data_ready: false,
    }];
    const received: ClientFrame[] = [];
    const channel = new PollChannel(SERVER, "cs_x", (frame) => received.push(frame), { intervalMs: 1000 });
    channel.start();
    await vi.advanceTimersByTimeAsync(0);
    received.length = 0;

    state.jobs = [{ ...state.jobs[0] as Record<string, unknown>, execution_data_ready: true }];
    await vi.advanceTimersByTimeAsync(1000);

    const readyJobs = received.filter(
      (frame) => frame.frame === "job" && frame.job.execution_data_ready === true,
    );
    expect(readyJobs).toHaveLength(1);
    channel.close();
  });

  it("turn state change send new turn frame; new message follow id deduplicate", async () => {
    state.turns = [turn("tn_1", "running")];
    state.turnTotal = 1;
    state.messages = [{ id: 1, turn_id: "tn_1", message_id: "m1" }];
    state.messageTotal = 1;
    const received: ClientFrame[] = [];
    const channel = new PollChannel(SERVER, "cs_x", (frame) => received.push(frame), { intervalMs: 1000 });
    channel.start();
    await vi.advanceTimersByTimeAsync(0);


    state.turns = [turn("tn_1", "completed")];
    state.messages = [
      { id: 1, turn_id: "tn_1", message_id: "m1" },
      { id: 2, turn_id: "tn_1", message_id: "m2" },
    ];
    state.messageTotal = 2;
    await vi.advanceTimersByTimeAsync(1000);

    const turns = received.filter((frame) => frame.frame === "turn");
    expect(turns.length).toBe(2);
    const messages = received.filter((frame) => frame.frame === "message");
    expect(messages.length).toBe(2);
    channel.close();
  });

  it("kick() after under", async () => {
    state.turns = [turn("tn_1", "running")];
    state.turnTotal = 1;
    const received: ClientFrame[] = [];
    const channel = new PollChannel(SERVER, "cs_x", (frame) => received.push(frame), { intervalMs: 60_000 });
    channel.start();
    await vi.advanceTimersByTimeAsync(0);
    const afterFirst = received.length;

    state.turns = [turn("tn_1", "completed")];
    channel.kick();
    await vi.advanceTimersByTimeAsync(0);
    expect(received.length).toBeGreaterThan(afterFirst);
    channel.close();
  });

  it("+ appear new turn → dequeue turn_id", async () => {
    state.turns = [turn("tn_1", "completed")];
    state.turnTotal = 1;
    state.queue = [queueItem("qu_1")];
    const received: ClientFrame[] = [];
    const channel = new PollChannel(SERVER, "cs_x", (frame) => received.push(frame), { intervalMs: 1000 });
    channel.start();
    await vi.advanceTimersByTimeAsync(0);
    received.length = 0;


    state.queue = [];
    state.turns = [turn("tn_1", "completed"), turn("tn_2", "pending", "2026-10-28T00:01:00.000Z")];
    state.turnTotal = 2;
    await vi.advanceTimersByTimeAsync(1000);

    const dequeue = received.find((frame) => frame.frame === "queue" && frame.action === "dequeue");
    expect(dequeue).toBeDefined();
    expect(dequeue?.frame === "queue" && dequeue.turn_id).toBe("tn_2");

    expect(received.some((frame) => frame.frame === "queue" && frame.action === "snapshot")).toBe(true);
    channel.close();
  });

  it("with new turn → snapshot replace (without dequeue)", async () => {
    state.turns = [turn("tn_1", "completed")];
    state.turnTotal = 1;
    state.queue = [queueItem("qu_1")];
    const received: ClientFrame[] = [];
    const channel = new PollChannel(SERVER, "cs_x", (frame) => received.push(frame), { intervalMs: 1000 });
    channel.start();
    await vi.advanceTimersByTimeAsync(0);
    received.length = 0;

    state.queue = [];
    await vi.advanceTimersByTimeAsync(1000);
    const snapshot = received.find((frame) => frame.frame === "queue" && frame.action === "snapshot");
    expect(snapshot?.frame === "queue" && snapshot.items).toEqual([]);
    expect(received.some((frame) => frame.frame === "queue" && frame.action === "dequeue")).toBe(false);
    channel.close();
  });
});
