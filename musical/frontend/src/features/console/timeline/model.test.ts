



import { describe, expect, it } from "vitest";

import type { Artifact, Job, MessageItem, QueueItem, ToolCall, Turn } from "../../../lib/api/types";
import type { BatonEvent, ClientFrame } from "../../../lib/ws/frames";
import {
  applyFrame,
  assemble,
  assembleSegments,
  drawerTitle,
  executionRow,
  buildTranscript,
  declaredWaitView,
  emptyTimeline,
  fileRows,
  finalResponseRedundant,
  foldInfo,
  humanRequestOutcome,
  humanRequestResolvedAt,
  latestActiveTurn,
  liveKey,
  relativizePath,
  seedTurn,
  sessionFileRows,
  setJobs,
  setQueue,
  stepProgress,
  toolUsageFor,
  type HumanRequestRecord,
  type SessionTimeline,
  type TimelineNode,
  type TurnTimeline,
} from "./model";

let seq = 0;
function makeTurn(overrides: Partial<Turn> = {}): Turn {
  seq += 1;
  return {
    turn_id: `tn_${seq}`,
    session_id: "cs_1",
    provider: "opencode",
    agent: null,
    thought_level: null,
    model: null,
    workdir: "/repo",
    status: "running",
    stop_reason: null,
    exit_code: null,
    baton_instance: null,
    baton_version: null,
    agent_session_id: null,
    error_code: null,
    error_message: null,
    created_at: `2026-10-25T14:0${seq % 10}:00`,
    started_at: null,
    finished_at: null,
    duration_ms: null,
    usage: null,
    prompt_summary: null,
    open_tool_calls: null,
    mode: "",
    template_name: null,
    template_version: null,
    response: null,
    resumed_from: null,
    wait_kind: null,
    waiting_request: null,
    steps_total: 1,
    ...overrides,
  };
}

function makeJob(overrides: Partial<Job> = {}): Job {
  seq += 1;
  return {
    job_id: `jb_${seq}`,
    turn_id: "tn_x",
    session_id: "cs_1",
    kind: "step",
    step_id: "step_a",
    iteration: 1,
    seq: seq,
    provider: "opencode",
    agent: "archer",
    conversation: null,
    status: "completed",
    exit_code: 0,
    error_code: null,
    error_message: null,
    output: null,
    usage: null,
    format_retry_count: null,
    duration_ms: 38200,
    started_at: "2026-10-25T14:00:00",
    finished_at: "2026-10-25T14:00:38",
    created_at: "2026-10-25T14:00:00",
    wait_kind: null,
    waiting_request: null,
  inputs: null,
    attempt_no: null,
    previous_job_id: null,
    ...overrides,
  };
}

function makeMessage(overrides: Partial<MessageItem> = {}): MessageItem {
  seq += 1;
  return {
    id: seq,
    turn_id: "tn_x",
    session_id: "cs_1",
    message_id: `m_${seq}`,
    role: "assistant",
    subagent: null,
    origin: "agent",
    content: [],
    text: "hello",
    synthetic_message_id: false,
    started_at: "2026-10-25T14:00:10",
    ended_at: "2026-10-25T14:00:12",
    ...overrides,
  };
}

function makeEntry(turn: Turn, overrides: Partial<TurnTimeline> = {}): TurnTimeline {
  return {
    turn,
    jobs: [],
    messages: [],
    toolCalls: [],
    live: {},
    humanRequestId: null,
    humanRequests: [],
    usage: [],
    artifacts: null,
    transitions: null,
    collapsed: false,
    ...overrides,
  };
}

function makeArtifact(overrides: Partial<Artifact> = {}): Artifact {
  seq += 1;
  return {
    turn_id: "tn_x",
    session_id: "cs_1",
    name: `artifact_${seq}`,
    job_id: "jb_x",
    formatted: false,
    format: null,
    update_mode: "overwrite",
    consume: "always",
    content: "blue wave lake cloud content",
    created_at: "2026-10-25T14:00:30",
    ...overrides,
  };
}

function makeRequest(overrides: Partial<HumanRequestRecord> = {}): HumanRequestRecord {
  return {
    requestId: `rq_${seq}`,
    kind: "question",
    title: "please confirm database type",
    description: "PostgreSQL or MySQL?",
    options: ["PostgreSQL", "MySQL"],
    ts: "2026-10-25T14:00:20",
    subagent: null,
    jobId: "jb_x",
    closedAt: null,
    ...overrides,
  };
}

function envelope(event: string, data: Record<string, unknown>, ts = "2026-10-25T14:00:05.000Z"): BatonEvent {
  return {
    frame: "event",
    protocol: 1,
    event,
    event_id: `ev_${Math.random()}`,
    ts,
    baton_instance: "baton@host/x",
    session_id: "cs_1",
    agent_session_id: "sess",
    provider: "opencode",
    subagent: null,
    cmd_id: null,
    data,
  };
}

describe("applyFrame:turn follow turn_id upsert", () => {
  it("duplicate turn frame only update snapshot", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "running" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    state = applyFrame(state, { frame: "turn", turn_id: "tn_1", turn: { ...turn, status: "completed" } });
    expect(state.order).toEqual(["tn_1"]);
    expect(state.turns.tn_1.turn.status).toBe("completed");
  });

  it("turn follow created_at sort (when old)", () => {
    const older = makeTurn({ turn_id: "tn_old", created_at: "2026-10-25T14:00:00" });
    const newer = makeTurn({ turn_id: "tn_new", created_at: "2026-10-25T15:00:00" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_new", turn: newer });
    state = applyFrame(state, { frame: "turn", turn_id: "tn_old", turn: older });
    expect(state.order).toEqual(["tn_old", "tn_new"]);
  });

  it("new turn turn(G21: all default expand, collapse only)", () => {
    const first = makeTurn({ turn_id: "tn_1", status: "completed" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn: first });
    state = applyFrame(state, { frame: "turn", turn_id: "tn_2", turn: makeTurn({ turn_id: "tn_2" }) });
    expect(state.turns.tn_1.collapsed).toBe(false);
    expect(state.turns.tn_2.collapsed).toBe(false);
  });
});

describe("applyFrame:session_title", () => {
  it("exclude when (unchanged return state, without new)", () => {
    const turn = makeTurn({ turn_id: "tn_1" });
    const state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    const next = applyFrame(state, {
      frame: "session_title",
      session_id: "cs_1",
      title: "fix login timeout when",
      source: "generated",
    });
    expect(next).toBe(state);
    expect(next.order).toEqual(["tn_1"]);
  });
});

describe("applyFrame:job / message upsert", () => {
  it("job job_id update seq sort", () => {
    const turn = makeTurn({ turn_id: "tn_1" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    const j1 = makeJob({ job_id: "jb_1", turn_id: "tn_1", seq: 2 });
    const j2 = makeJob({ job_id: "jb_2", turn_id: "tn_1", seq: 1 });
    state = applyFrame(state, { frame: "job", turn_id: "tn_1", job: j1 });
    state = applyFrame(state, { frame: "job", turn_id: "tn_1", job: j2 });
    state = applyFrame(state, { frame: "job", turn_id: "tn_1", job: { ...j2, status: "failed" } });
    expect(state.turns.tn_1.jobs.map((j) => j.job_id)).toEqual(["jb_2", "jb_1"]);
    expect(state.turns.tn_1.jobs[0].status).toBe("failed");
  });

  it("message message id upsert, complete after message_id", () => {
    const turn = makeTurn({ turn_id: "tn_1" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_1",
      event: envelope("message_chunk", {
        message_id: "m_live",
        role: "reasoning",
        content: { type: "text", text: "want" },
      }),
    });
    expect(state.turns.tn_1.live[liveKey("m_live", "reasoning", null)].text).toBe("want");
    const closed = makeMessage({ turn_id: "tn_1", message_id: "m_live", id: 7, role: "reasoning", text: "finished reasoning" });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closed });
    expect(state.turns.tn_1.live[liveKey("m_live", "reasoning", null)]).toBeUndefined();
    expect(state.turns.tn_1.messages.map((m) => m.id)).toEqual([7]);
  });

  it("only the current completed message when record", () => {
    const turn = makeTurn({ turn_id: "tn_1" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    const history = makeMessage({ turn_id: "tn_1", id: 7 });
    const live = makeMessage({ turn_id: "tn_1", id: 8 });

    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: history });
    state = applyFrame(
      state,
      { frame: "message", turn_id: "tn_1", message: live },
      { live: true },
    );

    expect(state.turns.tn_1.liveRecordIds).toEqual({ "message-8": true });
  });

  it("when terminal state turn final when record", () => {
    const running = makeTurn({ turn_id: "tn_1" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn: running });
    const completed = {
      ...running,
      status: "completed",
      response: "Final result without a message row",
      finished_at: "2026-10-25T14:00:12",
    };

    state = applyFrame(
      state,
      { frame: "turn", turn_id: "tn_1", turn: completed },
      { live: true },
    );

    expect(state.turns.tn_1.liveRecordIds).toEqual({ "final-tn_1": true });
  });

  it("job after turn of waiting turn above old of waiting_request (wood,2026-11-04 user)", () => {
    const waitingRequest = { kind: "question", title: "q", description: "d", options: ["a", "b"] };
    const waitingJob = makeJob({
      job_id: "jb_1",
      turn_id: "tn_1",
      status: "waiting_human",
      wait_kind: "agent_question",
      waiting_request: waitingRequest,
    });

    const turn = makeTurn({
      turn_id: "tn_1",
      status: "running",
      wait_kind: "agent_question",
      waiting_request: waitingRequest,
    });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    state = applyFrame(
      state,
      { frame: "job", turn_id: "tn_1", job: waitingJob },
      { waitObservationOrder: 10 },
    );
    expect(state.turns.tn_1.turn.waiting_request).toEqual(waitingRequest);
    expect(state.turns.tn_1.liveWaitJobUpdateOrder).toBe(10);
    expect(state.turns.tn_1.liveJobUpdateOrders?.jb_1).toBe(10);

    const resumed = { ...waitingJob, status: "running", wait_kind: null, waiting_request: null };
    state = applyFrame(
      state,
      { frame: "job", turn_id: "tn_1", job: resumed },
      { waitObservationOrder: 20 },
    );
    expect(state.turns.tn_1.turn.wait_kind).toBeNull();
    expect(state.turns.tn_1.turn.waiting_request).toBeNull();
    expect(state.turns.tn_1.liveWaitJobUpdateOrder).toBe(20);
    expect(state.turns.tn_1.liveJobUpdateOrders?.jb_1).toBe(20);

    const waiting2 = makeJob({ job_id: "jb_2", turn_id: "tn_1", status: "waiting_human", wait_kind: "agent_question" });
    state = applyFrame(state, { frame: "job", turn_id: "tn_1", job: waiting2 });
    expect(state.turns.tn_1.turn.wait_kind).toBe("agent_question");
    expect(state.turns.tn_1.turn.waiting_request).toBe(waiting2.waiting_request);
  });
});

describe("documented behavior", () => {
  const chunk = (eventId: string, text: string, messageId = "m_live"): ClientFrame => ({
    frame: "event",
    turn_id: "tn_1",
    job_id: "jb_visual",
    event: {
      ...envelope("message_chunk", {
        message_id: messageId,
        role: "assistant",
        content: { type: "text", text },
      }),
      event_id: eventId,
    },
  });
  const seedOpenTurn = () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "running" });
    return applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
  };

  it("same (message id + event id) text", () => {    let state = seedOpenTurn();
    state = applyFrame(state, chunk("ev_1", "hello"));
    state = applyFrame(state, chunk("ev_2", ", world"));
    expect(state.turns.tn_1.live[liveKey("m_live", "assistant", null)].text).toBe("hello, world");

    state = applyFrame(state, chunk("ev_1", "hello"));
    expect(state.turns.tn_1.live[liveKey("m_live", "assistant", null)].text).toBe("hello, world");

    state = applyFrame(state, chunk("ev_3", "!"));
    expect(state.turns.tn_1.live[liveKey("m_live", "assistant", null)].text).toBe("hello, world!");
    expect(state.turns.tn_1.visualChunks).toHaveLength(3);
    expect(state.turns.tn_1.visualChunks?.[2].jobId).toBe("jb_visual");
  });

  it("Visual output order preserve 512", () => {
    let state = seedOpenTurn();
    for (let index = 0; index < 520; index += 1) {
      state = applyFrame(state, chunk(`ev_${index}`, `${index}`));
    }
    expect(state.turns.tn_1.visualChunks).toHaveLength(512);
    expect(state.turns.tn_1.visualChunks?.[0].eventId).toBe("ev_8");
    expect(state.turns.tn_1.visualChunks?.[511].eventId).toBe("ev_519");
  });

  it("marks only active connection chunks for Visual animation", () => {
    let state = seedOpenTurn();
    state = applyFrame(state, chunk("ev_history", "history"));
    state = applyFrame(state, chunk("ev_live", "live"), { live: true });
    expect(state.turns.tn_1.visualChunks).toEqual([
      expect.objectContaining({ eventId: "ev_history", live: false }),
      expect.objectContaining({ eventId: "ev_live", live: true }),
    ]);
  });

  it("remembers message chunk history after old blocks leave the render list", () => {
    let state = seedOpenTurn();
    state = applyFrame(state, chunk("ev_old", "old"));
    for (let index = 0; index < 512; index += 1) {
      state = applyFrame(state, chunk(`ev_new_${index}`, "new", "m_new"));
    }
    expect(state.turns.tn_1.visualChunks).toHaveLength(512);
    expect(state.turns.tn_1.visualChunkHistory?.[
      JSON.stringify(["m_live", "assistant", null, "jb_visual"])
    ]).toBe(true);
  });

  it("stores message identities returned separately from the recent chunk list", () => {
    let state = seedOpenTurn();
    state = applyFrame(state, {
      frame: "chunk_history",
      session_id: "cs_1",
      turn_id: "tn_1",
      identities: [{
        message_id: "m_older",
        role: "assistant",
        subagent: null,
        job_id: "jb_visual",
      }],
    });
    expect(state.turns.tn_1.visualChunks).toEqual([]);
    expect(state.turns.tn_1.visualChunkHistory?.[
      JSON.stringify(["m_older", "assistant", null, "jb_visual"])
    ]).toBe(true);
  });

  it("terminal state message complete after chunk, only restore Visual live text", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    state = applyFrame(state, {
      frame: "message",
      turn_id: "tn_1",
      message: makeMessage({ turn_id: "tn_1", message_id: "m_live", role: "assistant", text: "done" }),
    });
    state = applyFrame(state, chunk("ev_terminal", "done"));
    expect(state.turns.tn_1.visualChunks).toEqual([
      expect.objectContaining({ eventId: "ev_terminal", messageId: "m_live", jobId: "jb_visual" }),
    ]);
    expect(state.turns.tn_1.live).toEqual({});
  });

  it("id different message when (message id + event id)", () => {
    let state = seedOpenTurn();
    state = applyFrame(state, chunk("ev_1", "A", "m_1"));
    state = applyFrame(state, chunk("ev_1", "B", "m_2"));
    expect(state.turns.tn_1.live[liveKey("m_1", "assistant", null)].text).toBe("A");
    expect(state.turns.tn_1.live[liveKey("m_2", "assistant", null)].text).toBe("B");
  });

  it("message complete after live delete (with)", () => {
    let state = seedOpenTurn();
    state = applyFrame(state, chunk("ev_1", "want"));
    const closed = makeMessage({ turn_id: "tn_1", message_id: "m_live", id: 7, role: "assistant", text: "finished reasoning" });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closed });
    expect(state.turns.tn_1.live[liveKey("m_live", "assistant", null)]).toBeUndefined();

    state = applyFrame(state, chunk("ev_1", "new turn"));
    expect(state.turns.tn_1.live[liveKey("m_live", "assistant", null)].text).toBe("new turn");
  });
});

