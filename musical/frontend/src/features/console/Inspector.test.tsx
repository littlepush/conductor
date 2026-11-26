






import { fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Job, ToolCall, Turn } from "../../lib/api/types";
import type { SessionTimeline, TurnTimeline } from "./timeline/model";
import { useTimelineStore } from "./timeline/store";
import { FilesList, TurnAccordion } from "./Inspector";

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
    attempt_no: null,
    previous_job_id: null,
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

describe("TURN (select during + + locate request)", () => {
  it("turn request", () => {
    seedTwoTurns();
    const { container } = renderAccordion();
    const row = container.querySelector('[data-turn-item="tn_a"] [class*="turnRow"]') as HTMLElement;
    fireEvent.click(row);

    expect(useTimelineStore.getState().sessions["srv_local/cs_1"].turns["tn_a"].collapsed).toBe(false);

    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBe("tn_a");

    expect(useTimelineStore.getState().locateRequests["srv_local/cs_1"]).toMatchObject({
      kind: "turn",
      id: "tn_a",
    });
  });

  it("turn keep expand (expandTurn)", () => {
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

  it("click JOBS send job locate request (during)", () => {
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

describe("turn (Issue #136)", () => {


  function seedKilledTurn() {
    const entry = makeEntry(
      makeTurn({
        turn_id: "tn_killed",
        status: "incomplete",
        exit_code: -9,
        created_at: "2026-11-11T13:33:52Z",
        started_at: "2026-11-11T13:33:52Z",
        finished_at: "2026-11-11T13:35:19Z",
        duration_ms: null,
        prompt_summary: "Review the retry loop and update the tests",
      }),
    );
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [entry], []);
    useTimelineStore.getState().selectTurn("srv_local", "cs_1", "tn_killed");
    return entry;
  }

  it("incomplete(terminated) collapsed row:✗ + when (finished_at − started_at), when", () => {
    seedKilledTurn();
    const { container } = renderAccordion();
    const item = container.querySelector('[data-turn-item="tn_killed"]') as HTMLElement;
    expect(item.textContent).toContain("✗");

    expect(item.querySelector('[class*="dotErr"]')).not.toBeNull();


    expect(item.textContent).toContain("01:27");
  });

  it("shows the same fixed duration in an expanded incomplete turn", () => {
    seedKilledTurn();
    const { container } = renderAccordion();
    const detail = container.querySelector('[class*="turnDetail"]') as HTMLElement;
    expect(detail.textContent).toContain("01:27 · resumed_from –");
  });

  it("cancelled collapsed row: ✗(dotDim), and session", () => {
    const entry = makeEntry(
      makeTurn({
        turn_id: "tn_cancelled",
        status: "cancelled",
        created_at: "2026-11-11T15:00:00Z",
        started_at: "2026-11-11T15:00:00Z",
        finished_at: "2026-11-11T15:01:00Z",
        duration_ms: null,
      }),
    );
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [entry], []);
    const { container } = renderAccordion();
    const item = container.querySelector('[data-turn-item="tn_cancelled"]') as HTMLElement;
    expect(item.textContent).toContain("✗");
    expect(item.querySelector('[class*="dotDim"]')).not.toBeNull();
    expect(item.querySelector('[class*="dotErr"]')).toBeNull();

    expect(item.textContent).toContain("01:00");
  });
});



const filesListOpen = vi.fn();

vi.mock("../../stores/fileViewer", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../stores/fileViewer")>();
  return {
    ...actual,
    useFileViewerStore: (selector: (s: { open: typeof filesListOpen }) => unknown) =>
      selector({ open: filesListOpen }),
  };
});

describe("FilesList paths outside the workdir", () => {
  it("directory open;workdir", () => {
    const tool: ToolCall = {
      turn_id: "tn_a",
      tool_call_id: "tc1",
      subagent: null,
      session_id: "cs_1",
      title: null,
      name: null,
      kind: "write",
      action: "write_file",
      targets: ["/repo/src/a.ts", "/Users/me/.agents/tmp/mock/shots/b.png"],
      status: "completed",
      background: false,
      content: "line",
      locations: null,
      started_at: "2026-11-07T10:00:00",
      ended_at: "2026-11-07T10:00:01",
    };
    const entry = makeEntry(makeTurn());
    entry.toolCalls = [tool];
    const timeline: SessionTimeline = { turns: { tn_a: entry }, order: ["tn_a"], queue: [] };

    const { container } = render(<FilesList timeline={timeline} serverId="srv_local" sessionId="cs_1" />);


    const outside = container.querySelector('[class*="fileRowOutside"]')!;
    expect(outside).not.toBeNull();
    expect(outside.textContent).toContain("/Users/me/.agents/tmp/mock/shots/b.png");
    fireEvent.click(outside);
    expect(filesListOpen).toHaveBeenCalledWith({
      kind: "path",
      serverId: "srv_local",
      sessionId: null,
      path: "b.png",
      workdir: "/Users/me/.agents/tmp/mock/shots",
      diff: null,
    });


    const inside = container.querySelector('[class*="fileRowButton"]:not([class*="fileRowOutside"])')!;
    fireEvent.click(inside);
    expect(filesListOpen).toHaveBeenCalledWith({
      kind: "path",
      serverId: "srv_local",
      sessionId: "cs_1",
      path: "src/a.ts",
      workdir: "/repo",
      diff: null,
    });
  });
});

describe("ARTIFACTS (Issue #236)", () => {
  it("keeps long titles inside the available width", () => {
    const longName = "human_review_design.step_response";
    const a = makeEntry(makeTurn({ turn_id: "tn_a", created_at: "2026-11-07T10:00:00" }), [
      makeJob({ job_id: "jb_a", turn_id: "tn_a" }),
    ]);
    a.artifacts = [
      {
        turn_id: "tn_a",
        session_id: "cs_1",
        name: longName,
        job_id: "jb_a",
        formatted: true,
        format: null,
        update_mode: "overwrite",
        consume: "always",
        content: "x".repeat(148),
        created_at: "2026-11-07T10:00:42",
      },
    ];
    a.collapsed = true;
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [a], []);
    useTimelineStore.getState().selectTurn("srv_local", "cs_1", "tn_a");

    const { container } = renderAccordion();

    const wrap = container.querySelector(`[title="${longName}"]`);
    expect(wrap).not.toBeNull();
    expect(wrap?.textContent).toContain(longName);
    expect(wrap?.textContent).toContain("148 B");
  });
});
