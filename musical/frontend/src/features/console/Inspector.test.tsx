// 右栏 TURN 手风琴点击行为测试（2026-11-07 定位修复）：
// - 点击 turn 行 = 选中（selection）+ 折叠目标先幂等展开（expandTurn，不反转
//   折叠态）+ 发出一次性定位请求（locateRequests，由左侧 Timeline 消费执行滚动）；
// - 点击 JOBS 行 = 发出 job 定位请求（居中定位口径不变）；
// - 定位请求经 store 通道传递后 Inspector 不再直接操作左侧 DOM（原
//   document.querySelector 全局查询会命中隐藏实例）。

import { fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Job, Turn } from "../../lib/api/types";
import type { TurnTimeline } from "./timeline/model";
import { useTimelineStore } from "./timeline/store";
import { TurnAccordion } from "./Inspector";

function makeTurn(overrides: Partial<Turn> = {}): Turn {
  return {
    turn_id: "tn_a",
    session_id: "cs_1",
    provider: "opencode",
    agent: null,
    thought_level: null,
    model: null,
    workdir: "/repo",
    status: "completed",
    stop_reason: null,
    exit_code: 0,
    baton_instance: null,
    baton_version: null,
    agent_session_id: null,
    error_code: null,
    error_message: null,
    created_at: "2026-11-07T10:00:00",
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
  return {
    job_id: "jb_1",
    turn_id: "tn_b",
    session_id: "cs_1",
    kind: "step",
    step_id: "archer",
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
    duration_ms: 39000,
    started_at: "2026-11-07T10:00:01",
    finished_at: "2026-11-07T10:00:40",
    created_at: "2026-11-07T10:00:00",
    wait_kind: null,
    waiting_request: null,
  inputs: null,
    ...overrides,
  };
}

function makeEntry(turn: Turn, jobs: Job[] = []): TurnTimeline {
  return {
    turn,
    jobs,
    messages: [],
    toolCalls: [],
    live: {},
    humanRequestId: null,
    humanRequests: [],
    usage: [],
    artifacts: null,
    transitions: null,
    collapsed: false,
  };
}

/** 种子两个 turn：tn_a 折叠（带一个 job，选中态展开块渲染）、tn_b 展开。 */
function seedTwoTurns() {
  const a = makeEntry(makeTurn({ turn_id: "tn_a", created_at: "2026-11-07T10:00:00" }), [
    makeJob({ job_id: "jb_a", turn_id: "tn_a" }),
  ]);
  a.collapsed = true;
  const b = makeEntry(makeTurn({ turn_id: "tn_b", created_at: "2026-11-07T10:01:00" }), [makeJob()]);
  useTimelineStore.getState().seedSession("srv_local", "cs_1", [a, b], []);
  useTimelineStore.getState().selectTurn("srv_local", "cs_1", "tn_a");
  return { a, b };
}

function renderAccordion() {
  const timeline = useTimelineStore.getState().sessions["srv_local/cs_1"];
  return render(<TurnAccordion timeline={timeline} serverId="srv_local" sessionId="cs_1" />);
}

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => ({ items: [] }) })));
});

afterEach(() => {
  vi.unstubAllGlobals();
  useTimelineStore.setState({
    sessions: {},
    selection: {},
    hydrated: {},
    inflight: {},
    enriched: {},
    followRequests: {},
    locateRequests: {},
  });
});

describe("右栏 TURN 手风琴点击（选中 + 幂等展开 + 定位请求）", () => {
  it("点击折叠的 turn 行：先展开再发定位请求", () => {
    seedTwoTurns();
    const { container } = renderAccordion();
    const row = container.querySelector('[data-turn-item="tn_a"] [class*="turnRow"]') as HTMLElement;
    fireEvent.click(row);
    // 折叠 → 展开（不保持折叠）
    expect(useTimelineStore.getState().sessions["srv_local/cs_1"].turns["tn_a"].collapsed).toBe(false);
    // 选中该 turn
    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBe("tn_a");
    // 一次性定位请求发出（turn 顶部对齐滚动的执行在左侧 Timeline）
    expect(useTimelineStore.getState().locateRequests["srv_local/cs_1"]).toMatchObject({
      kind: "turn",
      id: "tn_a",
    });
  });

  it("点击未折叠的 turn 行：保持展开（expandTurn 不反转折叠态）", () => {
    seedTwoTurns();
    const { container } = renderAccordion();
    const row = container.querySelector('[data-turn-item="tn_b"] [class*="turnRow"]') as HTMLElement;
    fireEvent.click(row);
    expect(useTimelineStore.getState().sessions["srv_local/cs_1"].turns["tn_b"].collapsed).toBe(false);
    expect(useTimelineStore.getState().locateRequests["srv_local/cs_1"]).toMatchObject({
      kind: "turn",
      id: "tn_b",
    });
  });

  it("点击 JOBS 行：发 job 定位请求（居中定位口径）", () => {
    seedTwoTurns();
    const { container } = renderAccordion();
    const jobRow = container.querySelector('[class*="jobRow"]') as HTMLElement;
    expect(jobRow).not.toBeNull();
    fireEvent.click(jobRow);
    expect(useTimelineStore.getState().locateRequests["srv_local/cs_1"]).toMatchObject({
      kind: "job",
      id: "jb_a",
    });
  });
});