describe("applyFrame:event(tool_call / human_request)", () => {
  it("tool_call (duplicate upsert)", () => {
    const turn = makeTurn({ turn_id: "tn_1" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    const frame = (status: string): ClientFrame => ({
      frame: "event",
      turn_id: "tn_1",
      event: envelope("tool_call", {
        tool_call_id: "tc_1",
        title: "Read src/main.py",
        name: "Read",
        action: "read_file",
        targets: ["/repo/src/main.py"],
        status,
      }),
    });
    state = applyFrame(state, frame("in_progress"));
    state = applyFrame(state, frame("completed"));
    expect(state.turns.tn_1.toolCalls).toHaveLength(1);
    expect(state.turns.tn_1.toolCalls[0].status).toBe("completed");
  });

  it("tool_call when started/ended when when (tooltip duration sun,2026-11-04 user)", () => {
    const turn = makeTurn({ turn_id: "tn_1" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    const frame = (status: string, ts: string): ClientFrame => ({
      frame: "event",
      turn_id: "tn_1",
      event: { ...envelope("tool_call", { tool_call_id: "tc_1", title: "Bash", status }), ts },
    });
    state = applyFrame(state, frame("pending", "2026-10-25T14:00:05.000Z"));
    state = applyFrame(state, frame("in_progress", "2026-10-25T14:00:06.000Z"));
    state = applyFrame(state, frame("completed", "2026-10-25T14:00:09.500Z"));
    const tool = state.turns.tn_1.toolCalls[0];

    expect(tool.started_at).toBe("2026-10-25T14:00:05.000Z");
    expect(tool.ended_at).toBe("2026-10-25T14:00:09.500Z");

    state = applyFrame(state, frame("completed", "2026-10-25T14:00:09.500Z"));
    expect(state.turns.tn_1.toolCalls[0].started_at).toBe("2026-10-25T14:00:05.000Z");
    expect(state.turns.tn_1.toolCalls[0].ended_at).toBe("2026-10-25T14:00:09.500Z");
  });

  it("tool_call when started/ended(provider give) ended", () => {
    const turn = makeTurn({ turn_id: "tn_1" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    const frame = (data: Record<string, unknown>, ts: string): ClientFrame => ({
      frame: "event",
      turn_id: "tn_1",
      event: { ...envelope("tool_call", { tool_call_id: "tc_9", title: "Edit", ...data }), ts },
    });
    state = applyFrame(
      state,
      frame({ status: "pending" }, "2026-10-25T14:00:05.000Z"),
    );

    expect(state.turns.tn_1.toolCalls[0].started_at).toBe("2026-10-25T14:00:05.000Z");
    expect(state.turns.tn_1.toolCalls[0].ended_at).toBeNull();

    state = applyFrame(
      state,
      frame(
        {
          status: "completed",
          started_at: "2026-10-25T14:00:05.100Z",
          ended_at: "2026-10-25T14:00:07.000Z",
        },
        "2026-10-25T14:00:07.200Z",
      ),
    );
    expect(state.turns.tn_1.toolCalls[0].started_at).toBe("2026-10-25T14:00:05.100Z");
    expect(state.turns.tn_1.toolCalls[0].ended_at).toBe("2026-10-25T14:00:07.000Z");
  });

  it("usage turn (event_id idempotent;)", () => {
    const turn = makeTurn({ turn_id: "tn_1" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    const frame = (eventId: string, used: number, ts: string): ClientFrame => ({
      frame: "event",
      turn_id: "tn_1",
      event: { ...envelope("usage", { used, size: 1000000, cost: null }, ts), event_id: eventId },
    });
    state = applyFrame(state, frame("ev_u1", 24122, "2026-10-25T14:00:05.000Z"));
    state = applyFrame(state, frame("ev_u2", 26415, "2026-10-25T14:00:09.000Z"));
    state = applyFrame(state, frame("ev_u1", 24122, "2026-10-25T14:00:05.000Z"));
    expect(state.turns.tn_1.usage).toHaveLength(2);
    expect(state.turns.tn_1.usage[0]).toMatchObject({ eventId: "ev_u1", used: 24122, size: 1000000 });
  });

  it("toolUsageFor: before used merge,delta change", () => {

    const usage = [
      { eventId: "u1", ts: "2026-10-25T14:00:05.000Z", used: 24122, size: 0, cost: null },
      { eventId: "u2", ts: "2026-10-25T14:00:05.010Z", used: 24122, size: 1000000, cost: null },
      { eventId: "u3", ts: "2026-10-25T14:00:12.000Z", used: 26415, size: 1000000, cost: null },
    ];

    expect(toolUsageFor(usage, { started_at: "2026-10-25T14:00:06.000Z" })).toEqual({
      used: 24122,
      stepDelta: null,
      cost: null,
    });

    expect(toolUsageFor(usage, { started_at: "2026-10-25T14:00:20.000Z" })).toEqual({
      used: 26415,
      stepDelta: 2293,
      cost: null,
    });

    expect(toolUsageFor(usage, { started_at: "2026-10-25T14:00:00.000Z" })).toBeNull();
    expect(toolUsageFor(usage, { started_at: null })).toBeNull();
    expect(toolUsageFor([], { started_at: "2026-10-25T14:00:06.000Z" })).toBeNull();
  });

  it("human_request request_id new non-terminal state turn", () => {
    const t1 = makeTurn({ turn_id: "tn_1", status: "completed", created_at: "2026-10-25T13:00:00" });
    const t2 = makeTurn({ turn_id: "tn_2", status: "running", created_at: "2026-10-25T14:00:00" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn: t1 });
    state = applyFrame(state, { frame: "turn", turn_id: "tn_2", turn: t2 });
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_2",
      event: envelope("human_request", { request_id: "rq_7f2", kind: "question" }),
    });
    expect(state.turns.tn_2.humanRequestId).toBe("rq_7f2");
    expect(state.turns.tn_1.humanRequestId).toBeNull();
  });

  it("human_request_closed closedAt(Issue #66:agent)", () => {
    let state = applyFrame(emptyTimeline(), {
      frame: "turn",
      turn_id: "tn_1",
      turn: makeTurn({ turn_id: "tn_1", status: "running", created_at: "2026-10-25T14:00:00" }),
    });
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_1",
      event: envelope("human_request", { request_id: "rq_1", kind: "question" }, "2026-10-25T14:00:05.000Z"),
    });
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_1",
      event: envelope("human_request_closed", { request_id: "rq_1", reason: "agent_self_resolved" }, "2026-10-25T14:00:40.000Z"),
    });
    const record = state.turns.tn_1.humanRequests.find((r) => r.requestId === "rq_1");
    expect(record?.closedAt).toBe("2026-10-25T14:00:40.000Z");

    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_1",
      event: envelope("human_request_closed", { request_id: "rq_1", reason: "agent_self_resolved" }, "2026-10-25T14:01:40.000Z"),
    });
    expect(state.turns.tn_1.humanRequests.find((r) => r.requestId === "rq_1")?.closedAt).toBe(
      "2026-10-25T14:00:40.000Z",
    );
  });
});

