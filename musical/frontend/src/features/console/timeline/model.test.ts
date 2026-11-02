// 时间线纯数据层（model.ts）的单元测试：
// 帧归约（turn/job/message/event/queue）、STEP n/m 口径、平铺条目装配、
// FILES 行（根外置灰）、Export Transcript 拼接。

import { describe, expect, it } from "vitest";

import type { Artifact, Job, MessageItem, QueueItem, ToolCall, TransitionRecord, Turn } from "../../../lib/api/types";
import type { BatonEvent, ClientFrame } from "../../../lib/ws/frames";
import {
  applyFrame,
  buildItems,
  buildTranscript,
  emptyTimeline,
  fileRows,
  foldInfo,
  relativizePath,
  seedTurn,
  sessionFileRows,
  setJobs,
  setQueue,
  stepProgress,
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
    artifacts: null,
    transitions: null,
    collapsed: false,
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
    expect(state.turns.tn_1.live.m_live.text).toBe("想");
    const closed = makeMessage({ turn_id: "tn_1", message_id: "m_live", id: 7, role: "reasoning", text: "想完了" });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closed });
    expect(state.turns.tn_1.live.m_live).toBeUndefined();
    expect(state.turns.tn_1.messages.map((m) => m.id)).toEqual([7]);
  });
});

