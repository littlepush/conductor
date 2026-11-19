// Basic 轮询降级通道的 vitest：3 秒间隔轮询、快照变化才发帧、写后即拉（kick）、
// queue 快照出队配对（消失的队列项 + 新 turn → dequeue 帧）。

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ServerEntry } from "../api/types";
import type { ClientFrame } from "./frames";
import { POLL_INTERVAL_MS, PollChannel } from "./polling";

/** 可编程的服务端状态：按 URL 路由返回，测试里改数据再推进定时器。 */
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
  it("轮询间隔常量 3 秒（§3.3-④）", () => {
    expect(POLL_INTERVAL_MS).toBe(3000);
  });

  it("首轮拉取：turn 与 queue 快照合成帧", async () => {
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

  it("快照无变化不发帧（3 秒后只有有新数据才推）", async () => {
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

  it("turn 状态变化发新 turn 帧；新消息按 id 去重", async () => {
    state.turns = [turn("tn_1", "running")];
    state.turnTotal = 1;
    state.messages = [{ id: 1, turn_id: "tn_1", message_id: "m1" }];
    state.messageTotal = 1;
    const received: ClientFrame[] = [];
    const channel = new PollChannel(SERVER, "cs_x", (frame) => received.push(frame), { intervalMs: 1000 });
    channel.start();
    await vi.advanceTimersByTimeAsync(0);

    // 推进服务端状态：turn 完成 + 又来一条消息
    state.turns = [turn("tn_1", "completed")];
    state.messages = [
      { id: 1, turn_id: "tn_1", message_id: "m1" },
      { id: 2, turn_id: "tn_1", message_id: "m2" },
    ];
    state.messageTotal = 2;
    await vi.advanceTimersByTimeAsync(1000);

    const turns = received.filter((frame) => frame.frame === "turn");
    expect(turns.length).toBe(2); // running 快照 + completed 快照
    const messages = received.filter((frame) => frame.frame === "message");
    expect(messages.length).toBe(2); // m1 + m2，m1 不重复
    channel.close();
  });

  it("kick() 写操作后立即拉取，不等下一个间隔", async () => {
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

  it("出队配对：队列项消失 + 出现新 turn → dequeue 帧带 turn_id", async () => {
    state.turns = [turn("tn_1", "completed")];
    state.turnTotal = 1;
    state.queue = [queueItem("qu_1")];
    const received: ClientFrame[] = [];
    const channel = new PollChannel(SERVER, "cs_x", (frame) => received.push(frame), { intervalMs: 1000 });
    channel.start();
    await vi.advanceTimersByTimeAsync(0);
    received.length = 0;

    // 服务端：队列出队产生新 turn
    state.queue = [];
    state.turns = [turn("tn_1", "completed"), turn("tn_2", "pending", "2026-10-28T00:01:00.000Z")];
    state.turnTotal = 2;
    await vi.advanceTimersByTimeAsync(1000);

    const dequeue = received.find((frame) => frame.frame === "queue" && frame.action === "dequeue");
    expect(dequeue).toBeDefined();
    expect(dequeue?.frame === "queue" && dequeue.turn_id).toBe("tn_2");
    // 结构变化同时有一帧整体替换（顺序权威），dequeue 保留映射
    expect(received.some((frame) => frame.frame === "queue" && frame.action === "snapshot")).toBe(true);
    channel.close();
  });

  it("队列项消失但没有新 turn → snapshot 帧整体替换（无 dequeue 映射）", async () => {
    state.turns = [turn("tn_1", "completed")];
    state.turnTotal = 1;
    state.queue = [queueItem("qu_1")];
    const received: ClientFrame[] = [];
    const channel = new PollChannel(SERVER, "cs_x", (frame) => received.push(frame), { intervalMs: 1000 });
    channel.start();
    await vi.advanceTimersByTimeAsync(0);
    received.length = 0;

    state.queue = []; // 用户撤销，无新 turn
    await vi.advanceTimersByTimeAsync(1000);
    const snapshot = received.find((frame) => frame.frame === "queue" && frame.action === "snapshot");
    expect(snapshot?.frame === "queue" && snapshot.items).toEqual([]);
    expect(received.some((frame) => frame.frame === "queue" && frame.action === "dequeue")).toBe(false);
    channel.close();
  });
});