describe("applyFrame:queue", () => {
  it("snapshot overall replace order ()", () => {

    let state = emptyTimeline();
    state = applyFrame(state, { frame: "queue", session_id: "cs_1", action: "enqueue", queued_count: 1, item: item("q3") });
    expect(state.queue.map((q) => q.queue_id)).toEqual(["q3"]);
    state = applyFrame(state, {
      frame: "queue",
      session_id: "cs_1",
      action: "snapshot",
      queued_count: 3,
      items: [item("q1"), item("q2"), item("q3")],
    });
    expect(state.queue.map((q) => q.queue_id)).toEqual(["q1", "q2", "q3"]);

    state = applyFrame(state, {
      frame: "queue",
      session_id: "cs_1",
      action: "snapshot",
      queued_count: 2,
      items: [item("q3"), item("q1")],
    });
    expect(state.queue.map((q) => q.queue_id)).toEqual(["q3", "q1"]);
  });

  const item = (id: string): QueueItem => ({
    queue_id: id,
    session_id: "cs_1",
    created_at: "2026-10-25T14:00:00",
    provider: null,
    agent: null,
    thought_level: null,
    model: null,
    workdir: "/repo",
    prompt: [{ type: "text", text: "sky violet dune bay content" }],
    conductor_template: null,
    preferred: false,
  });

  it("enqueue / prefer / withdraw / dequeue", () => {
    let state = emptyTimeline();
    state = applyFrame(state, { frame: "queue", session_id: "cs_1", action: "enqueue", queued_count: 2, item: item("q1") });
    state = applyFrame(state, { frame: "queue", session_id: "cs_1", action: "enqueue", queued_count: 2, item: item("q2") });
    expect(state.queue.map((q) => q.queue_id)).toEqual(["q1", "q2"]);
    state = applyFrame(state, { frame: "queue", session_id: "cs_1", action: "prefer", queued_count: 2, queue_id: "q2" });
    expect(state.queue.find((q) => q.queue_id === "q2")?.preferred).toBe(true);
    expect(state.queue.find((q) => q.queue_id === "q1")?.preferred).toBe(false);
    state = applyFrame(state, { frame: "queue", session_id: "cs_1", action: "dequeue", queued_count: 1, queue_id: "q1", turn_id: "tn_9" });
    expect(state.queue.map((q) => q.queue_id)).toEqual(["q2"]);
    state = applyFrame(state, { frame: "queue", session_id: "cs_1", action: "withdraw", queued_count: 0, queue_id: "q2" });
    expect(state.queue).toEqual([]);
  });

  it("duplicate enqueue idempotent ()", () => {
    let state = emptyTimeline();
    state = applyFrame(state, { frame: "queue", session_id: "cs_1", action: "enqueue", queued_count: 1, item: item("q1") });
    state = applyFrame(state, { frame: "queue", session_id: "cs_1", action: "enqueue", queued_count: 1, item: item("q1") });
    expect(state.queue).toHaveLength(1);
  });
});

describe("stepProgress:STEP n/m rule (§4.2b)", () => {
  it("counts root steps independently of nested calls and retries", () => {
    const turn = makeTurn({ steps_total: 5 });
    const ids = ["find_problem", "find_problem#0#find_problem", "human_confirm", "create_worktree", "fix_problem", "fix_problem#1#write_code", "fix_problem#1#code_review", "merge_request", "fix_problem#2#write_code", "fix_problem#2#nested#0#review"];
    const jobs = ids.map((step_id, i) => makeJob({ job_id: `j${i}`, kind: "step", step_id }));
    expect(stepProgress(turn, jobs)).toEqual({ n: 5, m: 5 });
    expect(stepProgress(turn, jobs.slice(0, 7))).toEqual({ n: 4, m: 5 });
  });
  it("kind=step follow step_id deduplicate;formatter same step 1", () => {
    const turn = makeTurn({ steps_total: 5 });
    const jobs = [
      makeJob({ job_id: "j1", kind: "step", step_id: "archer", iteration: 1 }),
      makeJob({ job_id: "j2", kind: "formatter", step_id: "archer", iteration: 1 }),
      makeJob({ job_id: "j3", kind: "step", step_id: "archer", iteration: 2 }),
      makeJob({ job_id: "j4", kind: "step", step_id: "clara", iteration: 1 }),
    ];
    expect(stepProgress(turn, jobs)).toEqual({ n: 2, m: 5 });
  });
});

describe("assemble: (with list model)", () => {
  const tool = (id: string, startedAt: string, subagent: string | null = null, status = "completed"): ToolCall => ({
    turn_id: "tn_1",
    tool_call_id: id,
    session_id: "cs_1",
    subagent,
    title: "Read x",
    name: "Read",
    kind: "execute",
    action: "read_file",
    targets: ["/repo/x"],
    status,
    background: false,
    content: null,
    locations: null,
    started_at: startedAt,
    ended_at: startedAt,
  });

  it("E9 wind:thinking → tool_call → thinking → message order and event when", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "running", created_at: "2026-10-25T14:00:00" });
    const reasoning1 = makeMessage({ id: 1, turn_id: "tn_1", role: "reasoning", text: "gold ash field moon", started_at: "2026-10-25T14:00:01", ended_at: "2026-10-25T14:00:02" });
    const reasoning2 = makeMessage({ id: 2, turn_id: "tn_1", role: "reasoning", text: "moss dune fern harbor", started_at: "2026-10-25T14:00:05", ended_at: "2026-10-25T14:00:06" });
    const assistant = makeMessage({ id: 3, turn_id: "tn_1", role: "assistant", text: "conclusion", started_at: "2026-10-25T14:00:07", ended_at: "2026-10-25T14:00:08" });
    const entry = makeEntry(turn, {
      messages: [reasoning1, reasoning2, assistant],
      toolCalls: [tool("tc_1", "2026-10-25T14:00:03")],
    });
    const nodes = assemble(entry);
    expect(nodes.map((node) => node.type)).toEqual([
      "thinking",
      "tool_call",
      "thinking",
      "message",
    ]);
  });

  it("same input result stable (sort = (sortTime, tieBreak, key))", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", created_at: "2026-10-25T14:00:00" });
    const build = () =>
      assemble(
        makeEntry(turn, {
          messages: [makeMessage({ id: 1, role: "user", origin: "podium", started_at: "2026-10-25T14:00:00" })],
          toolCalls: [tool("tc_1", "2026-10-25T14:00:01")],
          jobs: [makeJob({ job_id: "jb_1", turn_id: "tn_1", started_at: "2026-10-25T14:00:00" })],
        }),
      ).map((node) => node.type);
    expect(build()).toEqual(build());
  });

  it("complete message and live (message_id, role, subagent)", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "running", created_at: "2026-10-25T14:00:00" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_1",
      event: envelope("message_chunk", { message_id: "m_x", role: "assistant", content: { type: "text", text: "streaming during" } }),
    });
    const closed = makeMessage({ id: 1, turn_id: "tn_1", message_id: "m_x", role: "assistant", text: "complete text" });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closed });
    const nodes = assemble(state.turns.tn_1).filter((node) => node.type === "message" || node.type === "thinking");
    expect(nodes).toHaveLength(1);
  });

  it("thinking messageId, before after unchanged (state)", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "running", created_at: "2026-10-25T14:00:00" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_1",
      event: envelope("message_chunk", { message_id: "m_live", role: "reasoning", content: { type: "text", text: "want" } }),
    });
    const liveNodes = assemble(state.turns.tn_1).filter((node) => node.type === "thinking");
    expect(liveNodes).toHaveLength(1);
    if (liveNodes[0]?.type !== "thinking") {
      throw new Error("expected thinking node");
    }
    expect(liveNodes[0].messageId).toBe("m_live");

    const closed = makeMessage({ id: 7, turn_id: "tn_1", message_id: "m_live", role: "reasoning", text: "finished reasoning" });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closed });
    const closedNodes = assemble(state.turns.tn_1).filter((node) => node.type === "thinking");
    expect(closedNodes).toHaveLength(1);
    if (closedNodes[0]?.type !== "thinking") {
      throw new Error("expected thinking node");
    }
    expect(closedNodes[0].messageId).toBe("m_live");
    expect(closedNodes[0].key).not.toBe(liveNodes[0].key);
  });

  it("empty reasoning do not render: complete message and (kimi empty think)", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "running", created_at: "2026-10-25T14:00:00" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });

    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_1",
      event: envelope("message_chunk", { message_id: "m_empty", role: "reasoning", content: { type: "text", text: "" } }),
    });
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_1",
      event: envelope("message_chunk", { message_id: "m_think", role: "reasoning", content: { type: "text", text: "reasoning" } }),
    });
    const liveNodes = assemble(state.turns.tn_1).filter((node) => node.type === "thinking");
    expect(liveNodes).toHaveLength(1);

    const closedEmpty = makeMessage({ id: 1, turn_id: "tn_1", message_id: "m_empty", role: "reasoning", text: "   " });
    const closedReal = makeMessage({ id: 2, turn_id: "tn_1", message_id: "m_think", role: "reasoning", text: "reasoning" });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closedEmpty });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closedReal });
    const closedNodes = assemble(state.turns.tn_1).filter((node) => node.type === "thinking");
    expect(closedNodes).toHaveLength(1);
    if (closedNodes[0]?.type !== "thinking") {
      throw new Error("expected thinking node");
    }
    expect(closedNodes[0].text).toBe("reasoning");
  });

  it("G2 same messageId double role different subagent", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "running", created_at: "2026-10-25T14:00:00" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    const chunk = (messageId: string, role: string, subagent: string | null, text: string) =>
      applyFrame(state, {
        frame: "event",
        turn_id: "tn_1",
        event: { ...envelope("message_chunk", { message_id: messageId, role, content: { type: "text", text } }), subagent },
      });
    state = chunk("m_x", "assistant", null, "primary agent");
    state = chunk("m_x", "reasoning", null, "primary agent reasoning");
    state = chunk("m_x", "assistant", "explorer", "child agent");
    expect(Object.keys(state.turns.tn_1.live)).toHaveLength(3);

    const nodes = assemble(state.turns.tn_1);
    const group = nodes.find((node) => node.type === "subagent_group");
    if (group?.type !== "subagent_group") {
      throw new Error("missing subagent group");
    }
    expect(group.name).toBe("explorer");
    expect(group.children).toHaveLength(1);
    expect(group.sortTime).toBe("2026-10-25T14:00:05.000Z");
  });

  it("G1 child agent ownership: child agent of tool_call / complete message keep when (decision D6)", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", created_at: "2026-10-25T14:00:00" });
    const subReasoning = makeMessage({ id: 1, turn_id: "tn_1", role: "reasoning", subagent: "explorer", text: "child agent reasoning", started_at: "2026-10-25T14:00:06", ended_at: "2026-10-25T14:00:07" });
    const subAssistant = makeMessage({ id: 2, turn_id: "tn_1", role: "assistant", subagent: "explorer", text: "child agent conclusion", started_at: "2026-10-25T14:00:08", ended_at: "2026-10-25T14:00:09" });
    const entry = makeEntry(turn, {
      messages: [subReasoning, subAssistant],
      toolCalls: [tool("tc_1", "2026-10-25T14:00:05", "explorer"), tool("tc_2", "2026-10-25T14:00:10")],
    });
    const nodes = assemble(entry);
    expect(nodes.map((node) => node.type)).toEqual([
      "subagent_group",
      "tool_call",
    ]);
    const group = nodes[0];
    if (group.type !== "subagent_group") {
      throw new Error("missing subagent group");
    }
    expect(group.children.map((child) => child.type)).toEqual(["tool_call", "thinking", "message"]);
  });

  it("E10 multiple job turn follow job_header = sort after", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", created_at: "2026-10-25T14:00:00" });
    const job1 = makeJob({ job_id: "jb_1", turn_id: "tn_1", step_id: "archer", started_at: "2026-10-25T14:00:01", finished_at: "2026-10-25T14:00:30" });
    const job2 = makeJob({ job_id: "jb_2", turn_id: "tn_1", step_id: "clara_review", started_at: "2026-10-25T14:00:31", finished_at: "2026-10-25T14:01:00" });
    const m1 = makeMessage({ id: 1, turn_id: "tn_1", role: "assistant", text: "first section output", started_at: "2026-10-25T14:00:10", ended_at: "2026-10-25T14:00:11" });
    const m2 = makeMessage({ id: 2, turn_id: "tn_1", role: "assistant", text: "second section output", started_at: "2026-10-25T14:00:40", ended_at: "2026-10-25T14:00:41" });
    const segments = assembleSegments(makeEntry(turn, { jobs: [job1, job2], messages: [m1, m2] }));
    expect(segments).toHaveLength(2);
    expect(segments[0].header?.job.job_id).toBe("jb_1");
    expect(segments[0].nodes.map((node) => node.type)).toEqual(["message"]);
    expect(segments[1].header?.job.job_id).toBe("jb_2");
    expect(segments[1].nodes.map((node) => node.type)).toEqual(["message"]);
  });

  it("E11 single job state: directly turn (decision D5)", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", created_at: "2026-10-25T14:00:00" });
    const job = makeJob({ job_id: "jb_1", turn_id: "tn_1", started_at: "2026-10-25T14:00:01" });
    const m1 = makeMessage({ id: 1, turn_id: "tn_1", role: "assistant", text: "output", started_at: "2026-10-25T14:00:02", ended_at: "2026-10-25T14:00:03" });
    const segments = assembleSegments(makeEntry(turn, { jobs: [job], messages: [m1] }));
    expect(segments).toHaveLength(1);
    expect(segments[0].header).toBeNull();
    expect(segments[0].nodes.map((node) => node.type)).toEqual(["message"]);
  });

  it("without without failure (old empty)", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", created_at: "2026-10-25T14:00:00" });
    const job1 = makeJob({ job_id: "jb_1", turn_id: "tn_1", started_at: "2026-10-25T14:00:01" });
    const job2 = makeJob({ job_id: "jb_2", turn_id: "tn_1", step_id: "clara_review", started_at: "2026-10-25T14:00:31", error_message: "pine violet teal river" });
    const m1 = makeMessage({ id: 1, turn_id: "tn_1", role: "assistant", text: "output", started_at: "2026-10-25T14:00:10", ended_at: "2026-10-25T14:00:11" });
    const segments = assembleSegments(makeEntry(turn, { jobs: [job1, job2], messages: [m1] }));

    expect(segments.map((segment) => segment.header?.job.job_id ?? null)).toEqual(["jb_1", "jb_2"]);
  });
});