describe("applyFrame：流式块按事件编号去重（重订阅历史重放幂等）", () => {
  const chunk = (eventId: string, text: string, messageId = "m_live"): ClientFrame => ({
    frame: "event",
    turn_id: "tn_1",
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

  it("同一（消息 id + 事件 id）重放不追加文本", () => {
    let state = seedOpenTurn();
    state = applyFrame(state, chunk("ev_1", "你好"));
    state = applyFrame(state, chunk("ev_2", "，世界"));
    expect(state.turns.tn_1.live.m_live.text).toBe("你好，世界");
    // 重订阅后连接层按游标完整重放历史（含已应用的块）：ev_1 再次到达
    state = applyFrame(state, chunk("ev_1", "你好"));
    expect(state.turns.tn_1.live.m_live.text).toBe("你好，世界");
    // 新块照常追加
    state = applyFrame(state, chunk("ev_3", "！"));
    expect(state.turns.tn_1.live.m_live.text).toBe("你好，世界！");
  });

  it("同事件 id 属于不同消息时互不干扰（去重按消息 id + 事件 id）", () => {
    let state = seedOpenTurn();
    state = applyFrame(state, chunk("ev_1", "A", "m_1"));
    state = applyFrame(state, chunk("ev_1", "B", "m_2"));
    expect(state.turns.tn_1.live.m_1.text).toBe("A");
    expect(state.turns.tn_1.live.m_2.text).toBe("B");
  });

  it("消息闭合后 live 项连同去重集合一起删除（内存有界）", () => {
    let state = seedOpenTurn();
    state = applyFrame(state, chunk("ev_1", "想"));
    const closed = makeMessage({ turn_id: "tn_1", message_id: "m_live", id: 7, role: "assistant", text: "想完了" });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closed });
    expect(state.turns.tn_1.live.m_live).toBeUndefined();
    // 闭合后的 message_id 重新起流（新一轮聚合）不受旧去重集合影响
    state = applyFrame(state, chunk("ev_1", "新轮次"));
    expect(state.turns.tn_1.live.m_live.text).toBe("新轮次");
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
});

describe("applyFrame：queue 四动作", () => {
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

describe("buildItems：平铺条目装配", () => {
  it("user / tool / formatter / artifact / job 按时间混排，终态尾巴正确", () => {
    const turn = makeTurn({
      turn_id: "tn_1",
      status: "completed",
      response: "最终答复",
      duration_ms: 1000,
      prompt_summary: "做个东西",
    });
    const user = makeMessage({ id: 1, role: "user", origin: "podium", started_at: "2026-10-25T14:00:00" });
    const job = makeJob({
      job_id: "jb_1",
      turn_id: "tn_1",
      seq: 1,
      kind: "step",
      step_id: "archer",
      started_at: "2026-10-25T14:00:01",
      finished_at: "2026-10-25T14:00:30",
    });
    const reasoning = makeMessage({
      id: 2,
      turn_id: "tn_1",
      role: "reasoning",
      started_at: "2026-10-25T14:00:02",
      ended_at: "2026-10-25T14:00:06",
      text: "推理内容",
    });
    const assistant = makeMessage({
      id: 3,
      turn_id: "tn_1",
      role: "assistant",
      started_at: "2026-10-25T14:00:07",
      ended_at: "2026-10-25T14:00:09",
      text: "结论",
    });
    const tool: ToolCall = {
      turn_id: "tn_1",
      tool_call_id: "tc_1",
      session_id: "cs_1",
      title: "Read x",
      name: "Read",
      kind: "execute",
      action: "read_file",
      targets: ["/repo/x"],
      status: "completed",
      background: false,
      content: null,
      locations: null,
      started_at: "2026-10-25T14:00:10",
      ended_at: "2026-10-25T14:00:11",
    };
    const artifact: Artifact = {
      turn_id: "tn_1",
      session_id: "cs_1",
      name: "plan",
      job_id: "jb_1",
      formatted: false,
      format: null,
      update_mode: "overwrite",
      content: "内容",
      created_at: "2026-10-25T14:00:20",
    };
    const transition: TransitionRecord = {
      id: 1,
      from_job_id: "jb_1",
      step_id: "archer",
      matched: 0,
      detail: { rules: [{ index: 0, when: "marker", to: "cody" }] },
      next_step_id: "cody",
      created_at: "2026-10-25T14:00:31",
    };

    const entry = makeEntry(turn, {
      jobs: [job],
      messages: [user, reasoning, assistant],
      toolCalls: [tool],
      artifacts: [artifact],
      transitions: [transition],
    });
    const items = buildItems(entry);
    expect(items.map((item) => item.kind)).toEqual([
      "user",
      "job",
      "tool",
      "artifact",
      "final",
    ]);
    const jobItem = items[1];
    expect(jobItem.kind).toBe("job");
    if (jobItem.kind === "job") {
      expect(jobItem.messages.thinking[0]?.text).toBe("推理内容");
      expect(jobItem.messages.thinking[0]?.durationSec).toBeCloseTo(4);
      expect(jobItem.messages.assistant.map((m) => m.text)).toEqual(["结论"]);
      expect(jobItem.verdicts).toEqual([{ matched: 0, rule: { when: "marker", to: "cody" }, nextStepId: "cody" }]);
    }
    const finalItem = items[4];
    expect(finalItem.kind).toBe("final");
  });

  it("failed turn 产生 TURN FAILED 条目", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "failed", error_code: "output_format_error", error_message: "坏了" });
    const items = buildItems(makeEntry(turn));
    expect(items[items.length - 1]).toEqual({ kind: "turnError", turn });
  });

  // Issue #53 回归：同一 step job 内多段 reasoning（provider 逐段独立 message_id
  // 输出，流式 chunk 与闭合 message 交替到达），每段应各占一条 thinking，
  // 闭合帧只替换自己 message_id 那条，不把别的分段改写掉。
  it("多段 reasoning 按 message_id 分条：闭合帧只替换自己的那条（Issue #53）", () => {
    const turn = makeTurn({ turn_id: "tn_1", status: "running", created_at: "2026-10-25T14:00:00" });
    const job = makeJob({
      job_id: "jb_1",
      turn_id: "tn_1",
      kind: "step",
      started_at: "2026-10-25T14:00:01",
      finished_at: "2026-10-25T14:01:00",
    });
    let state = applyFrame(emptyTimeline(), { frame: "turn", turn_id: "tn_1", turn });
    state = applyFrame(state, { frame: "job", turn_id: "tn_1", job });

    const chunkInto = (st: typeof state, messageId: string, text: string, ts: string) =>
      applyFrame(st, {
        frame: "event",
        turn_id: "tn_1",
        event: envelope("message_chunk", { message_id: messageId, role: "reasoning", content: { type: "text", text } }, ts),
      });

    // 真实事件顺序：段1 流式 → 段1 闭合 → 段2 流式 → 段2 闭合 → 段3 流式（未闭合）
    state = chunkInto(state, "m_seg1", "第一段开头", "2026-10-25T14:00:02Z");
    const closed1 = makeMessage({
      turn_id: "tn_1",
      id: 1,
      message_id: "m_seg1",
      role: "reasoning",
      text: "第一段全文",
      started_at: "2026-10-25T14:00:02",
      ended_at: "2026-10-25T14:00:10",
    });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closed1 });
    state = chunkInto(state, "m_seg2", "第二段开头", "2026-10-25T14:00:12Z");
    const closed2 = makeMessage({
      turn_id: "tn_1",
      id: 2,
      message_id: "m_seg2",
      role: "reasoning",
      text: "第二段全文",
      started_at: "2026-10-25T14:00:12",
      ended_at: "2026-10-25T14:00:20",
    });
    state = applyFrame(state, { frame: "message", turn_id: "tn_1", message: closed2 });
    state = chunkInto(state, "m_seg3", "第三段流式中", "2026-10-25T14:00:22Z");

    const items = buildItems(state.turns.tn_1);
    expect(items.some((item) => item.kind === "job")).toBe(true);
    const jobItem = items.find((item) => item.kind === "job");
    if (jobItem?.kind !== "job") {
      throw new Error("missing job item");
    }
    const thinking = jobItem.messages.thinking;
    // 三段各占一条，按 started_at 排序，互不覆盖
    expect(thinking.map((t) => t.messageId)).toEqual(["m_seg1", "m_seg2", "m_seg3"]);
    expect(thinking.map((t) => t.text)).toEqual(["第一段全文", "第二段全文", "第三段流式中"]);
    expect(thinking.map((t) => t.live)).toEqual([false, false, true]);
    // 段2 闭合帧到达时，段1 的内容仍在（不再被回头改写成别的分段）
    expect(thinking.find((t) => t.messageId === "m_seg1")?.text).toBe("第一段全文");
    expect(thinking.find((t) => t.messageId === "m_seg2")?.durationSec).toBeCloseTo(8);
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
      wait_kind: null,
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
    const job = makeJob({ job_id: "jb_1", turn_id: "tn_1", seq: 1, step_id: "archer", duration_ms: 38200 });
    const reasoning = makeMessage({ id: 2, turn_id: "tn_1", role: "reasoning", text: "想一想", started_at: "2026-10-25T14:00:01", ended_at: "2026-10-25T14:00:05" });
    const entry = makeEntry(turn, {
      jobs: [job],
      messages: [user, reasoning],
      transitions: [
        { id: 1, from_job_id: "jb_1", step_id: "archer", matched: 0, detail: { rules: [{ index: 0, when: "ok", to: "done" }] }, next_step_id: "done", created_at: "2026-10-25T14:00:40" },
      ],
    });
    let timeline = seedTurn(emptyTimeline(), entry);
    timeline = setJobs(timeline, "tn_1", [job]);
    const md = buildTranscript("会话标题", timeline);
    expect(md).toContain("# 会话标题");
    expect(md).toContain("## TURN #1 · completed · 42.1s");
    expect(md).toContain("> 改存储引擎");
    expect(md).toContain("改一下");
    expect(md).toContain("### job #1 archer (step) — completed · 38.2s");
    expect(md).toContain("**thinking (4.0s)**");
    expect(md).toContain("**VERDICT**: ok ⇒ done");
    expect(md).toContain("**FINAL RESPONSE**");
    expect(md).toContain("交付完成");
    expect(md.endsWith("\n")).toBe(true);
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
