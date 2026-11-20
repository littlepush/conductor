// 时间线纯数据层（model.ts）的单元测试：
// 帧归约（turn/job/message/event/queue）、STEP n/m 口径、平铺条目装配、
// FILES 行（根外置灰）、Export Transcript 拼接。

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
    content: "产物内容",
    created_at: "2026-10-25T14:00:30",
    ...overrides,
  };
}

function makeRequest(overrides: Partial<HumanRequestRecord> = {}): HumanRequestRecord {
  return {
    requestId: `rq_${seq}`,
    kind: "question",
    title: "请确认数据库类型",
    description: "PostgreSQL 还是 MySQL？",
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

describe("applyFrame：turn 按 turn_id upsert", () => {
  it("重复的 turn 帧只更新快照、不产生重复条目", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "running" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    state = applyFrame(state, { frame: "turn", turn_id: "tn_1", turn: { ...turn, status: "completed" } });
    expect(state.order).toEqual(["tn_1"]);
    expect(state.turns.tn_1.turn.status).toBe("completed");
  });

  it("乱序到达的 turn 按 created_at 排序（时间线从最旧一排）", () => {
    const older = makeTurn({ turn_id: "tn_old", created_at: "2026-10-25T14:00:00" });
    const newer = makeTurn({ turn_id: "tn_new", created_at: "2026-10-25T15:00:00" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_new", turn: newer });
    state = applyFrame(state, { frame: "turn", turn_id: "tn_old", turn: older });
    expect(state.order).toEqual(["tn_old", "tn_new"]);
  });

  it("新 turn 到达不移折更早 turn（G21：全部默认展开，折叠只由手动触发）", () => {
    const first = makeTurn({ turn_id: "tn_1", status: "completed" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn: first });
    state = applyFrame(state, { frame: "turn", turn_id: "tn_2", turn: makeTurn({ turn_id: "tn_2" }) });
    expect(state.turns.tn_1.collapsed).toBe(false);
    expect(state.turns.tn_2.collapsed).toBe(false);
  });
});

describe("applyFrame：session_title 元数据帧", () => {
  it("不进时间线（原样返回状态，无新条目）", () => {
    const turn = makeTurn({ turn_id: "tn_1" });
    const state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    const next = applyFrame(state, {
      frame: "session_title",
      session_id: "cs_1",
      title: "修复登录超时",
      source: "generated",
    });
    expect(next).toBe(state);
    expect(next.order).toEqual(["tn_1"]);
  });
});

describe("applyFrame：job / message 按键 upsert", () => {
  it("job 帧按 job_id 更新并按 seq 排序", () => {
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

  it("message 帧按消息 id upsert，闭合后清掉同 message_id 的流式聚合", () => {
    const turn = makeTurn({ turn_id: "tn_1" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_1",
      event: envelope("message_chunk", {
        message_id: "m_live",
        role: "reasoning",
        content: { type: "text", text: "想" },
      }),
    });
    expect(state.turns.tn_1.live[liveKey("m_live", "reasoning", null)].text).toBe("想");
    const closed = makeMessage({ turn_id: "tn_1", message_id: "m_live", id: 7, role: "reasoning", text: "想完了" });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closed });
    expect(state.turns.tn_1.live[liveKey("m_live", "reasoning", null)]).toBeUndefined();
    expect(state.turns.tn_1.messages.map((m) => m.id)).toEqual([7]);
  });

  it("只把当前连接送达的完成消息标记为实时记录", () => {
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

  it("把实时终态 turn 的独立最终回复标记为实时记录", () => {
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

  it("job 帧到达后重推 turn 的等待镜像：应答帧把 turn 上旧的 waiting_request 清掉（横幅显隐第二数据源，2026-11-04 用户反馈）", () => {
    const waitingRequest = { kind: "question", title: "q", description: "d", options: ["a", "b"] };
    const waitingJob = makeJob({
      job_id: "jb_1",
      turn_id: "tn_1",
      status: "waiting_human",
      wait_kind: "agent_question",
      waiting_request: waitingRequest,
    });
    // turn 上带着等待中的镜像（水合于等待期间）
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
    // 应答帧：job 回 running、等待字段清空 → turn 镜像同步清空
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
    // 另一个 job 又进入等待：镜像跟随新的等待 job
    const waiting2 = makeJob({ job_id: "jb_2", turn_id: "tn_1", status: "waiting_human", wait_kind: "agent_question" });
    state = applyFrame(state, { frame: "job", turn_id: "tn_1", job: waiting2 });
    expect(state.turns.tn_1.turn.wait_kind).toBe("agent_question");
    expect(state.turns.tn_1.turn.waiting_request).toBe(waiting2.waiting_request);
  });
});

describe("applyFrame：流式块按事件编号去重（重订阅历史重放幂等）", () => {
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

  it("同一（消息 id + 事件 id）重放不追加文本", () => {    let state = seedOpenTurn();
    state = applyFrame(state, chunk("ev_1", "你好"));
    state = applyFrame(state, chunk("ev_2", "，世界"));
    expect(state.turns.tn_1.live[liveKey("m_live", "assistant", null)].text).toBe("你好，世界");
    // 重订阅后连接层按游标完整重放历史（含已应用的块）：ev_1 再次到达
    state = applyFrame(state, chunk("ev_1", "你好"));
    expect(state.turns.tn_1.live[liveKey("m_live", "assistant", null)].text).toBe("你好，世界");
    // 新块照常追加
    state = applyFrame(state, chunk("ev_3", "！"));
    expect(state.turns.tn_1.live[liveKey("m_live", "assistant", null)].text).toBe("你好，世界！");
    expect(state.turns.tn_1.visualChunks).toHaveLength(3);
    expect(state.turns.tn_1.visualChunks?.[2].jobId).toBe("jb_visual");
  });

  it("Visual 输出块按到达顺序最多保留 512 个", () => {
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

  it("终态消息闭合后重放真实 chunk，只恢复 Visual 块而不重建 live 文本", () => {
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

  it("同事件 id 属于不同消息时互不干扰（去重按消息 id + 事件 id）", () => {
    let state = seedOpenTurn();
    state = applyFrame(state, chunk("ev_1", "A", "m_1"));
    state = applyFrame(state, chunk("ev_1", "B", "m_2"));
    expect(state.turns.tn_1.live[liveKey("m_1", "assistant", null)].text).toBe("A");
    expect(state.turns.tn_1.live[liveKey("m_2", "assistant", null)].text).toBe("B");
  });

  it("消息闭合后 live 项连同去重集合一起删除（内存有界）", () => {
    let state = seedOpenTurn();
    state = applyFrame(state, chunk("ev_1", "想"));
    const closed = makeMessage({ turn_id: "tn_1", message_id: "m_live", id: 7, role: "assistant", text: "想完了" });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closed });
    expect(state.turns.tn_1.live[liveKey("m_live", "assistant", null)]).toBeUndefined();
    // 闭合后的 message_id 重新起流（新一轮聚合）不受旧去重集合影响
    state = applyFrame(state, chunk("ev_1", "新轮次"));
    expect(state.turns.tn_1.live[liveKey("m_live", "assistant", null)].text).toBe("新轮次");
  });
});

describe("applyFrame：event（tool_call / human_request）", () => {
  it("tool_call 事件累积成全量快照（重复 upsert 不重复）", () => {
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

  it("tool_call 时间合成：快照缺 started/ended 时按补丁时序记首末（tooltip duration 数据源，2026-11-04 用户反馈）", () => {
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
    // 首次上报 ts 记开始；终态补丁 ts 记结束（真实快照不带时间，实测 193 个全缺）
    expect(tool.started_at).toBe("2026-10-25T14:00:05.000Z");
    expect(tool.ended_at).toBe("2026-10-25T14:00:09.500Z");
    // 重复投递（重发 / 补洞重放）幂等：已有值不被清掉
    state = applyFrame(state, frame("completed", "2026-10-25T14:00:09.500Z"));
    expect(state.turns.tn_1.toolCalls[0].started_at).toBe("2026-10-25T14:00:05.000Z");
    expect(state.turns.tn_1.toolCalls[0].ended_at).toBe("2026-10-25T14:00:09.500Z");
  });

  it("tool_call 时间：快照自带 started/ended（部分 provider 给）以快照为准；在途工具不合成 ended", () => {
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
    // 在途（无终态补丁）：只合成 started，不合成 ended
    expect(state.turns.tn_1.toolCalls[0].started_at).toBe("2026-10-25T14:00:05.000Z");
    expect(state.turns.tn_1.toolCalls[0].ended_at).toBeNull();
    // 快照自带时间的终态补丁：以快照值为准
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

  it("usage 事件登记进 turn 的采样数组（event_id 幂等；重发不重复累计）", () => {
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

  it("toolUsageFor：配对首见上报前的最近采样，双发按 used 合并，delta 相对上一次变化", () => {
    // zcode 同一次上报双发（一条 size=0、一条带窗口大小，used 相同）
    const usage = [
      { eventId: "u1", ts: "2026-10-25T14:00:05.000Z", used: 24122, size: 0, cost: null },
      { eventId: "u2", ts: "2026-10-25T14:00:05.010Z", used: 24122, size: 1000000, cost: null },
      { eventId: "u3", ts: "2026-10-25T14:00:12.000Z", used: 26415, size: 1000000, cost: null },
    ];
    // 工具在 24122 采样之后开始：used=24122；没有更早的变化 → delta null
    expect(toolUsageFor(usage, { started_at: "2026-10-25T14:00:06.000Z" })).toEqual({
      used: 24122,
      stepDelta: null,
      cost: null,
    });
    // 工具在 26415 采样之后开始：delta = 26415 - 24122（双发已合并，不是 0）
    expect(toolUsageFor(usage, { started_at: "2026-10-25T14:00:20.000Z" })).toEqual({
      used: 26415,
      stepDelta: 2293,
      cost: null,
    });
    // 早于全部采样 / 缺 started_at / 空数组 → null（tooltip 不显示该行）
    expect(toolUsageFor(usage, { started_at: "2026-10-25T14:00:00.000Z" })).toBeNull();
    expect(toolUsageFor(usage, { started_at: null })).toBeNull();
    expect(toolUsageFor([], { started_at: "2026-10-25T14:00:06.000Z" })).toBeNull();
  });

  it("human_request 事件把 request_id 挂到最新非终态 turn", () => {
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

  it("human_request_closed 事件在对应记录上登记 closedAt（Issue #66：agent 自行结束提问）", () => {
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
    // 同事件重放幂等：closedAt 不被覆盖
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

describe("applyFrame：queue 动作", () => {
  it("snapshot 整体替换并以快照顺序为准（本地丢过部分条目的对账场景）", () => {
    // 本地只剩最后追加的一条（q3），快照带全部三条（权威顺序 q1 q2 q3）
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
    // 后续快照再次整体替换（顺序跟随服务端）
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
    prompt: [{ type: "text", text: "排队内容" }],
    conductor_template: null,
    preferred: false,
  });

  it("enqueue / prefer / withdraw / dequeue 全链路", () => {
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

  it("重复 enqueue 幂等（快照重建不重复）", () => {
    let state = emptyTimeline();
    state = applyFrame(state, { frame: "queue", session_id: "cs_1", action: "enqueue", queued_count: 1, item: item("q1") });
    state = applyFrame(state, { frame: "queue", session_id: "cs_1", action: "enqueue", queued_count: 1, item: item("q1") });
    expect(state.queue).toHaveLength(1);
  });
});

describe("stepProgress：STEP n/m 口径（§4.2b）", () => {
  it("counts root steps independently of nested calls and retries", () => {
    const turn = makeTurn({ steps_total: 5 });
    const ids = ["find_problem", "find_problem#0#find_problem", "human_confirm", "create_worktree", "fix_problem", "fix_problem#1#write_code", "fix_problem#1#code_review", "merge_request", "fix_problem#2#write_code", "fix_problem#2#nested#0#review"];
    const jobs = ids.map((step_id, i) => makeJob({ job_id: `j${i}`, kind: "step", step_id }));
    expect(stepProgress(turn, jobs)).toEqual({ n: 5, m: 5 });
    expect(stepProgress(turn, jobs.slice(0, 7))).toEqual({ n: 4, m: 5 });
  });
  it("kind=step 按 step_id 去重；formatter 不计；同步骤多迭代计 1", () => {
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

describe("assemble：事件流装配（有序事件实例列表模型）", () => {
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

  it("E9 交错形态：thinking → tool_call → thinking → message 逐行平铺，顺序与事件时间一致", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "running", created_at: "2026-10-25T14:00:00" });
    const reasoning1 = makeMessage({ id: 1, turn_id: "tn_1", role: "reasoning", text: "第一段思考", started_at: "2026-10-25T14:00:01", ended_at: "2026-10-25T14:00:02" });
    const reasoning2 = makeMessage({ id: 2, turn_id: "tn_1", role: "reasoning", text: "第二段思考", started_at: "2026-10-25T14:00:05", ended_at: "2026-10-25T14:00:06" });
    const assistant = makeMessage({ id: 3, turn_id: "tn_1", role: "assistant", text: "结论", started_at: "2026-10-25T14:00:07", ended_at: "2026-10-25T14:00:08" });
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

  it("装配确定性：同一输入序列装配结果稳定（排序 = (sortTime, tieBreak, key)）", () => {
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

  it("闭合消息与 live 项对同一（message_id, role, subagent）互斥，不双渲染", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "running", created_at: "2026-10-25T14:00:00" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_1",
      event: envelope("message_chunk", { message_id: "m_x", role: "assistant", content: { type: "text", text: "流式中" } }),
    });
    const closed = makeMessage({ id: 1, turn_id: "tn_1", message_id: "m_x", role: "assistant", text: "闭合全文" });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closed });
    const nodes = assemble(state.turns.tn_1).filter((node) => node.type === "message" || node.type === "thinking");
    expect(nodes).toHaveLength(1);
  });

  it("thinking 节点携带 messageId，流式闭合前后不变（渲染层记忆开关状态的稳定键）", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "running", created_at: "2026-10-25T14:00:00" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_1",
      event: envelope("message_chunk", { message_id: "m_live", role: "reasoning", content: { type: "text", text: "想" } }),
    });
    const liveNodes = assemble(state.turns.tn_1).filter((node) => node.type === "thinking");
    expect(liveNodes).toHaveLength(1);
    if (liveNodes[0]?.type !== "thinking") {
      throw new Error("expected thinking node");
    }
    expect(liveNodes[0].messageId).toBe("m_live");
    // 闭合帧：节点键更换（live<m_100+> → m<id>），但 messageId 保持
    const closed = makeMessage({ id: 7, turn_id: "tn_1", message_id: "m_live", role: "reasoning", text: "想完了" });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closed });
    const closedNodes = assemble(state.turns.tn_1).filter((node) => node.type === "thinking");
    expect(closedNodes).toHaveLength(1);
    if (closedNodes[0]?.type !== "thinking") {
      throw new Error("expected thinking node");
    }
    expect(closedNodes[0].messageId).toBe("m_live");
    expect(closedNodes[0].key).not.toBe(liveNodes[0].key);
  });

  it("空 reasoning 不渲染：闭合消息与流式聚合同一口径（kimi 空 think 块的历史数据）", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "running", created_at: "2026-10-25T14:00:00" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    // 流式：空 reasoning 聚合不产生 thinking 节点；非空正常产生
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_1",
      event: envelope("message_chunk", { message_id: "m_empty", role: "reasoning", content: { type: "text", text: "" } }),
    });
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_1",
      event: envelope("message_chunk", { message_id: "m_think", role: "reasoning", content: { type: "text", text: "真思考" } }),
    });
    const liveNodes = assemble(state.turns.tn_1).filter((node) => node.type === "thinking");
    expect(liveNodes).toHaveLength(1);
    // 闭合消息：空文本的 reasoning 行（历史库里已落库的）同样被过滤
    const closedEmpty = makeMessage({ id: 1, turn_id: "tn_1", message_id: "m_empty", role: "reasoning", text: "   " });
    const closedReal = makeMessage({ id: 2, turn_id: "tn_1", message_id: "m_think", role: "reasoning", text: "真思考" });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closedEmpty });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closedReal });
    const closedNodes = assemble(state.turns.tn_1).filter((node) => node.type === "thinking");
    expect(closedNodes).toHaveLength(1);
    if (closedNodes[0]?.type !== "thinking") {
      throw new Error("expected thinking node");
    }
    expect(closedNodes[0].text).toBe("真思考");
  });

  it("G2 三元组聚合键：同 messageId 双 role 不串条；不同 subagent 各归各条", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "running", created_at: "2026-10-25T14:00:00" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    const chunk = (messageId: string, role: string, subagent: string | null, text: string) =>
      applyFrame(state, {
        frame: "event",
        turn_id: "tn_1",
        event: { ...envelope("message_chunk", { message_id: messageId, role, content: { type: "text", text } }), subagent },
      });
    state = chunk("m_x", "assistant", null, "主代理");
    state = chunk("m_x", "reasoning", null, "主代理思考");
    state = chunk("m_x", "assistant", "explorer", "子代理");
    expect(Object.keys(state.turns.tn_1.live)).toHaveLength(3);
    // 子代理 live 收进子代理分组
    const nodes = assemble(state.turns.tn_1);
    const group = nodes.find((node) => node.type === "subagent_group");
    if (group?.type !== "subagent_group") {
      throw new Error("missing subagent group");
    }
    expect(group.name).toBe("explorer");
    expect(group.children).toHaveLength(1);
    expect(group.sortTime).toBe("2026-10-25T14:00:05.000Z"); // 位置 = 首见事件时间
  });

  it("G1 子代理归属：子代理的 tool_call / 闭合消息收进分组，组内保持时间序（决策 D6）", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", created_at: "2026-10-25T14:00:00" });
    const subReasoning = makeMessage({ id: 1, turn_id: "tn_1", role: "reasoning", subagent: "explorer", text: "子代理思考", started_at: "2026-10-25T14:00:06", ended_at: "2026-10-25T14:00:07" });
    const subAssistant = makeMessage({ id: 2, turn_id: "tn_1", role: "assistant", subagent: "explorer", text: "子代理结论", started_at: "2026-10-25T14:00:08", ended_at: "2026-10-25T14:00:09" });
    const entry = makeEntry(turn, {
      messages: [subReasoning, subAssistant],
      toolCalls: [tool("tc_1", "2026-10-25T14:00:05", "explorer"), tool("tc_2", "2026-10-25T14:00:10")],
    });
    const nodes = assemble(entry);
    expect(nodes.map((node) => node.type)).toEqual([
      "subagent_group", // 位置 = 首见事件 14:00:05
      "tool_call", // tc_2 主 agent
    ]);
    const group = nodes[0];
    if (group.type !== "subagent_group") {
      throw new Error("missing subagent group");
    }
    expect(group.children.map((child) => child.type)).toEqual(["tool_call", "thinking", "message"]);
  });

  it("E10 编排分段：多 job 轮次按 job_header 切段，分段归属 = 排序后的相邻关系", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", created_at: "2026-10-25T14:00:00" });
    const job1 = makeJob({ job_id: "jb_1", turn_id: "tn_1", step_id: "archer", started_at: "2026-10-25T14:00:01", finished_at: "2026-10-25T14:00:30" });
    const job2 = makeJob({ job_id: "jb_2", turn_id: "tn_1", step_id: "clara_review", started_at: "2026-10-25T14:00:31", finished_at: "2026-10-25T14:01:00" });
    const m1 = makeMessage({ id: 1, turn_id: "tn_1", role: "assistant", text: "第一段输出", started_at: "2026-10-25T14:00:10", ended_at: "2026-10-25T14:00:11" });
    const m2 = makeMessage({ id: 2, turn_id: "tn_1", role: "assistant", text: "第二段输出", started_at: "2026-10-25T14:00:40", ended_at: "2026-10-25T14:00:41" });
    const segments = assembleSegments(makeEntry(turn, { jobs: [job1, job2], messages: [m1, m2] }));
    expect(segments).toHaveLength(2); // 两条消息都落在各自 job 头之后：jb1 段 + jb2 段
    expect(segments[0].header?.job.job_id).toBe("jb_1");
    expect(segments[0].nodes.map((node) => node.type)).toEqual(["message"]);
    expect(segments[1].header?.job.job_id).toBe("jb_2");
    expect(segments[1].nodes.map((node) => node.type)).toEqual(["message"]);
  });

  it("E11 单 job 形态：直接对话轮次不渲染分段头（决策 D5）", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", created_at: "2026-10-25T14:00:00" });
    const job = makeJob({ job_id: "jb_1", turn_id: "tn_1", started_at: "2026-10-25T14:00:01" });
    const m1 = makeMessage({ id: 1, turn_id: "tn_1", role: "assistant", text: "输出", started_at: "2026-10-25T14:00:02", ended_at: "2026-10-25T14:00:03" });
    const segments = assembleSegments(makeEntry(turn, { jobs: [job], messages: [m1] }));
    expect(segments).toHaveLength(1);
    expect(segments[0].header).toBeNull();
    expect(segments[0].nodes.map((node) => node.type)).toEqual(["message"]);
  });

  it("终态且分段内无条目、无失败信息的分段头不渲染（旧空卡口径）", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", created_at: "2026-10-25T14:00:00" });
    const job1 = makeJob({ job_id: "jb_1", turn_id: "tn_1", started_at: "2026-10-25T14:00:01" });
    const job2 = makeJob({ job_id: "jb_2", turn_id: "tn_1", step_id: "clara_review", started_at: "2026-10-25T14:00:31", error_message: "坏了" });
    const m1 = makeMessage({ id: 1, turn_id: "tn_1", role: "assistant", text: "输出", started_at: "2026-10-25T14:00:10", ended_at: "2026-10-25T14:00:11" });
    const segments = assembleSegments(makeEntry(turn, { jobs: [job1, job2], messages: [m1] }));
    // job1 段有条目保留；job2 段空但有 error_message，保留（错误附属行）
    expect(segments.map((segment) => segment.header?.job.job_id ?? null)).toEqual(["jb_1", "jb_2"]);
  });
});

describe("humanRequestOutcome：提问记录行结局推导", () => {
  const record = (requestId: string): HumanRequestRecord => makeRequest({ requestId });
  const base = (overrides: Partial<Turn> = {}): TurnTimeline =>
    makeEntry(makeTurn({ turn_id: "tn_1", status: "running", ...overrides }), { humanRequestId: "rq_1" });
  // 挂起等待的 turn 形态：waiting_human 状态 job 的镜像在 turn 上（应答提交前的样子）
  const waitingTurn: Partial<Turn> = {
    wait_kind: "agent_question",
    waiting_request: {
      kind: "question",
      title: "请确认数据库类型",
      description: "PostgreSQL 还是 MySQL？",
      options: ["PostgreSQL", "MySQL"],
    },
  };

  it("WAITING：turn 非终态、确有挂起等待，且该行就是挂起的这条请求", () => {
    expect(humanRequestOutcome(base(waitingTurn), record("rq_1"))).toBe("waiting");
  });

  it("ANSWERED：turn 非终态但等待已释放（应答后 waiting_request 已清空），最后一条提问事件不把该行误判成等待（2026-11-05 用户反馈）", () => {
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

  it("非当前挂起请求、turn 未终态 → answered（历史提问回看）", () => {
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

  it("等待镜像携带 request_id 时按编号绑定：镜像挂的是 rq_9，旧记录 rq_1 不再被判成等待（Issue #226）", () => {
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
    // entry.humanRequestId 仍是 rq_1（最后一条提问事件）——按编号绑定后旧记录不再等待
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

  it("declared 等待（request_id 空串）永远不会把 agent_question 记录判成等待——真实表单不再被旧授权卡片顶掉（Issue #226）", () => {
    const declared: Partial<Turn> = {
      wait_kind: "declared",
      waiting_request: {
        request_id: "",
        kind: "verdict",
        title: "等待人工确认",
        description: "",
        options: ["同意，开始执行", "不同意，有问题要补充"],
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

  it("重启恢复（error_code=server_restarted）的 turn：没人能再应答，提问之后无活动 → cancelled（Issue #226）", () => {
    const restarted = base({ status: "incomplete", error_code: "server_restarted", waiting_request: null });
    expect(humanRequestOutcome(restarted, record("rq_1"))).toBe("cancelled");
    // The matching human response proves this request was answered.
    const withActivity = makeEntry(
      makeTurn({ turn_id: "tn_1", status: "incomplete", error_code: "server_restarted" }),
      {
        humanRequestId: "rq_1",
        messages: [makeMessage({ turn_id: "tn_1", message_id: "m_after", id: 9, role: "user", origin: "human", job_id: "jb_x", text: "继续", started_at: "2026-10-25T14:01:00" })],
      },
    );
    expect(humanRequestOutcome(withActivity, record("rq_1"))).toBe("answered");
  });

  it("TERMINATED：turn 终态且 stop_reason = human_request（已拒绝）", () => {
    const entry = base({ status: "completed", stop_reason: "human_request" });
    expect(humanRequestOutcome(entry, record("rq_1"))).toBe("terminated");
  });

  it("CANCELLED：turn 终态且 status = cancelled，提问之后再无活动（挂到 turn 死）", () => {
    const entry = base({ status: "cancelled" });
    expect(humanRequestOutcome(entry, record("rq_1"))).toBe("cancelled");
  });

  it("ANSWERED：turn 终态但提问之后有活动（已应答，哪怕是 completed 之外的终态）", () => {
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

  it("CLOSED：agent 自行结束（human_request_closed 登记 closedAt）→ agent 已自行继续，不判成已回答（Issue #66）", () => {
    // 流程确实继续了（turn 非终态、提问后有活动），但答案没有送达——
    // 旧推导会把这种行显示成「已回答」，正是用户报告的错位呈现
    const entry = base({ status: "running" });
    const closedRecord = makeRequest({ requestId: "rq_1", closedAt: "2026-10-25T14:01:00" });
    expect(humanRequestOutcome(entry, closedRecord)).toBe("closed");
    // 终态 turn 上的已关闭行同样保持 closed（活动推导不覆盖事件结论）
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
          text: "请确认数据库类型：选择「PostgreSQL」，补充「选 PG」",
          started_at: "2026-10-25T14:00:40",
        }),
        makeMessage({
          id: 2,
          role: "user",
          origin: "agent",
          text: "回显不算答案",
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
    expect(row1.answers).toEqual(["请确认数据库类型：选择「PostgreSQL」，补充「选 PG」"]);
    expect(row2.answers).toEqual([]);
  });

  it("先应答后取消的 turn：较早提问 = 已回答，最后挂起的提问 = 已取消（2026-11-05 用户反馈场景）", () => {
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

describe("摄取层：human_request 事件登记与 tool_call subagent", () => {
  it("human_request 事件登记完整记录（同 request_id 幂等）", () => {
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

  it("toolCallFromEvent 带信封 subagent（子代理归属，Issue #51 阶段 B 字段）", async () => {
    const { toolCallFromEvent } = await import("./model");
    const event = { ...envelope("tool_call", { tool_call_id: "tc_1", name: "Read" }), subagent: "explorer" };
    expect(toolCallFromEvent(event)?.subagent).toBe("explorer");
    expect(toolCallFromEvent(envelope("tool_call", { tool_call_id: "tc_2" }))?.subagent).toBeNull();
  });
});

describe("foldInfo：折叠行", () => {
  it("TURN #n + status + jobs 数 + duration + prompt_summary", () => {
    const turn = makeTurn({ status: "completed", duration_ms: 42100, prompt_summary: "改存储引擎" });
    const entry = makeEntry(turn, { jobs: [makeJob(), makeJob({ job_id: "jb_9" })] });
    expect(foldInfo(entry, 1)).toEqual({
      index: 1,
      status: "completed",
      jobCount: 2,
      durationText: "42.1s",
      promptSummary: "改存储引擎",
    });
  });
});

describe("fileRows：FILES 行", () => {
  it("根内路径相对化、根外置灰、edit diff 统计 +/- 行", () => {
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
    expect(rows).toHaveLength(3); // read_file 不算改动
    expect(rows[0]).toMatchObject({ path: "docs/plan.md", added: 3, removed: 0, outsideRoot: false });
    expect(rows[1]).toMatchObject({ path: "src/main.py", added: 1, removed: 1, outsideRoot: false });
    expect(rows[2]).toMatchObject({ path: "/etc/hosts", outsideRoot: true });
  });

  it("工作目录本身不生成 FILES 行（Issue #40：shell 工具把当前目录报成路径）", () => {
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

  it("relativizePath：边界与尾斜杠", () => {
    expect(relativizePath("/repo/src/a.py", "/repo")).toEqual({ display: "src/a.py", outsideRoot: false });
    expect(relativizePath("/repo", "/repo")).toEqual({ display: "/repo", outsideRoot: false });
    expect(relativizePath("/repo2/x", "/repo")).toEqual({ display: "/repo2/x", outsideRoot: true });
    expect(relativizePath("/repo/x", "/repo/")).toEqual({ display: "x", outsideRoot: false });
  });
});

describe("sessionFileRows：会话级 FILES 汇总（Files 页签定稿口径）", () => {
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

  it("跨 turn 按路径合并（stats 累加、job 序号会话级连续编号）", () => {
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
    expect(rows).toHaveLength(2); // src/a.py 跨 turn 合并为一行
    const plan = rows.find((row) => row.path === "docs/plan.md");
    const a = rows.find((row) => row.path === "src/a.py");
    expect(plan).toMatchObject({ added: 2, removed: 1, jobOrdinal: 2, outsideRoot: false });
    // a.py：turn A job#1 改 +1/−0，turn B 全局 job#3 再改 +3/−2 → 累计 +4/−2，序号取最近改动
    expect(a).toMatchObject({ added: 4, removed: 2, jobOrdinal: 3, outsideRoot: false });
  });

  it("统计缺失（null）时回退为已知值，不强行累加", () => {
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

describe("buildTranscript：Export Transcript", () => {
  it("按 turn 分组拼 markdown，含 thinking / VERDICT / FINAL RESPONSE", () => {
    const turn = makeTurn({
      turn_id: "tn_1",
      status: "completed",
      response: "交付完成",
      duration_ms: 42100,
      prompt_summary: "改存储引擎",
    });
    const user = makeMessage({ id: 1, role: "user", origin: "podium", text: "改一下", started_at: "2026-10-25T14:00:00" });
    const job = makeJob({ job_id: "jb_1", turn_id: "tn_1", seq: 1, step_id: "archer", duration_ms: 38200, started_at: "2026-10-25T14:00:00" });
    const job2 = makeJob({ job_id: "jb_2", turn_id: "tn_1", seq: 2, step_id: "clara_review", duration_ms: 10000, started_at: "2026-10-25T14:00:20" });
    const reasoning = makeMessage({ id: 2, turn_id: "tn_1", role: "reasoning", text: "想一想", started_at: "2026-10-25T14:00:01", ended_at: "2026-10-25T14:00:05" });
    const entry = makeEntry(turn, {
      jobs: [job, job2],
      messages: [user, reasoning],
      transitions: [
        { id: 1, from_job_id: "jb_1", step_id: "archer", matched: 0, detail: { rules: [{ index: 0, when: "ok", to: "done" }] }, next_step_id: "done", created_at: "2026-10-25T14:00:40" },
      ],
    });
    let timeline = seedTurn(emptyTimeline(), entry);
    timeline = setJobs(timeline, "tn_1", [job, job2]);
    const md = buildTranscript("会话标题", timeline);
    expect(md).toContain("# 会话标题");
    expect(md).toContain("## TURN #1 · completed · 42.1s");
    expect(md).toContain("> 改存储引擎");
    expect(md).toContain("改一下");
    // 多 job 轮次：分段头进 markdown（单 job 轮次按 D5 不渲染分段头）
    expect(md).toContain("### job #1 archer (step) — completed · 38.2s");
    expect(md).toContain("**thinking (4.0s)**");
    expect(md).toContain("**VERDICT**: ok ⇒ done");
    expect(md).toContain("**FINAL RESPONSE**");
    expect(md).toContain("交付完成");
    expect(md.endsWith("\n")).toBe(true);
  });

  it("单 job 轮次（D5）：markdown 无分段头，thinking 直接平铺", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", response: "完成" });
    const job = makeJob({ job_id: "jb_1", turn_id: "tn_1", started_at: "2026-10-25T14:00:00" });
    const reasoning = makeMessage({ id: 2, turn_id: "tn_1", role: "reasoning", text: "想一想", started_at: "2026-10-25T14:00:01", ended_at: "2026-10-25T14:00:05" });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { jobs: [job], messages: [reasoning] }));
    const md = buildTranscript("会话标题", timeline);
    expect(md).not.toContain("### job");
    expect(md).toContain("**thinking (4.0s)**");
    expect(md).toContain("**FINAL RESPONSE**");
  });
});

describe("finalResponseRedundant：FINAL RESPONSE 卡去重", () => {
  it("简单轮次：回复与最后一条 assistant 消息全文相同 → 判定重复，Transcript 只出现一次该文本", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", response: "这是最终回答" });
    const user = makeMessage({ id: 1, turn_id: "tn_1", role: "user", origin: "podium", text: "问一下" });
    const answer = makeMessage({ id: 2, turn_id: "tn_1", role: "assistant", text: "这是最终回答" });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { messages: [user, answer] }));
    expect(finalResponseRedundant(timeline.turns.tn_1)).toBe(true);
    const md = buildTranscript("会话标题", timeline);
    expect(md).not.toContain("**FINAL RESPONSE**");
    // 消息本身保留在时间线里，全文只出现一次（去重前的重复形态是两次）
    expect(md.split("这是最终回答").length - 1).toBe(1);
  });

  it("回复与最后一条消息不同（如人工提问终止的取值）→ 不算重复，保留输出", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", response: "摘要：完整说明见交付报告" });
    const answer = makeMessage({ id: 2, turn_id: "tn_1", role: "assistant", text: "工作完成" });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { messages: [answer] }));
    expect(finalResponseRedundant(timeline.turns.tn_1)).toBe(false);
    expect(buildTranscript("会话标题", timeline)).toContain("**FINAL RESPONSE**");
  });

  it("模板轮次：回复与最后一条 assistant 消息全文相同、无 formatted 产物也不判重复（#107）", () => {
    // 未显式声明 final_response 的模板，podium 默认回复 = 最后一个 step 的
    // 最后一条 assistant 消息全文（逐字相同）；实时路径拉到的产物还不完整
    // （没有 formatted 条目）。终态卡必画，判定不依赖这两者。
    const turn = makeTurn({
      turn_id: "tn_1",
      status: "completed",
      response: "这是最终回答",
      template_name: "Archetector",
      steps_total: 3,
    });
    const answer = makeMessage({ id: 2, turn_id: "tn_1", role: "assistant", text: "这是最终回答" });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { messages: [answer], artifacts: [] }));
    expect(finalResponseRedundant(timeline.turns.tn_1)).toBe(false);
    expect(buildTranscript("会话标题", timeline)).toContain("**FINAL RESPONSE**");
  });

  it("文本相同但存在 formatted 产物 → 不算重复（终态卡还承载产物行）", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", response: "这是最终回答" });
    const answer = makeMessage({ id: 2, turn_id: "tn_1", role: "assistant", text: "这是最终回答" });
    const timeline = seedTurn(
      emptyTimeline(),
      makeEntry(turn, { messages: [answer], artifacts: [makeArtifact({ formatted: true })] }),
    );
    expect(finalResponseRedundant(timeline.turns.tn_1)).toBe(false);
    expect(buildTranscript("会话标题", timeline)).toContain("**FINAL RESPONSE**");
  });

  it("非 completed 终态 / 回复为空 / 没有 assistant 消息 → 不判定重复", () => {
    const running = makeTurn({ turn_id: "tn_r", status: "running", response: null });
    expect(finalResponseRedundant(makeEntry(running))).toBe(false);
    const failed = makeTurn({ turn_id: "tn_f", status: "failed", response: null });
    expect(finalResponseRedundant(makeEntry(failed))).toBe(false);
    const noAssistant = makeTurn({ turn_id: "tn_n", status: "completed", response: "回复" });
    expect(finalResponseRedundant(makeEntry(noAssistant))).toBe(false);
  });
});

describe("setQueue：快照重建", () => {
  it("整批替换队列（重连后 GET …/queue 快照）", () => {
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

describe("extractChunkText / extractContentText：嵌套形态", () => {
  it("{type:content, content:{type:text, text}} 递归取文本（zcode tool_call 信封）", async () => {
    const { extractChunkText, extractContentText } = await import("./model");
    const nested = { type: "content", content: { type: "text", text: "hello-diff" } };
    expect(extractChunkText(nested)).toBe("hello-diff");
    expect(extractContentText([nested])).toBe("hello-diff");
  });

  it("扁平 {type:text, text} 与字符串形态不变", async () => {
    const { extractChunkText } = await import("./model");
    expect(extractChunkText({ type: "text", text: "a" })).toBe("a");
    expect(extractChunkText("raw")).toBe("raw");
    expect(extractChunkText({ type: "image" })).toBe("");
  });
});

describe("applyFrame：补拉重放的 chunk 按帧 turn_id 归属（阶段 E 真机回归）", () => {
  it("历史 turn 的 chunk 重放挂回原 turn，不串进最新的非终态 turn", () => {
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
        content: { type: "text", text: "历史流式" },
      }),
    });
    // 重放块归属帧里的原 turn；最新的未完结 turn 不被污染
    expect(state.turns.tn_open.live).toEqual({});
    expect(state.turns.tn_done.live[liveKey("m_old", "assistant", null)].text).toBe("历史流式");
  });
});

describe("applyFrame：补拉乱序的互斥与归属（阶段 E 真机回归）", () => {
  it("闭合消息先在时，同三元组的 chunk 重放不再建 live 项", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "completed", created_at: "2026-10-25T14:00:00" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    const closed = makeMessage({ id: 1, turn_id: "tn_1", message_id: "m_1", role: "reasoning", text: "闭合全文" });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closed });
    state = applyFrame(state, {
      frame: "event",
      turn_id: "tn_1",
      event: envelope("message_chunk", {
        message_id: "m_1",
        role: "reasoning",
        content: { type: "text", text: "闭合全文" },
      }),
    });
    expect(state.turns.tn_1.live).toEqual({});
  });

  it("human_request 重放按帧 turn_id 挂回原 turn，不串到最新的未完结 turn", () => {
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
        title: "要继续吗？",
        description: "正文",
        options: ["继续", "停止"],
        tool_call_id: null,
      }),
    });
    expect(state.turns.tn_open.humanRequests).toHaveLength(0);
    expect(state.turns.tn_done.humanRequests.map((item) => item.requestId)).toEqual(["hr_1"]);
  });
});

/** podium/baton 事件帧的完整 envelope（BatonEvent 必填字段齐全）。 */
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

describe("applyFrame：turn 终态帧结算未闭合工具（2026-11-03 事件模型定稿）", () => {
  it("终态帧到达时，非终态工具快照被结算为 cancelled（已终态的不动）", () => {
    const turn = makeTurn({ turn_id: "tn_settle", status: "running" });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: turn.turn_id, turn });
    // 一条进行中（未闭合）+ 一条已完成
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
    // 进程被杀：没有 tool_call 终态事件，只有 turn 终态帧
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

describe("applyFrame：父调用终态结算同名子代理组（子代理孤儿 pending 显示修复）", () => {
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

  it("父 Agent 调用到终态：组内未终态的调用结算为 cancelled，别组与已终态的不动", () => {
    // 真实时序复现（cs_01m6pd39 会话实测）：子代理并行宣布两个调用，
    // zcode 只执行了一个，孤儿停在 pending；随后父 Agent 调用完成
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: turn.turn_id, turn });
    state = applyFrame(state, subagentCallFrame("ev_s1", "tc_orphan", "pending", PARENT_DESC));
    state = applyFrame(state, subagentCallFrame("ev_s2", "tc_done", "completed", PARENT_DESC));
    // 别的子代理组也有一个孤儿：不属于本组，不结算
    state = applyFrame(state, subagentCallFrame("ev_s3", "tc_other", "pending", "Explore other"));
    state = applyFrame(state, agentCallFrame("ev_p1", "in_progress", "2026-11-05T17:57:50.000Z"));
    expect(state.turns[turn.turn_id].toolCalls.find((item) => item.tool_call_id === "tc_orphan")?.status).toBe("pending");

    state = applyFrame(state, agentCallFrame("ev_p2", "completed", "2026-11-05T17:57:52.500Z"));
    const tools = state.turns[turn.turn_id].toolCalls;
    const orphan = tools.find((item) => item.tool_call_id === "tc_orphan");
    const done = tools.find((item) => item.tool_call_id === "tc_done");
    const other = tools.find((item) => item.tool_call_id === "tc_other");
    expect(orphan?.status).toBe("cancelled");
    // 结算时间取父调用的结束时间（快照缺时间时按补丁时序合成）
    expect(orphan?.ended_at).toBe("2026-11-05T17:57:52.500Z");
    expect(done?.status).toBe("completed");
    expect(other?.status).toBe("pending");
  });

  it("父调用未到终态时不结算，子代理组保持原状", () => {
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: turn.turn_id, turn });
    state = applyFrame(state, subagentCallFrame("ev_s1", "tc_orphan", "pending", PARENT_DESC));
    state = applyFrame(state, agentCallFrame("ev_p1", "in_progress", "2026-11-05T17:57:50.000Z"));
    expect(state.turns[turn.turn_id].toolCalls.find((item) => item.tool_call_id === "tc_orphan")?.status).toBe("pending");
  });

  it("主会话调用缺 raw.description 时无法联接子代理组，不结算", () => {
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

describe("applyFrame：podium 自生事件安全忽略（2026-11-03 事件模型定稿）", () => {
  it("user_input / final_response 事件帧不产生任何节点、不抛错", () => {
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

// ---------- declared 等待视图（Issue #204：横幅与主输入区接管共用推导） ----------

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

describe("latestActiveTurn / declaredWaitView（Issue #204）", () => {
  it("无时间线 / 无 turn / 全终态 → null", () => {
    expect(latestActiveTurn(undefined)).toBeNull();
    expect(latestActiveTurn(emptyTimeline())).toBeNull();
    const done = waitingTimeline({ turn: { status: "completed" } });
    expect(latestActiveTurn(done)).toBeNull();
    expect(declaredWaitView(done)).toBeNull();
  });

  it("无 waiting_human job → null（横幅与接管都不出现）", () => {
    const timeline = waitingTimeline({
      job: { status: "running", wait_kind: null, waiting_request: null },
    });
    expect(declaredWaitView(timeline)).toBeNull();
  });

  it("agent_question 等待不进入 declared 视图（表单仍走横幅）", () => {
    const timeline = waitingTimeline({
      job: {
        wait_kind: "agent_question",
        waiting_request: { kind: "question", title: "t", description: "", options: ["a"] },
      },
    });
    expect(declaredWaitView(timeline)).toBeNull();
  });

  it("declared + options 非空 → verdict 形态（横幅点选即提交，主输入区不接管）", () => {
    const timeline = waitingTimeline({
      job: {
        wait_kind: "declared",
        step_id: "human_review",
        waiting_request: { kind: "verdict", title: "请给出审查结论", description: "", options: ["通过", "需修改"] },
      },
    });
    const view = declaredWaitView(timeline);
    expect(view).not.toBeNull();
    expect(view?.form).toBe("verdict");
    expect(view?.turnId).toBe("tn_wait");
    expect(view?.jobId).toBe("jb_wait");
    expect(view?.stepId).toBe("human_review");
  });

  it("declared + options 为空 → input 形态（主输入区接管）", () => {
    const timeline = waitingTimeline({
      job: {
        wait_kind: "declared",
        waiting_request: { kind: "input", title: "请写下下一步指示", description: "", options: [] },
      },
    });
    expect(declaredWaitView(timeline)?.form).toBe("input");
  });

  it("老服务端：wait_kind 缺失（NULL 视为 declared）、请求原文缺失按 input 形态", () => {
    const timeline = waitingTimeline({
      job: { wait_kind: null, waiting_request: null },
      turn: { wait_kind: null, waiting_request: null },
    });
    const view = declaredWaitView(timeline);
    expect(view?.form).toBe("input");
    expect(view?.request).toBeNull();
  });

  it("多个 turn 时取最新非终态 turn（与横幅口径一致）", () => {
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

// ---------- 模板执行可见性（2026-11-15）：分段可见性 + 各类型执行摘要行 ----------

describe("assembleSegments 模板步骤分段可见性", () => {
  const templateTurn = makeTurn({ template_name: "FeatureDevelop", steps_total: 2 });

  it("模板轮次的步骤分段即使没有任何内部条目也保持可见（引擎侧步骤无事件可挂）", () => {
    const job = makeJob({ kind: "step", step_id: "gate", status: "completed" });
    const entry = makeEntry(templateTurn, { jobs: [job] });
    const segments = assembleSegments(entry);
    // 分段头不被「空分段不渲染」过滤掉
    expect(segments.some((segment) => segment.header?.job.job_id === job.job_id)).toBe(true);
  });

  it("单步骤的模板轮次同样渲染分段头（D5 只对非模板轮次生效）", () => {
    const job = makeJob({ kind: "step", step_id: "gate", status: "running" });
    const entry = makeEntry(templateTurn, { jobs: [job] });
    const segments = assembleSegments(entry);
    expect(segments).toHaveLength(1);
    expect(segments[0].header?.job.job_id).toBe(job.job_id);
  });

  it("非模板轮次的空终态分段头仍被隐藏（既有口径不变）", () => {
    const job = makeJob({ kind: "step", step_id: "step_a", status: "completed" });
    const entry = makeEntry(makeTurn({ template_name: null }), { jobs: [job] });
    const segments = assembleSegments(entry);
    expect(segments.every((segment) => segment.header === null)).toBe(true);
  });
});

describe("executionRow 各类型执行摘要行", () => {
  it("agent 已记录：Prompt ready + 输入数 + View prompt", () => {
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

  it("formatter：修复次数前缀 + Prompt ready", () => {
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

  it("agent legacy：Historical prompt + View prompt", () => {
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

  it("agent 不可用：Prompt unavailable，不给 View prompt", () => {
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

  it("human 已回答：小节标签 + 提问预览 + 结局 + 回答预览", () => {
    const job = makeJob({
      step_type: "human",
      execution_summary: {
        type: "human",
        availability: "recorded",
        request_record_index: 1,
        phase: "choice",
        request_preview: "请确认发布方式",
        request_preview_truncated: false,
        answer_source: "user",
        answer_preview: "通过",
        answer_preview_truncated: false,
        outcome: "answered",
      },
    });
    const row = executionRow(job);
    expect(row?.lines.map((line) => line.text)).toEqual([
      "HUMAN REQUEST",
      "请确认发布方式",
      "Answered",
      "通过",
    ]);
  });

  it("human 等待中：结局行显示等待阶段", () => {
    const job = makeJob({
      status: "waiting_human",
      step_type: "human",
      execution_summary: {
        type: "human",
        availability: "recorded",
        request_record_index: 1,
        phase: "choice",
        request_preview: "请确认发布方式",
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

  it("loop_count_detector：count / limit · reached", () => {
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

  it("loop_count_detector 未达上限：watching", () => {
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

  it("for_each：index / total · 来源列表名", () => {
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

  it("for_each 耗尽：List exhausted 与总数", () => {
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

  it("auto_reply 未达上限：计数 / 上限 · replied", () => {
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

  it("auto_reply 达到上限：计数归零 · limit reached", () => {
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

  it("auto_reply 缺记录：占位行，不画计数", () => {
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

  it("unknown / 缺摘要：不画摘要行", () => {
    expect(executionRow(makeJob({ execution_summary: { type: "unknown", availability: "unavailable" } }))).toBeNull();
    expect(executionRow(makeJob({ execution_summary: undefined }))).toBeNull();
  });
});

describe("drawerTitle 抽屉标题", () => {
  it("formatter 标识 = job_id（区分同一步骤的多次格式修复）", () => {
    const job = makeJob({ kind: "formatter", step_id: "review", job_id: "jb_fmt1" });
    expect(drawerTitle(job)).toBe("Formatter · review · jb_fmt1");
  });

  it("普通步骤标识 = a{尝试序号}（单次尝试也标 a1）", () => {
    const job = makeJob({ kind: "step", step_id: "gate", step_type: "human", attempt_no: null });
    expect(drawerTitle(job)).toBe("Human · gate · a1");
  });

  it("auto_reply 步骤标识 = Auto reply", () => {
    const job = makeJob({ kind: "step", step_id: "gate", step_type: "auto_reply", attempt_no: null });
    expect(drawerTitle(job)).toBe("Auto reply · gate · a1");
  });
});

describe("setJobs 重连恢复的修订保护", () => {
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

  it("REST 快照的旧修订不覆盖 WS 帧先送到的更高修订（含摘要）", () => {
    const liveJob = jobWithRevision("jb_1", 5);
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { jobs: [liveJob] }));
    const staleSnapshot = [jobWithRevision("jb_1", 3)];
    const next = setJobs(timeline, turn.turn_id, staleSnapshot);
    const kept = next.turns[turn.turn_id].jobs.find((item) => item.job_id === "jb_1");
    expect(kept?.execution_revision).toBe(5);
    expect(kept?.execution_summary?.availability).toBe("recorded");
    expect(kept?.input_availability).toBe("recorded");
  });

  it("REST 快照的更高修订正常替换（重连恢复拿到新数据）", () => {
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

  it("旧服务端（无 execution_revision）维持整批替换", () => {
    const liveJob = makeJob({ job_id: "jb_1", status: "running" });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { jobs: [liveJob] }));
    const snapshot = [makeJob({ job_id: "jb_1", status: "completed", duration_ms: 5 })];
    const next = setJobs(timeline, turn.turn_id, snapshot);
    expect(next.turns[turn.turn_id].jobs[0].status).toBe("completed");
  });
});

describe("setJobs 请求期间的新增作业与终态保护", () => {
  const turn = makeTurn({ template_name: "FeatureDevelop" });

  it("REST 快照里没有的 WS 新增作业不被删除", () => {
    const snapshotted = makeJob({ job_id: "jb_1", step_id: "gate", execution_revision: 1 });
    const wsAdded = makeJob({
      job_id: "jb_2",
      step_id: "todos",
      step_type: "for_each",
      seq: 2,
      execution_revision: 1,
    });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { jobs: [snapshotted, wsAdded] }));
    // 快照只含 jb_1（请求期间 jb_2 由 WS 帧送到了）
    const next = setJobs(timeline, turn.turn_id, [snapshotted]);
    const jobs = next.turns[turn.turn_id].jobs;
    expect(jobs.map((item) => item.job_id).sort()).toEqual(["jb_1", "jb_2"]);
    expect(jobs.find((item) => item.job_id === "jb_2")?.step_type).toBe("for_each");
  });

  it("同版快照不把 WS 已更新的终态 job 改回非终态（等待字段保留）", () => {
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
    // 同版（revision 2）快照把 job 写回 running（旧快照的滞后状态）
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

  it("非同版的正常进度不受终态保护影响（running → completed 照常替换）", () => {
    const runningJob = makeJob({ job_id: "jb_1", status: "running", execution_revision: 1 });
    const timeline = seedTurn(emptyTimeline(), makeEntry(turn, { jobs: [runningJob] }));
    const snapshot = [
      makeJob({ job_id: "jb_1", status: "completed", duration_ms: 800, execution_revision: 2 }),
    ];
    const next = setJobs(timeline, turn.turn_id, snapshot);
    expect(next.turns[turn.turn_id].jobs[0].status).toBe("completed");
    expect(next.turns[turn.turn_id].jobs[0].execution_revision).toBe(2);
  });

  it("请求开始后进入人工等待时，旧快照不能把等待 job 改成 completed", () => {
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

  it("请求开始后结束人工等待时，旧快照不能把 job 改回 waiting_human", () => {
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