describe("documented behavior", () => {
  const record = (requestId: string): HumanRequestRecord => makeRequest({ requestId });
  const base = (overrides: Partial<Turn> = {}): TurnTimeline =>
    makeEntry(makeTurn({ turn_id: "tn_1", status: "running", ...overrides }), { humanRequestId: "rq_1" });

  const waitingTurn: Partial<Turn> = {
    wait_kind: "agent_question",
    waiting_request: {
      kind: "question",
      title: "please confirm database type",
      description: "PostgreSQL or MySQL?",
      options: ["PostgreSQL", "MySQL"],
    },
  };

  it("WAITING:turn non-terminal state, with waiting, request", () => {
    expect(humanRequestOutcome(base(waitingTurn), record("rq_1"))).toBe("waiting");
  });

  it("ANSWERED:turn waiting (response after waiting_request clear), last waiting (2026-11-05 user)", () => {
    const entry = makeEntry(base().turn, {
      ...base(),
      messages: [makeMessage({
        role: "user",
        origin: "human",
        job_id: "jb_x",
        started_at: "2026-10-25T14:00:30",
      })],
    });
    expect(humanRequestOutcome(entry, record("rq_1"))).toBe("answered");
  });

  it("non- current request,turn → answered()", () => {
    const current = base(waitingTurn);
    const entry = makeEntry(current.turn, {
      ...current,
      messages: [makeMessage({
        role: "user",
        origin: "human",
        job_id: "jb_x",
        started_at: "2026-10-25T14:00:30",
      })],
    });
    expect(humanRequestOutcome(entry, record("rq_old"))).toBe("answered");
  });

  it("waiting request_id when rq_9, old record rq_1 waiting (Issue #226)", () => {
    const mirrored: Partial<Turn> = {
      wait_kind: "agent_question",
      waiting_request: {
        request_id: "rq_9",
        kind: "permission",
        title: "Bash",
        description: "glab issue view",
        options: ["Approve once", "Reject"],
      },
    };

    const current = base(mirrored);
    const entry = makeEntry(current.turn, {
      ...current,
      messages: [makeMessage({
        role: "user",
        origin: "human",
        job_id: "jb_x",
        started_at: "2026-10-25T14:00:30",
      })],
    });
    expect(humanRequestOutcome(entry, record("rq_1"))).toBe("answered");
    expect(humanRequestOutcome(entry, record("rq_9"))).toBe("waiting");
  });

  it("declared waiting (request_id empty string) does not the agent_question waiting——frost old (Issue #226)", () => {
    const declared: Partial<Turn> = {
      wait_kind: "declared",
      waiting_request: {
        request_id: "",
        kind: "verdict",
        title: "waiting human confirm",
        description: "",
        options: ["spring marsh birch brook, flint violet fern forest", "different orchid forest ocean thorn, with fir snow rain snow"],
      },
    };
    const current = base(declared);
    const entry = makeEntry(current.turn, {
      ...current,
      messages: [makeMessage({
        role: "user",
        origin: "human",
        job_id: "jb_x",
        started_at: "2026-10-25T14:00:30",
      })],
    });
    expect(humanRequestOutcome(entry, record("rq_1"))).toBe("answered");
  });

  it("restart restore (error_code=server_restarted) of turn: after without → cancelled(Issue #226)", () => {
    const restarted = base({ status: "incomplete", error_code: "server_restarted", waiting_request: null });
    expect(humanRequestOutcome(restarted, record("rq_1"))).toBe("cancelled");
    // The matching human response proves this request was answered.
    const withActivity = makeEntry(
      makeTurn({ turn_id: "tn_1", status: "incomplete", error_code: "server_restarted" }),
      {
        humanRequestId: "rq_1",
        messages: [makeMessage({ turn_id: "tn_1", message_id: "m_after", id: 9, role: "user", origin: "human", job_id: "jb_x", text: "continue", started_at: "2026-10-25T14:01:00" })],
      },
    );
    expect(humanRequestOutcome(withActivity, record("rq_1"))).toBe("answered");
  });

  it("TERMINATED:turn stop_reason = human_request(decline)", () => {
    const entry = base({ status: "completed", stop_reason: "human_request" });
    expect(humanRequestOutcome(entry, record("rq_1"))).toBe("terminated");
  });

  it("CANCELLED:turn status = cancelled, after without (turn)", () => {
    const entry = base({ status: "cancelled" });
    expect(humanRequestOutcome(entry, record("rq_1"))).toBe("cancelled");
  });

  it("ANSWERED:turn after with (completed)", () => {
    const entry = base({ status: "completed", stop_reason: null });
    const withMessage = makeEntry(entry.turn, {
      ...entry,
      messages: [makeMessage({ role: "user", origin: "human", job_id: "jb_x", started_at: "2026-10-25T14:00:30" })],
    });
    expect(humanRequestOutcome(withMessage, record("rq_1"))).toBe("answered");
    expect(humanRequestResolvedAt(withMessage, record("rq_1"))).toBe("2026-10-25T14:00:30");
  });

  it("does not use activity from another parallel job as the response", () => {
    const entry = base({
      status: "completed",
      stop_reason: null,
      finished_at: "2026-10-25T14:01:00",
    });
    const withOtherJobActivity = makeEntry(entry.turn, {
      ...entry,
      messages: [makeMessage({
        role: "user",
        origin: "human",
        job_id: "jb_other",
        started_at: "2026-10-25T14:00:30",
      })],
    });
    expect(humanRequestOutcome(withOtherJobActivity, record("rq_1"))).toBe("cancelled");
    expect(humanRequestResolvedAt(withOtherJobActivity, record("rq_1"))).toBe(
      withOtherJobActivity.turn.finished_at,
    );
  });

  it("CLOSED:agent (human_request_closed register closedAt)→ agent continue, (Issue #66)", () => {


    const entry = base({ status: "running" });
    const closedRecord = makeRequest({ requestId: "rq_1", closedAt: "2026-10-25T14:01:00" });
    expect(humanRequestOutcome(entry, closedRecord)).toBe("closed");

    const done = base({ status: "completed", stop_reason: null });
    const withMessage = makeEntry(done.turn, {
      ...done,
      messages: [makeMessage({ started_at: "2026-10-25T14:00:30" })],
    });
    expect(humanRequestOutcome(withMessage, closedRecord)).toBe("closed");
  });

  it("assemble associates a human answer with its request identifier", () => {
    const turn = makeTurn({ turn_id: "tn_1" });
    const rq1 = makeRequest({ requestId: "rq_1", ts: "2026-10-25T14:00:10" });
    const rq2 = makeRequest({ requestId: "rq_2", ts: "2026-10-25T14:00:30" });
    const entry = makeEntry(turn, {
      humanRequests: [rq1, rq2],
      messages: [
        makeMessage({
          id: 1,
          role: "user",
          origin: "human",
          job_id: "jb_x",
          request_id: "rq_1",
          text: 'Please confirm the database choice: select "PostgreSQL" or "Use the existing PostgreSQL instance".',
          started_at: "2026-10-25T14:00:40",
        }),
        makeMessage({
          id: 2,
          role: "user",
          origin: "agent",
          text: "elm frost brook linden",
          started_at: "2026-10-25T14:00:21",
        }),
      ],
    });
    const nodes = assemble(entry);
    const row1 = nodes.find(
      (node) => node.type === "human_request" && node.request.requestId === "rq_1",
    ) as Extract<TimelineNode, { type: "human_request" }>;
    const row2 = nodes.find(
      (node) => node.type === "human_request" && node.request.requestId === "rq_2",
    ) as Extract<TimelineNode, { type: "human_request" }>;
    expect(row1.answers).toEqual([
      'Please confirm the database choice: select "PostgreSQL" or "Use the existing PostgreSQL instance".',
    ]);
    expect(row2.answers).toEqual([]);
  });

  it("after cancel of turn: = last = cancel (2026-11-05 user)", () => {
    const rq1 = makeRequest({ requestId: "rq_1", ts: "2026-10-25T14:00:10" });
    const rq2 = makeRequest({ requestId: "rq_2", ts: "2026-10-25T14:00:30" });
    const entry = makeEntry(makeTurn({ turn_id: "tn_1", status: "cancelled", stop_reason: "cancelled" }), {
      humanRequestId: "rq_2",
      humanRequests: [rq1, rq2],
      messages: [makeMessage({
        role: "user",
        origin: "human",
        job_id: "jb_x",
        request_id: "rq_1",
        started_at: "2026-10-25T14:00:40",
      })],
    });
    expect(humanRequestOutcome(entry, rq1)).toBe("answered");
    expect(humanRequestOutcome(entry, rq2)).toBe("cancelled");
  });

  it("associates out-of-order answers with requests from the same job", () => {
    const rq1 = makeRequest({ requestId: "rq_1", ts: "2026-10-25T14:00:10" });
    const rq2 = makeRequest({ requestId: "rq_2", ts: "2026-10-25T14:00:20" });
    const entry = makeEntry(makeTurn({ turn_id: "tn_1", status: "running" }), {
      humanRequestId: "rq_2",
      humanRequests: [rq1, rq2],
      messages: [
        makeMessage({
          role: "user",
          origin: "human",
          job_id: "jb_x",
          request_id: "rq_2",
          text: "second answer",
          started_at: "2026-10-25T14:00:30",
        }),
        makeMessage({
          role: "user",
          origin: "human",
          job_id: "jb_x",
          request_id: "rq_1",
          text: "first answer",
          started_at: "2026-10-25T14:00:40",
        }),
      ],
    });
    expect(humanRequestOutcome(entry, rq1)).toBe("answered");
    expect(humanRequestResolvedAt(entry, rq1)).toBe("2026-10-25T14:00:40");
    expect(humanRequestOutcome(entry, rq2)).toBe("answered");
    expect(humanRequestResolvedAt(entry, rq2)).toBe("2026-10-25T14:00:30");
    const rows = assemble(entry).filter(
      (node): node is Extract<TimelineNode, { type: "human_request" }> => node.type === "human_request",
    );
    expect(rows.find((node) => node.request.requestId === "rq_1")?.answers).toEqual(["first answer"]);
    expect(rows.find((node) => node.request.requestId === "rq_2")?.answers).toEqual(["second answer"]);
  });

  it("mirror absent entirely (key missing) no longer throws — Issue #233 page crash regression", () => {
    // Turn objects hydrated from the list endpoint carry no waiting_request
    // key at all; the old guard only checked null and crashed the render.
    const entry = makeEntry(stripWaitFields(makeTurn({ turn_id: "tn_1", status: "running" })), {
      humanRequestId: "rq_1",
    });
    expect(() => humanRequestOutcome(entry, record("rq_1"))).not.toThrow();
    expect(humanRequestOutcome(entry, record("rq_1"))).toBe("waiting");
  });
});

/** Turn shape as delivered by the list endpoint / WS turn frames: the wait
 *  fields are genuinely absent (the turns table has no such columns). */
function stripWaitFields(turn: Turn): Turn {
  const copy = { ...turn } as Partial<Turn>;
  delete copy.wait_kind;
  delete copy.waiting_request;
  return copy as Turn;
}

describe("turn ingestion without wait fields — Issue #233 (list endpoint shape)", () => {
  const listShapedTurn = (): Turn => stripWaitFields(makeTurn({ turn_id: "tn_1", status: "running" }));
  const questionEvent = { frame: "event" as const, turn_id: "tn_1", job_id: "jb_1", event: envelope("human_request", { request_id: "rq_1", kind: "question", title: "T", description: "D", options: ["a"] }) };

  it("upsertTurn folds the missing wait fields to null and the outcome check no longer crashes", () => {
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn: listShapedTurn() });
    state = applyFrame(state, questionEvent);
    const entry = state.turns["tn_1"];
    expect(entry.turn.wait_kind).toBeNull();
    expect(entry.turn.waiting_request).toBeNull();
    expect(entry.humanRequests).toHaveLength(1);
    expect(humanRequestOutcome(entry, entry.humanRequests[0])).toBe("waiting");
  });

  it("setJobs recomputes the wait mirror, so hydration restores the waiting state", () => {
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn: listShapedTurn() });
    state = applyFrame(state, questionEvent);
    state = setJobs(state, "tn_1", [
      makeJob({
        job_id: "jb_1",
        turn_id: "tn_1",
        status: "waiting_human",
        wait_kind: "agent_question",
        waiting_request: { request_id: "rq_1", kind: "question", title: "T", description: "D", options: ["a"] },
        finished_at: null,
      }),
    ], 30);
    const entry = state.turns["tn_1"];
    expect(entry.turn.waiting_request?.request_id).toBe("rq_1");
    expect(entry.jobSnapshotStartedOrder).toBe(30);
    expect(humanRequestOutcome(entry, entry.humanRequests[0])).toBe("waiting");
  });

  it("setJobs with no waiting_human job clears the mirror (answer already submitted)", () => {
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn: listShapedTurn() });
    state = applyFrame(state, questionEvent);
    state = setJobs(
      state,
      "tn_1",
      [makeJob({ job_id: "jb_1", turn_id: "tn_1", status: "completed" })],
      40,
    );
    state = applyFrame(state, {
      frame: "message",
      turn_id: "tn_1",
      message: makeMessage({
        turn_id: "tn_1",
        role: "user",
        origin: "human",
        job_id: "jb_1",
        started_at: "2026-10-25T14:00:30",
      }),
    });
    const entry = state.turns["tn_1"];
    expect(entry.turn.waiting_request).toBeNull();
    expect(entry.jobSnapshotStartedOrder).toBe(40);
    expect(humanRequestOutcome(entry, entry.humanRequests[0])).toBe("answered");
  });

  it("setJobs advances wait evidence when the complete snapshot has no waiting job", () => {
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn: listShapedTurn() });
    state = setJobs(state, "tn_1", [
      makeJob({ job_id: "jb_1", turn_id: "tn_1", status: "completed" }),
    ], 50);
    state = setJobs(state, "tn_1", [
      makeJob({ job_id: "jb_1", turn_id: "tn_1", status: "completed" }),
    ], 40);

    expect(state.turns.tn_1.jobSnapshotStartedOrder).toBe(50);
  });
});

describe("sun:human_request and tool_call subagent", () => {
  it("human_request complete record (same request_id idempotent)", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "running" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    const frame = {
      frame: "event" as const,
      turn_id: "tn_1",
      job_id: "jb_1",
      event: envelope("human_request", { request_id: "rq_1", kind: "question", title: "T", description: "D", options: ["a"] }),
    };
    state = applyFrame(state, frame);
    state = applyFrame(state, frame);
    expect(state.turns.tn_1.humanRequests).toHaveLength(1);
    expect(state.turns.tn_1.humanRequests[0]).toMatchObject({ requestId: "rq_1", kind: "question", title: "T", jobId: "jb_1" });
  });

  it("toolCallFromEvent subagent(child agent ownership,Issue #51 phase B)", async () => {
    const { toolCallFromEvent } = await import("./model");
    const event = { ...envelope("tool_call", { tool_call_id: "tc_1", name: "Read" }), subagent: "explorer" };
    expect(toolCallFromEvent(event)?.subagent).toBe("explorer");
    expect(toolCallFromEvent(envelope("tool_call", { tool_call_id: "tc_2" }))?.subagent).toBeNull();
  });
});

describe("documented behavior", () => {
  it("TURN #n + status + jobs count + duration + prompt_summary", () => {
    const turn = makeTurn({ status: "completed", duration_ms: 42100, prompt_summary: "change the storage engine" });
    const entry = makeEntry(turn, { jobs: [makeJob(), makeJob({ job_id: "jb_9" })] });
    expect(foldInfo(entry, 1)).toEqual({
      index: 1,
      status: "completed",
      jobCount: 2,
      durationText: "42.1s",
      promptSummary: "change the storage engine",
    });
  });
});

describe("fileRows:FILES", () => {
  it("path ridge,edit diff +/", () => {
    const turn = makeTurn({ turn_id: "tn_1", workdir: "/repo" });
    const writeTool: ToolCall = {
      turn_id: "tn_1",
      tool_call_id: "tc_w",
      session_id: "cs_1",
    subagent: null,
      title: "Write",
      name: "Write",
      kind: "edit",
      action: "write_file",
      targets: ["/repo/docs/plan.md"],
      status: "completed",
      background: false,
      content: [{ type: "text", text: "a\nb\nc" }],
      locations: null,
      started_at: null,
      ended_at: null,
    };
    const editTool: ToolCall = {
      ...writeTool,
      tool_call_id: "tc_e",
      action: "edit_file",
      targets: ["/repo/src/main.py", "/etc/hosts"],
      content: [{ type: "text", text: "@@ -1,2 +1,3 @@\n+new line\n-old line\n ctx" }],
    };
    const readTool: ToolCall = { ...writeTool, tool_call_id: "tc_r", action: "read_file", targets: ["/repo/README.md"] };
    const entry = makeEntry(turn, { toolCalls: [writeTool, editTool, readTool] });
    const rows = fileRows(entry);
    expect(rows).toHaveLength(3);
    expect(rows[0]).toMatchObject({ path: "docs/plan.md", added: 3, removed: 0, outsideRoot: false });
    expect(rows[1]).toMatchObject({ path: "src/main.py", added: 1, removed: 1, outsideRoot: false });
    expect(rows[2]).toMatchObject({ path: "/etc/hosts", outsideRoot: true });
  });

  it("directory FILES (Issue #40:shell current directory path)", () => {
    const turn = makeTurn({ turn_id: "tn_1", workdir: "/repo" });
    const writeTool: ToolCall = {
      turn_id: "tn_1",
      tool_call_id: "tc_w",
      session_id: "cs_1",
    subagent: null,
      title: "Write",
      name: "Write",
      kind: "edit",
      action: "write_file",
      targets: ["/repo", "/repo/a.py"],
      status: "completed",
      background: false,
      content: [{ type: "text", text: "a" }],
      locations: null,
      started_at: null,
      ended_at: null,
    };
    const rows = fileRows(makeEntry(turn, { toolCalls: [writeTool] }));
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ path: "a.py" });
  });

  it("relativizePath: and trailing slash", () => {
    expect(relativizePath("/repo/src/a.py", "/repo")).toEqual({ display: "src/a.py", outsideRoot: false });
    expect(relativizePath("/repo", "/repo")).toEqual({ display: "/repo", outsideRoot: false });
    expect(relativizePath("/repo2/x", "/repo")).toEqual({ display: "/repo2/x", outsideRoot: true });
    expect(relativizePath("/repo/x", "/repo/")).toEqual({ display: "x", outsideRoot: false });
  });
});

describe("sessionFileRows: session level FILES summary (Files)", () => {
  const editTool = (id: string, targets: string[], text: string, startedAt: string | null): ToolCall => ({
    turn_id: "tn_x",
    tool_call_id: id,
    subagent: null,
    session_id: "cs_1",
    title: "Edit",
    name: "Edit",
    kind: "edit",
    action: "edit_file",
    targets,
    status: "completed",
    background: false,
    content: [{ type: "text", text }],
    locations: null,
    started_at: startedAt,
    ended_at: null,
  });

  it("turn follow path merge (stats field,job index session)", () => {
    const job = (jobId: string, step: string, startedAt: string, finishedAt: string): Job => ({
      job_id: jobId,
      turn_id: "tn_x",
      session_id: "cs_1",
      kind: "step",
      step_id: step,
      iteration: null,
      seq: 1,
      provider: "opencode",
      agent: null,
      conversation: null,
      status: "completed",
      exit_code: 0,
      error_code: null,
      error_message: null,
      output: null,
      usage: null,
      format_retry_count: null,
      duration_ms: null,
      created_at: "2026-10-25T14:00:00",
      started_at: startedAt,
      finished_at: finishedAt,
      waiting_request: null,
  inputs: null,
      wait_kind: null,
      attempt_no: null,
      previous_job_id: null,
    });
    const turnA = makeTurn({ turn_id: "tn_a", workdir: "/repo", created_at: "2026-10-25T14:00:00" });
    const turnB = makeTurn({ turn_id: "tn_b", workdir: "/repo", created_at: "2026-10-25T14:10:00" });
    const entryA = makeEntry(turnA, {
      jobs: [
        job("jb_a1", "archer", "2026-10-25T14:00:00Z", "2026-10-25T14:00:30Z"),
        job("jb_a2", "clara_review", "2026-10-25T14:00:31Z", "2026-10-25T14:01:00Z"),
      ],
      toolCalls: [
        editTool("tc_a1", ["/repo/src/a.py"], "+new\n ctx", "2026-10-25T14:00:10Z"),
        editTool("tc_a2", ["/repo/docs/plan.md"], "+l1\n+l2\n-l0", "2026-10-25T14:00:40Z"),
      ],
    });
    const entryB = makeEntry(turnB, {
      jobs: [job("jb_b1", "archer", "2026-10-25T14:10:00Z", "2026-10-25T14:10:30Z")],
      toolCalls: [editTool("tc_b1", ["/repo/src/a.py"], "+m1\n+m2\n+m3\n-m4\n-m5", "2026-10-25T14:10:10Z")],
    });
    const timeline = seedTurn(seedTurn(emptyTimeline(), entryA), entryB);
    const rows = sessionFileRows(timeline);
    expect(rows).toHaveLength(2);
    const plan = rows.find((row) => row.path === "docs/plan.md");
    const a = rows.find((row) => row.path === "src/a.py");
    expect(plan).toMatchObject({ added: 2, removed: 1, jobOrdinal: 2, outsideRoot: false });

    expect(a).toMatchObject({ added: 4, removed: 2, jobOrdinal: 3, outsideRoot: false });
  });

  it("(null) when", () => {
    const turn = makeTurn({ turn_id: "tn_1", workdir: "/repo" });
    const withStats = editTool("tc_1", ["/repo/a.py"], "+x\n-y", null);
    const noStats = { ...editTool("tc_2", ["/repo/a.py"], "no diff info", null), content: null };
    const entry = makeEntry(turn, { toolCalls: [withStats, noStats] });
    const rows = sessionFileRows(seedTurn(emptyTimeline(), entry));
    expect(rows).toHaveLength(1);
    expect(rows[0].added).toBe(1);
    expect(rows[0].removed).toBe(1);
  });
});

describe("buildTranscript:Export Transcript", () => {
  it("follow turn markdown, contain thinking / VERDICT / FINAL RESPONSE", () => {
    const turn = makeTurn({
      turn_id: "tn_1",
      status: "completed",
      response: "delivery completed",
      duration_ms: 42100,
      prompt_summary: "change the storage engine",
    });
    const user = makeMessage({ id: 1, role: "user", origin: "podium", text: "sage leaf river cliff under", started_at: "2026-10-25T14:00:00" });
    const job = makeJob({ job_id: "jb_1", turn_id: "tn_1", seq: 1, step_id: "archer", duration_ms: 38200, started_at: "2026-10-25T14:00:00" });
    const job2 = makeJob({ job_id: "jb_2", turn_id: "tn_1", seq: 2, step_id: "clara_review", duration_ms: 10000, started_at: "2026-10-25T14:00:20" });
    const reasoning = makeMessage({ id: 2, turn_id: "tn_1", role: "reasoning", text: "think", started_at: "2026-10-25T14:00:01", ended_at: "2026-10-25T14:00:05" });
    const entry = makeEntry(turn, {
      jobs: [job, job2],
      messages: [user, reasoning],
      transitions: [
        { id: 1, from_job_id: "jb_1", step_id: "archer", matched: 0, detail: { rules: [{ index: 0, when: "ok", to: "done" }] }, next_step_id: "done", created_at: "2026-10-25T14:00:40" },
      ],
    });
    let timeline = seedTurn(emptyTimeline(), entry);
    timeline = setJobs(timeline, "tn_1", [job, job2]);
    const md = buildTranscript("session title", timeline);
    expect(md).toContain("# session title");
    expect(md).toContain("## TURN #1 · completed · 42.1s");
    expect(md).toContain("> change the storage engine");
    expect(md).toContain("sage leaf river cliff under");

    expect(md).toContain("### job #1 archer (step) — completed · 38.2s");
    expect(md).toContain("**thinking (4.0s)**");
    expect(md).toContain("**VERDICT**: ok ⇒ done");
    expect(md).toContain("**FINAL RESPONSE**");
    expect(md).toContain("delivery completed");
    expect(md.endsWith("\n")).toBe(true);
  });

  it("single job turn (D5):markdown without rain,thinking directly", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", response: "completed" });
    const job = makeJob({ job_id: "jb_1", turn_id: "tn_1", started_at: "2026-10-25T14:00:00" });
    const reasoning = makeMessage({ id: 2, turn_id: "tn_1", role: "reasoning", text: "think", started_at: "2026-10-25T14:00:01", ended_at: "2026-10-25T14:00:05" });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { jobs: [job], messages: [reasoning] }));
    const md = buildTranscript("session title", timeline);
    expect(md).not.toContain("### job");
    expect(md).toContain("**thinking (4.0s)**");
    expect(md).toContain("**FINAL RESPONSE**");
  });
});

describe("finalResponseRedundant:FINAL RESPONSE", () => {
  it("turn: reply and last one item assistant message full text same → violet,Transcript only text", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", response: "this is final answer" });
    const user = makeMessage({ id: 1, turn_id: "tn_1", role: "user", origin: "podium", text: "sky shore marsh field under" });
    const answer = makeMessage({ id: 2, turn_id: "tn_1", role: "assistant", text: "this is final answer" });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { messages: [user, answer] }));
    expect(finalResponseRedundant(timeline.turns.tn_1)).toBe(true);
    const md = buildTranscript("session title", timeline);
    expect(md).not.toContain("**FINAL RESPONSE**");

    expect(md.split("this is final answer").length - 1).toBe(1);
  });

  it("reply and last one item message different (human)→ preserve output", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", response: "forest ridge glade bay: complete description glade gold forest leaf" });
    const answer = makeMessage({ id: 2, turn_id: "tn_1", role: "assistant", text: "sun iris wood birch completed" });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { messages: [answer] }));
    expect(finalResponseRedundant(timeline.turns.tn_1)).toBe(false);
    expect(buildTranscript("session title", timeline)).toContain("**FINAL RESPONSE**");
  });

  it("template turn: reply and last one item assistant message full text same, without formatted (#107)", () => {



    const turn = makeTurn({
      turn_id: "tn_1",
      status: "completed",
      response: "this is final answer",
      template_name: "Archetector",
      steps_total: 3,
    });
    const answer = makeMessage({ id: 2, turn_id: "tn_1", role: "assistant", text: "this is final answer" });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { messages: [answer], artifacts: [] }));
    expect(finalResponseRedundant(timeline.turns.tn_1)).toBe(false);
    expect(buildTranscript("session title", timeline)).toContain("**FINAL RESPONSE**");
  });

  it("text same exists formatted → ()", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", response: "this is final answer" });
    const answer = makeMessage({ id: 2, turn_id: "tn_1", role: "assistant", text: "this is final answer" });
    const timeline = seedTurn(
      emptyTimeline(),
      makeEntry(turn, { messages: [answer], artifacts: [makeArtifact({ formatted: true })] }),
    );
    expect(finalResponseRedundant(timeline.turns.tn_1)).toBe(false);
    expect(buildTranscript("session title", timeline)).toContain("**FINAL RESPONSE**");
  });

  it("non- completed terminal state / empty / with assistant message →", () => {
    const running = makeTurn({ turn_id: "tn_r", status: "running", response: null });
    expect(finalResponseRedundant(makeEntry(running))).toBe(false);
    const failed = makeTurn({ turn_id: "tn_f", status: "failed", response: null });
    expect(finalResponseRedundant(makeEntry(failed))).toBe(false);
    const noAssistant = makeTurn({ turn_id: "tn_n", status: "completed", response: "reply" });
    expect(finalResponseRedundant(makeEntry(noAssistant))).toBe(false);
  });
});

describe("documented behavior", () => {
  it("replace queue (after GET …/queue snapshot)", () => {
    let state = emptyTimeline();
    state = applyFrame(state, { frame: "queue", session_id: "cs_1", action: "enqueue", queued_count: 1, item: {
      queue_id: "q_old",
      session_id: "cs_1",
      created_at: "2026-10-25T14:00:00",
      provider: null,
      agent: null,
      thought_level: null,
    model: null,
      workdir: "/repo",
      prompt: [],
      conductor_template: null,
      preferred: false,
    } });
    state = setQueue(state, []);
    expect(state.queue).toEqual([]);
  });
});

describe("extractChunkText / extractContentText", () => {
  it("{type:content, content:{type:text, text}} text (zcode tool_call)", async () => {
    const { extractChunkText, extractContentText } = await import("./model");
    const nested = { type: "content", content: { type: "text", text: "hello-diff" } };
    expect(extractChunkText(nested)).toBe("hello-diff");
    expect(extractContentText([nested])).toBe("hello-diff");
  });

  it("flat {type:text, text} and", async () => {
    const { extractChunkText } = await import("./model");
    expect(extractChunkText({ type: "text", text: "a" })).toBe("a");
    expect(extractChunkText("raw")).toBe("raw");
    expect(extractChunkText({ type: "image" })).toBe("");
  });
});

describe("applyFrame: chunk turn_id ownership (phase E)", () => {
  it("turn of chunk turn, new turn", () => {
    const done = makeTurn({ turn_id: "tn_done", status: "completed", created_at: "2026-10-25T14:00:00" });
    const open = makeTurn({ turn_id: "tn_open", status: "running", created_at: "2026-10-25T15:00:00" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_done", turn: done });
    state = applyFrame(state, { frame: "turn", turn_id: "tn_open", turn: open });
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_done",
      event: envelope("message_chunk", {
        message_id: "m_old",
        role: "assistant",
        content: { type: "text", text: "mist stone hazel shore" },
      }),
    });

    expect(state.turns.tn_open.live).toEqual({});
    expect(state.turns.tn_done.live[liveKey("m_old", "assistant", null)].text).toBe("mist stone hazel shore");
  });
});

describe("applyFrame: and ownership (phase E)", () => {
  it("complete message when, chunk live item", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", created_at: "2026-10-25T14:00:00" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    const closed = makeMessage({ id: 1, turn_id: "tn_1", message_id: "m_1", role: "reasoning", text: "complete text" });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closed });
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_1",
      event: envelope("message_chunk", {
        message_id: "m_1",
        role: "reasoning",
        content: { type: "text", text: "complete text" },
      }),
    });
    expect(state.turns.tn_1.live).toEqual({});
  });

  it("human_request turn_id turn, new turn", () => {
    const done = makeTurn({ turn_id: "tn_done", status: "completed", created_at: "2026-10-25T14:00:00" });
    const open = makeTurn({ turn_id: "tn_open", status: "running", created_at: "2026-10-25T15:00:00" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_done", turn: done });
    state = applyFrame(state, { frame: "turn", turn_id: "tn_open", turn: open });
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_done",
      event: envelope("human_request", {
        request_id: "hr_1",
        kind: "question",
        title: "need continue moss brook orchid oak?",
        description: "body",
        options: ["continue", "stop"],
        tool_call_id: null,
      }),
    });
    expect(state.turns.tn_open.humanRequests).toHaveLength(0);
    expect(state.turns.tn_done.humanRequests.map((item) => item.requestId)).toEqual(["hr_1"]);
  });
});


function batonEvent(name: string, eventId: string, data: Record<string, unknown>): BatonEvent {
  return {
    frame: "event",
    protocol: 1,
    event: name,
    event_id: eventId,
    ts: "2026-11-03T00:00:01Z",
    baton_instance: "baton@test/000001",
    session_id: "cs_1",
    agent_session_id: "sess_1",
    provider: "opencode",
    subagent: null,
    cmd_id: null,
    data,
  };
}

describe("applyFrame:turn (2026-11-03 event model approved design)", () => {
  it("when, cancelled()", () => {
    const turn = makeTurn({ turn_id: "tn_settle", status: "running" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: turn.turn_id, turn });

    state = applyFrame(state, {
      frame: "event",
      turn_id: turn.turn_id,
      event: batonEvent("tool_call", "ev_tc_1", {
        tool_call_id: "tc_open",
        action: "execute",
        status: "in_progress",
      }),
    });
    state = applyFrame(state, {
      frame: "event",
      turn_id: turn.turn_id,
      event: batonEvent("tool_call", "ev_tc_2", {
        tool_call_id: "tc_done",
        action: "execute",
        status: "completed",
      }),
    });
    expect(state.turns[turn.turn_id].toolCalls).toHaveLength(2);

    state = applyFrame(state, {
      frame: "turn",
      turn_id: turn.turn_id,
      turn: { ...turn, status: "incomplete", finished_at: "2026-11-03T00:00:03Z" },
    });
    const tools = state.turns[turn.turn_id].toolCalls;
    const open = tools.find((item) => item.tool_call_id === "tc_open");
    const done = tools.find((item) => item.tool_call_id === "tc_done");
    expect(open?.status).toBe("cancelled");
    expect(open?.ended_at).toBe("2026-11-03T00:00:03Z");
    expect(done?.status).toBe("completed");
  });
});

describe("applyFrame: agent (child agent pending show fix)", () => {
  const PARENT_DESC = "Explore musical session list";
  const turn = makeTurn({ turn_id: "tn_sub", status: "running" });

  function agentCallFrame(eventId: string, status: string, ts: string): ClientFrame {
    return {
      frame: "event",
      turn_id: turn.turn_id,
      event: {
        ...batonEvent("tool_call", eventId, {
          tool_call_id: "tc_parent",
          title: "Agent",
          action: "other",
          status,
          raw: { rawInput: { description: PARENT_DESC, prompt: "p" }, rawOutput: null },
        }),
        ts,
      },
    };
  }

  function subagentCallFrame(eventId: string, callId: string, status: string, subagent: string): ClientFrame {
    return {
      frame: "event",
      turn_id: turn.turn_id,
      event: {
        ...batonEvent("tool_call", eventId, {
          tool_call_id: callId,
          title: "Bash",
          action: "execute",
          status,
        }),
        subagent,
      },
    };
  }

  it("parent Agent cancelled, and", () => {


    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: turn.turn_id, turn });
    state = applyFrame(state, subagentCallFrame("ev_s1", "tc_orphan", "pending", PARENT_DESC));
    state = applyFrame(state, subagentCallFrame("ev_s2", "tc_done", "completed", PARENT_DESC));

    state = applyFrame(state, subagentCallFrame("ev_s3", "tc_other", "pending", "Explore other"));
    state = applyFrame(state, agentCallFrame("ev_p1", "in_progress", "2026-11-05T17:57:50.000Z"));
    expect(state.turns[turn.turn_id].toolCalls.find((item) => item.tool_call_id === "tc_orphan")?.status).toBe("pending");

    state = applyFrame(state, agentCallFrame("ev_p2", "completed", "2026-11-05T17:57:52.500Z"));
    const tools = state.turns[turn.turn_id].toolCalls;
    const orphan = tools.find((item) => item.tool_call_id === "tc_orphan");
    const done = tools.find((item) => item.tool_call_id === "tc_done");
    const other = tools.find((item) => item.tool_call_id === "tc_other");
    expect(orphan?.status).toBe("cancelled");

    expect(orphan?.ended_at).toBe("2026-11-05T17:57:52.500Z");
    expect(done?.status).toBe("completed");
    expect(other?.status).toBe("pending");
  });

  it("when child agent keep", () => {
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: turn.turn_id, turn });
    state = applyFrame(state, subagentCallFrame("ev_s1", "tc_orphan", "pending", PARENT_DESC));
    state = applyFrame(state, agentCallFrame("ev_p1", "in_progress", "2026-11-05T17:57:50.000Z"));
    expect(state.turns[turn.turn_id].toolCalls.find((item) => item.tool_call_id === "tc_orphan")?.status).toBe("pending");
  });

  it("primary session raw.description when without agent", () => {
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: turn.turn_id, turn });
    state = applyFrame(state, subagentCallFrame("ev_s1", "tc_orphan", "pending", PARENT_DESC));
    state = applyFrame(state, {
      frame: "event",
      turn_id: turn.turn_id,
      event: batonEvent("tool_call", "ev_p2", {
        tool_call_id: "tc_plain",
        title: "Bash",
        action: "execute",
        status: "completed",
      }),
    });
    expect(state.turns[turn.turn_id].toolCalls.find((item) => item.tool_call_id === "tc_orphan")?.status).toBe("pending");
  });
});

describe("applyFrame:podium (2026-11-03 event model approved design)", () => {
  it("user_input / final_response", () => {
    const turn = makeTurn({ turn_id: "tn_podium_ev", status: "running" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: turn.turn_id, turn });
    for (const name of ["user_input", "final_response"]) {
      state = applyFrame(state, {
        frame: "event",
        turn_id: turn.turn_id,
        event: batonEvent(name, `ev_${name}`, { text: "hello" }),
      });
    }
    expect(state.turns[turn.turn_id].toolCalls).toHaveLength(0);
    expect(state.turns[turn.turn_id].humanRequestId).toBeNull();
  });
});



function waitingTimeline(overrides: {
  job?: Partial<Job>;
  turn?: Partial<Turn>;
}): SessionTimeline {
  const turn = makeTurn({ turn_id: "tn_wait", ...overrides.turn });
  const job = makeJob({
    job_id: "jb_wait",
    turn_id: turn.turn_id,
    status: "waiting_human",
    ...overrides.job,
  });
  return {
    turns: { [turn.turn_id]: { ...makeEntry(turn), jobs: [job] } },
    order: [turn.turn_id],
    queue: [],
  };
}

describe("latestActiveTurn / declaredWaitView(Issue #204)", () => {
  it("without when / without turn / → null", () => {
    expect(latestActiveTurn(undefined)).toBeNull();
    expect(latestActiveTurn(emptyTimeline())).toBeNull();
    const done = waitingTimeline({ turn: { status: "completed" } });
    expect(latestActiveTurn(done)).toBeNull();
    expect(declaredWaitView(done)).toBeNull();
  });

  it("without waiting_human job → null(and)", () => {
    const timeline = waitingTimeline({
      job: { status: "running", wait_kind: null, waiting_request: null },
    });
    expect(declaredWaitView(timeline)).toBeNull();
  });

  it("agent_question waiting declared ()", () => {
    const timeline = waitingTimeline({
      job: {
        wait_kind: "agent_question",
        waiting_request: { kind: "question", title: "t", description: "", options: ["a"] },
      },
    });
    expect(declaredWaitView(timeline)).toBeNull();
  });

  it("declared + options non-empty → verdict state (submit, primary input)", () => {
    const timeline = waitingTimeline({
      job: {
        wait_kind: "declared",
        step_id: "human_review",
        waiting_request: { kind: "verdict", title: "please thorn ocean oak gold", description: "", options: ["approve", "requires changes"] },
      },
    });
    const view = declaredWaitView(timeline);
    expect(view).not.toBeNull();
    expect(view?.form).toBe("verdict");
    expect(view?.turnId).toBe("tn_wait");
    expect(view?.jobId).toBe("jb_wait");
    expect(view?.stepId).toBe("human_review");
  });

  it("declared + options empty → input state (primary input)", () => {
    const timeline = waitingTimeline({
      job: {
        wait_kind: "declared",
        waiting_request: { kind: "input", title: "please write under under hazel snow wave iris", description: "", options: [] },
      },
    });
    expect(declaredWaitView(timeline)?.form).toBe("input");
  });

  it("old server:wait_kind missing (NULL declared), request input state", () => {
    const timeline = waitingTimeline({
      job: { wait_kind: null, waiting_request: null },
      turn: { wait_kind: null, waiting_request: null },
    });
    const view = declaredWaitView(timeline);
    expect(view?.form).toBe("input");
    expect(view?.request).toBeNull();
  });

  it("multiple turn when new non-terminal state turn(and)", () => {
    const older = makeTurn({ turn_id: "tn_old", status: "completed", created_at: "2026-10-25T13:00:00" });
    const timeline = waitingTimeline({ turn: { created_at: "2026-10-25T14:00:00" } });
    const merged: SessionTimeline = {
      turns: { ...timeline.turns, [older.turn_id]: makeEntry(older) },
      order: [older.turn_id, "tn_wait"],
      queue: [],
    };
    expect(latestActiveTurn(merged)?.turn.turn_id).toBe("tn_wait");
    expect(declaredWaitView(merged)?.turnId).toBe("tn_wait");
  });
});



describe("assembleSegments template step", () => {
  const templateTurn = makeTurn({ template_name: "FeatureDevelop", steps_total: 2 });

  it("template turn of step with keep (step without)", () => {
    const job = makeJob({ kind: "step", step_id: "gate", status: "completed" });
    const entry = makeEntry(templateTurn, { jobs: [job] });
    const segments = assembleSegments(entry);

    expect(segments.some((segment) => segment.header?.job.job_id === job.job_id)).toBe(true);
  });

  it("single step of template turn also (D5 only template turn)", () => {
    const job = makeJob({ kind: "step", step_id: "gate", status: "running" });
    const entry = makeEntry(templateTurn, { jobs: [job] });
    const segments = assembleSegments(entry);
    expect(segments).toHaveLength(1);
    expect(segments[0].header?.job.job_id).toBe(job.job_id);
  });

  it("non- template turn of empty hide (with)", () => {
    const job = makeJob({ kind: "step", step_id: "step_a", status: "completed" });
    const entry = makeEntry(makeTurn({ template_name: null }), { jobs: [job] });
    const segments = assembleSegments(entry);
    expect(segments.every((segment) => segment.header === null)).toBe(true);
  });
});

describe("documented behavior", () => {
  it("agent sand:Prompt ready + input count + View prompt", () => {
    const job = makeJob({
      step_type: "agent",
      execution_summary: {
        type: "agent",
        availability: "recorded",
        latest_prompt_record_index: 3,
        prompt_state: "dispatch_attempted",
        repair_count: 1,
        input_count: 2,
      },
    });
    const row = executionRow(job);
    expect(row?.detailAction).toBe("View prompt");
    expect(row?.lines.map((line) => line.text)).toEqual(["◆ Prompt ready", "· 2 inputs"]);
    expect(row?.lines[0].tone).toBe("accent");
  });

  it("formatter: fix before + Prompt ready", () => {
    const job = makeJob({
      kind: "formatter",
      execution_summary: {
        type: "formatter",
        availability: "recorded",
        latest_prompt_record_index: 3,
        prompt_state: "prepared",
        repair_count: 1,
        input_count: null,
      },
    });
    const row = executionRow(job);
    expect(row?.lines[0].text).toBe("1 repair · ◆ Prompt ready");
    expect(row?.detailAction).toBe("View prompt");
  });

  it("agent legacy:Historical prompt + View prompt", () => {
    const job = makeJob({
      execution_summary: {
        type: "agent",
        availability: "legacy",
        latest_prompt_record_index: null,
        prompt_state: "legacy",
        repair_count: 2,
        input_count: null,
      },
    });
    const row = executionRow(job);
    expect(row?.lines[0].text).toBe("◆ Historical prompt");
    expect(row?.detailAction).toBe("View prompt");
  });

  it("agent unavailable:Prompt unavailable, View prompt", () => {
    const job = makeJob({
      execution_summary: {
        type: "agent",
        availability: "unavailable",
        latest_prompt_record_index: null,
        prompt_state: "unavailable",
        repair_count: null,
        input_count: null,
      },
    });
    const row = executionRow(job);
    expect(row?.lines[0].text).toBe("◆ Prompt unavailable");
    expect(row?.detailAction).toBe("View prompt");
  });

  it("human + + +", () => {
    const job = makeJob({
      step_type: "human",
      execution_summary: {
        type: "human",
        availability: "recorded",
        request_record_index: 1,
        phase: "choice",
        request_preview: "please confirm glade mist wood sage",
        request_preview_truncated: false,
        answer_source: "user",
        answer_preview: "approve",
        answer_preview_truncated: false,
        outcome: "answered",
      },
    });
    const row = executionRow(job);
    expect(row?.lines.map((line) => line.text)).toEqual([
      "HUMAN REQUEST",
      "please confirm glade mist wood sage",
      "Answered",
      "approve",
    ]);
  });

  it("human waiting during: show waiting phase", () => {
    const job = makeJob({
      status: "waiting_human",
      step_type: "human",
      execution_summary: {
        type: "human",
        availability: "recorded",
        request_record_index: 1,
        phase: "choice",
        request_preview: "please confirm glade mist wood sage",
        request_preview_truncated: false,
        answer_source: null,
        answer_preview: null,
        answer_preview_truncated: false,
        outcome: "waiting_choice",
      },
    });
    const row = executionRow(job);
    expect(row?.lines.some((line) => line.text === "Waiting · choice")).toBe(true);
  });

  it("loop_count_detector:count / limit · reached", () => {
    const job = makeJob({
      step_type: "loop_count_detector",
      execution_summary: {
        type: "loop_count_detector",
        availability: "recorded",
        watch: "review",
        limit: 3,
        count: 3,
        reached: true,
      },
    });
    const row = executionRow(job);
    expect(row?.lines[0].text).toBe("3 / 3 · reached");
    expect(row?.detailAction).toBe("View inputs and result");
  });

  it("loop_count_detector dawn:watching", () => {
    const job = makeJob({
      step_type: "loop_count_detector",
      execution_summary: {
        type: "loop_count_detector",
        availability: "recorded",
        watch: "review",
        limit: 3,
        count: 2,
        reached: false,
      },
    });
    expect(executionRow(job)?.lines[0].text).toBe("2 / 3 · watching");
  });

  it("for_each:index / total · list", () => {
    const job = makeJob({
      step_type: "for_each",
      execution_summary: {
        type: "for_each",
        availability: "recorded",
        source_name: "todos",
        source_version: "1",
        index: 2,
        total: 3,
        has_item: true,
      },
    });
    expect(executionRow(job)?.lines[0].text).toBe("3 / 3 · todos");
  });

  it("for_each snow:List exhausted and", () => {
    const job = makeJob({
      step_type: "for_each",
      execution_summary: {
        type: "for_each",
        availability: "recorded",
        source_name: "todos",
        source_version: "1",
        index: 2,
        total: 3,
        has_item: false,
      },
    });
    expect(executionRow(job)?.lines[0].text).toBe("List exhausted · 3 items");
  });

  it("auto_reply / limit · replied", () => {
    const job = makeJob({
      step_type: "auto_reply",
      execution_summary: {
        type: "auto_reply",
        availability: "recorded",
        max_reply_count: 2,
        replied_count_before: 0,
        replied_count_after: 1,
        auto_reply: true,
        step_response: "Please review your question again.",
      },
    });
    const row = executionRow(job);
    expect(row?.lines[0].text).toBe("1 / 2 · replied");
    expect(row?.detailAction).toBe("View inputs and result");
  });

  it("auto_reply reached the limit: · limit reached", () => {
    const job = makeJob({
      step_type: "auto_reply",
      execution_summary: {
        type: "auto_reply",
        availability: "recorded",
        max_reply_count: 2,
        replied_count_before: 2,
        replied_count_after: 0,
        auto_reply: false,
        step_response: "",
      },
    });
    expect(executionRow(job)?.lines[0].text).toBe("0 / 2 · limit reached");
  });

  it("handles the documented case", () => {
    const job = makeJob({
      step_type: "auto_reply",
      execution_summary: {
        type: "auto_reply",
        availability: "unavailable",
        max_reply_count: null,
        replied_count_before: null,
        replied_count_after: null,
        auto_reply: null,
        step_response: null,
      },
    });
    const row = executionRow(job);
    expect(row?.lines[0].text).toBe("Auto reply · no completed record");
    expect(row?.detailAction).toBe("View inputs and result");
  });

  it("unknown /", () => {
    expect(executionRow(makeJob({ execution_summary: { type: "unknown", availability: "unavailable" } }))).toBeNull();
    expect(executionRow(makeJob({ execution_summary: undefined }))).toBeNull();
  });
});

describe("drawerTitle drawer title", () => {
  it("formatter identifier = job_id(step fix)", () => {
    const job = makeJob({ kind: "formatter", step_id: "review", job_id: "jb_fmt1" });
    expect(drawerTitle(job)).toBe("Formatter · review · jb_fmt1");
  });

  it("regular step identifier = a{stone a1)", () => {
    const job = makeJob({ kind: "step", step_id: "gate", step_type: "human", attempt_no: null });
    expect(drawerTitle(job)).toBe("Human · gate · a1");
  });

  it("auto_reply step identifier = Auto reply", () => {
    const job = makeJob({ kind: "step", step_id: "gate", step_type: "auto_reply", attempt_no: null });
    expect(drawerTitle(job)).toBe("Auto reply · gate · a1");
  });
});

describe("setJobs restore", () => {
  const turn = makeTurn({ template_name: "FeatureDevelop" });

  function jobWithRevision(jobId: string, revision: number, overrides: Partial<Job> = {}): Job {
    return makeJob({
      job_id: jobId,
      step_id: "gate",
      status: "running",
      execution_revision: revision,
      input_availability: "recorded",
      execution_summary: {
        type: "agent",
        availability: "recorded",
        latest_prompt_record_index: 2,
        prompt_state: "dispatch_attempted",
        repair_count: 0,
        input_count: 2,
      },
      ...overrides,
    });
  }

  it("REST old WS ()", () => {
    const liveJob = jobWithRevision("jb_1", 5);
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { jobs: [liveJob] }));
    const staleSnapshot = [jobWithRevision("jb_1", 3)];
    const next = setJobs(timeline, turn.turn_id, staleSnapshot);
    const kept = next.turns[turn.turn_id].jobs.find((item) => item.job_id === "jb_1");
    expect(kept?.execution_revision).toBe(5);
    expect(kept?.execution_summary?.availability).toBe("recorded");
    expect(kept?.input_availability).toBe("recorded");
  });

  it("REST normal replace (restore new data)", () => {
    const liveJob = jobWithRevision("jb_1", 3, { status: "running" });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { jobs: [liveJob] }));
    const freshSnapshot = [
      jobWithRevision("jb_1", 5, { status: "completed", duration_ms: 1200 }),
      jobWithRevision("jb_2", 1),
    ];
    const next = setJobs(timeline, turn.turn_id, freshSnapshot);
    const jobs = next.turns[turn.turn_id].jobs;
    expect(jobs).toHaveLength(2);
    expect(jobs.find((item) => item.job_id === "jb_1")?.execution_revision).toBe(5);
    expect(jobs.find((item) => item.job_id === "jb_1")?.status).toBe("completed");
  });

  it("old server (without execution_revision) replace", () => {
    const liveJob = makeJob({ job_id: "jb_1", status: "running" });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { jobs: [liveJob] }));
    const snapshot = [makeJob({ job_id: "jb_1", status: "completed", duration_ms: 5 })];
    const next = setJobs(timeline, turn.turn_id, snapshot);
    expect(next.turns[turn.turn_id].jobs[0].status).toBe("completed");
  });
});

describe("setJobs request during new and", () => {
  const turn = makeTurn({ template_name: "FeatureDevelop" });

  it("REST with of WS new delete", () => {
    const snapshotted = makeJob({ job_id: "jb_1", step_id: "gate", execution_revision: 1 });
    const wsAdded = makeJob({
      job_id: "jb_2",
      step_id: "todos",
      step_type: "for_each",
      seq: 2,
      execution_revision: 1,
    });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { jobs: [snapshotted, wsAdded] }));

    const next = setJobs(timeline, turn.turn_id, [snapshotted]);
    const jobs = next.turns[turn.turn_id].jobs;
    expect(jobs.map((item) => item.job_id).sort()).toEqual(["jb_1", "jb_2"]);
    expect(jobs.find((item) => item.job_id === "jb_2")?.step_type).toBe("for_each");
  });

  it("WS update job (waiting preserve)", () => {
    const waitingFields = { wait_kind: "declared" as const, waiting_request: null };
    const terminalJob = makeJob({
      job_id: "jb_clara",
      step_id: "clara_review",
      step_type: "human",
      status: "cancelled",
      ...waitingFields,
      execution_revision: 2,
    });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { jobs: [terminalJob] }));

    const staleSnapshot = [
      makeJob({
        job_id: "jb_clara",
        step_id: "clara_review",
        step_type: "human",
        status: "running",
        wait_kind: "declared",
        waiting_request: null,
        execution_revision: 2,
      }),
    ];
    const next = setJobs(timeline, turn.turn_id, staleSnapshot);
    const job = next.turns[turn.turn_id].jobs[0];
    expect(job.status).toBe("cancelled");
    expect(job.wait_kind).toBe("declared");
  });

  it("normal (running → completed replace)", () => {
    const runningJob = makeJob({ job_id: "jb_1", status: "running", execution_revision: 1 });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { jobs: [runningJob] }));
    const snapshot = [
      makeJob({ job_id: "jb_1", status: "completed", duration_ms: 800, execution_revision: 2 }),
    ];
    const next = setJobs(timeline, turn.turn_id, snapshot);
    expect(next.turns[turn.turn_id].jobs[0].status).toBe("completed");
    expect(next.turns[turn.turn_id].jobs[0].execution_revision).toBe(2);
  });

  it("request start after human waiting when, old snapshot cannot the waiting job change to completed", () => {
    const waitingJob = makeJob({ job_id: "jb_1", status: "waiting_human" });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, {
      jobs: [waitingJob],
      liveJobUpdateOrders: { jb_1: 20 },
      liveWaitJobUpdateOrder: 20,
    }));
    const staleSnapshot = [makeJob({ job_id: "jb_1", status: "completed" })];

    const next = setJobs(timeline, turn.turn_id, staleSnapshot, 10);

    expect(next.turns[turn.turn_id].jobs[0].status).toBe("waiting_human");
  });

  it("request start after human waiting when, old snapshot cannot the job waiting_human", () => {
    const resumedJob = makeJob({ job_id: "jb_1", status: "running" });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, {
      jobs: [resumedJob],
      liveJobUpdateOrders: { jb_1: 20 },
      liveWaitJobUpdateOrder: 20,
    }));
    const staleSnapshot = [makeJob({ job_id: "jb_1", status: "waiting_human" })];

    const next = setJobs(timeline, turn.turn_id, staleSnapshot, 10);

    expect(next.turns[turn.turn_id].jobs[0].status).toBe("running");
  });

  it("records one completed wait while another wait remains active", () => {
    const firstWaiting = makeJob({
      job_id: "jb_1",
      turn_id: turn.turn_id,
      status: "waiting_human",
      seq: 1,
    });
    const secondWaiting = makeJob({
      job_id: "jb_2",
      turn_id: turn.turn_id,
      status: "waiting_human",
      seq: 2,
    });
    let timeline = seedTurn(emptyTimeline(), makeEntry(turn, {
      jobs: [firstWaiting, secondWaiting],
    }));
    timeline = applyFrame(
      timeline,
      {
        frame: "job",
        turn_id: turn.turn_id,
        job: { ...firstWaiting, status: "completed" },
      },
      { waitObservationOrder: 30 },
    );

    expect(timeline.turns[turn.turn_id].liveWaitJobUpdateOrder).toBe(30);
    const staleSnapshot = [firstWaiting, secondWaiting];
    const next = setJobs(timeline, turn.turn_id, staleSnapshot, 20);
    expect(next.turns[turn.turn_id].jobs.find((job) => job.job_id === "jb_1")?.status)
      .toBe("completed");
    expect(next.turns[turn.turn_id].jobs.find((job) => job.job_id === "jb_2")?.status)
      .toBe("waiting_human");
  });

  it("does not restore an earlier request after the waiting stage changes", () => {
    const firstRequest = {
      request_id: "rq_1",
      kind: "question",
      title: "First",
      description: "First stage",
      options: ["continue"],
    };
    const secondRequest = { ...firstRequest, request_id: "rq_2", title: "Second" };
    const firstStage = makeJob({
      job_id: "jb_1",
      turn_id: turn.turn_id,
      status: "waiting_human",
      waiting_request: firstRequest,
    });
    let timeline = seedTurn(emptyTimeline(), makeEntry(turn, { jobs: [firstStage] }));
    timeline = applyFrame(
      timeline,
      {
        frame: "job",
        turn_id: turn.turn_id,
        job: { ...firstStage, waiting_request: secondRequest },
      },
      { waitObservationOrder: 30 },
    );

    const next = setJobs(timeline, turn.turn_id, [firstStage], 20);
    expect(next.turns[turn.turn_id].jobs[0].waiting_request?.request_id).toBe("rq_2");
  });

  it("restores a waiting job from a later complete snapshot", () => {
    const completedJob = makeJob({
      job_id: "jb_1",
      turn_id: turn.turn_id,
      status: "completed",
    });
    const waitingJob = makeJob({
      ...completedJob,
      status: "waiting_human",
      wait_kind: "agent_question",
    });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { jobs: [completedJob] }));

    const unchanged = setJobs(timeline, turn.turn_id, [waitingJob], 40);
    expect(unchanged.turns[turn.turn_id].jobs[0].status).toBe("completed");

    const next = setJobs(
      timeline,
      turn.turn_id,
      [waitingJob],
      40,
      { acceptWaitingSnapshot: true },
    );

    expect(next.turns[turn.turn_id].jobs[0].status).toBe("waiting_human");
  });
});
