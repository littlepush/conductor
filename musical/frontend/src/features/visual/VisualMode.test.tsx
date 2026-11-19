import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as turnsApi from "../../lib/api/turns";
import { useInstanceUiStore } from "../../stores/instanceUi";
import type { SessionTimeline, TurnTimeline } from "../console/timeline/model";
import { VisualMode } from "./VisualMode";
import { turnElapsed } from "./model";

function makeEntry(turn: Record<string, unknown>): TurnTimeline {
  return {
    turn: {
      turn_id: "tn_1",
      session_id: "cs_1",
      status: "completed",
      started_at: "2026-11-18T10:00:00Z",
      finished_at: "2026-11-18T10:00:30Z",
      duration_ms: null,
      ...turn,
    } as never,
    jobs: [],
    messages: [],
    toolCalls: [],
    live: {},
    visualChunks: [],
    humanRequestId: null,
    humanRequests: [],
    usage: [],
    artifacts: [],
    transitions: [],
    collapsed: false,
  };
}

describe("Visual turn elapsed time", () => {
  it("prefers the stored duration", () => {
    expect(turnElapsed(makeEntry({ duration_ms: 72_000 }), Date.now())).toBe("01:12");
  });

  it("uses timestamps for a finished turn and never keeps it running", () => {
    expect(turnElapsed(makeEntry({}), new Date("2026-11-18T12:00:00Z").getTime())).toBe("00:30");
  });

  it("shows an unavailable value when terminal timing facts are incomplete", () => {
    expect(turnElapsed(makeEntry({ started_at: null, finished_at: null }), Date.now())).toBe("—");
  });
});

function visualNode(entry: TurnTimeline, options: {
  now?: number;
  enableHistoryLoad?: boolean;
  connectionState?: "online" | "reconnecting" | "offline";
  waitingRequestCount?: number;
} = {}) {
  const timeline: SessionTimeline = { turns: { [entry.turn.turn_id]: entry }, order: [entry.turn.turn_id], queue: [] };
  return (
    <VisualMode
      timeline={timeline}
      now={options.now ?? new Date("2026-11-18T10:00:31Z").getTime()}
      onOpenMessage={() => undefined}
      server={{ id: "srv_1" } as never}
      sessionId="cs_1"
      instanceKey={`visual-test-${entry.turn.turn_id}`}
      enableHistoryLoad={options.enableHistoryLoad ?? false}
      connectionState={options.connectionState ?? "online"}
      waitingRequestCount={options.waitingRequestCount ?? 0}
    />
  );
}

function renderVisual(entry: TurnTimeline) {
  return render(visualNode(entry));
}

function rect(left: number, top: number, width: number, height: number): DOMRect {
  return {
    x: left,
    y: top,
    left,
    top,
    width,
    height,
    right: left + width,
    bottom: top + height,
    toJSON: () => undefined,
  };
}

beforeEach(() => {
  sessionStorage.clear();
  useInstanceUiStore.setState({ byKey: {} });
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Visual mode interaction", () => {
  it("switches between the approved camera modes without changing message following", async () => {
    const entry = makeEntry({ status: "running", finished_at: null });
    entry.jobs = [{
      job_id: "jb_active",
      step_id: "run",
      status: "running",
      seq: 1,
      provider: "kimi",
      step_type: "agent",
    } as never];
    renderVisual(entry);

    await waitFor(() => {
      const ui = useInstanceUiStore.getState().byKey["visual-test-tn_1"];
      expect(ui.visualFollowLive).toBe(true);
      expect(ui.visualCamera.zoom).toBe(0.82);
    });

    const arena = screen.getByLabelText("Visual execution view");
    const records = screen.getByText("MESSAGES", { selector: "div" }).closest("aside");
    const turnInfo = screen.getByText("TURN INFO", { selector: "div" }).closest("aside");
    const cameraControls = screen.getByRole("button", { name: "FIT" }).parentElement;
    vi.spyOn(arena, "getBoundingClientRect").mockReturnValue(rect(0, 0, 700, 600));
    vi.spyOn(records!, "getBoundingClientRect").mockReturnValue(rect(22, 22, 260, 280));
    vi.spyOn(turnInfo!, "getBoundingClientRect").mockReturnValue(rect(400, 22, 272, 478));
    vi.spyOn(cameraControls!, "getBoundingClientRect").mockReturnValue(rect(250, 14, 200, 34));

    fireEvent.click(screen.getByRole("button", { name: "FIT" }));
    await waitFor(() => {
      const ui = useInstanceUiStore.getState().byKey["visual-test-tn_1"];
      expect(ui.visualFollowLive).toBe(true);
      expect(ui.visualCamera.zoom).toBeGreaterThan(0.82);
      expect(ui.visualCamera.panY).toBeGreaterThan(100);
      expect(ui.visualFollowingRecords).toBe(true);
    });

    fireEvent.click(screen.getByRole("button", { name: "OVERVIEW" }));
    await waitFor(() => {
      expect(useInstanceUiStore.getState().byKey["visual-test-tn_1"].visualCamera.zoom).toBe(0.9);
    });

    fireEvent.click(screen.getByRole("button", { name: "FOCUS" }));
    await waitFor(() => {
      const ui = useInstanceUiStore.getState().byKey["visual-test-tn_1"];
      expect(ui.visualCamera.zoom).toBe(0.84);
      expect(ui.visualSelectedObjectId).toBe("job:jb_active");
    });

    fireEvent.click(screen.getByRole("button", { name: "FOLLOW LIVE" }));
    await waitFor(() => {
      const ui = useInstanceUiStore.getState().byKey["visual-test-tn_1"];
      expect(ui.visualFollowLive).toBe(true);
      expect(ui.visualCamera.zoom).toBe(0.82);
      expect(ui.visualFollowingRecords).toBe(true);
    });
  });

  it("shows a partial zero total when a reported token category is zero", () => {
    renderVisual(makeEntry({ usage: { input_tokens: 0 } }));
    expect(screen.getByText("0 · PARTIAL USAGE")).toBeTruthy();
  });

  it("shows Open Message when a Message wait target is available", () => {
    const entry = makeEntry({ status: "running", finished_at: null });
    render(visualNode(entry, { waitingRequestCount: 1 }));

    expect(screen.getByText("WAITING")).toBeTruthy();
    expect(screen.getByRole("button", { name: "OPEN MESSAGE" })).toBeTruthy();
  });

  it("does not show Open Message without a Message wait target", () => {
    const entry = makeEntry({ status: "running", finished_at: null });
    render(visualNode(entry));

    expect(screen.queryByRole("button", { name: "OPEN MESSAGE" })).toBeNull();
  });

  it("shows terminal final-response states and retries a failed read", async () => {
    const entry = makeEntry({ response: null });
    const getTurn = vi.spyOn(turnsApi, "getTurn")
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValueOnce({ ...entry.turn, response: "Recovered response" } as never);
    render(visualNode(entry, { enableHistoryLoad: true }));

    await waitFor(() => expect(screen.getByRole("button", {
      name: "FINAL RESPONSE · COULD NOT LOAD FINAL RESPONSE",
    })).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "RETRY" }));
    await waitFor(() => expect(screen.getByRole("button", {
      name: "FINAL RESPONSE · READY",
    })).toBeTruthy());
    expect(screen.getByRole("button", { name: "Select Final response" })).toBeTruthy();
    expect(getTurn).toHaveBeenCalledTimes(2);
  });

  it("allows retry while a terminal final response is still loading", async () => {
    const entry = makeEntry({ response: null });
    let finishFirstRequest: (turn: Awaited<ReturnType<typeof turnsApi.getTurn>>) => void = () => undefined;
    const firstRequest = new Promise<Awaited<ReturnType<typeof turnsApi.getTurn>>>((resolve) => {
      finishFirstRequest = resolve;
    });
    const getTurn = vi.spyOn(turnsApi, "getTurn")
      .mockReturnValueOnce(firstRequest)
      .mockResolvedValueOnce({ ...entry.turn, response: "Latest response" } as never);
    render(visualNode(entry, { enableHistoryLoad: true }));

    await waitFor(() => expect(screen.getByRole("button", {
      name: "FINAL RESPONSE · LOADING FINAL RESPONSE",
    })).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: "RETRY" }));
    await waitFor(() => expect(screen.getByRole("button", {
      name: "FINAL RESPONSE · READY",
    })).toBeTruthy());
    finishFirstRequest({ ...entry.turn, response: "Outdated response" } as never);
    await waitFor(() => expect(screen.getByText("Latest response")).toBeTruthy());
    expect(getTurn).toHaveBeenCalledTimes(2);
  });

  it("keeps a final response that arrives after an empty history read", async () => {
    const entry = makeEntry({ response: null });
    let finishHistoryRead: (turn: Awaited<ReturnType<typeof turnsApi.getTurn>>) => void = () => undefined;
    const historyRead = new Promise<Awaited<ReturnType<typeof turnsApi.getTurn>>>((resolve) => {
      finishHistoryRead = resolve;
    });
    vi.spyOn(turnsApi, "getTurn").mockReturnValue(historyRead);
    const view = render(visualNode(entry, { enableHistoryLoad: true }));

    await waitFor(() => expect(turnsApi.getTurn).toHaveBeenCalledTimes(1));
    const updatedEntry = makeEntry({ response: "Live final response" });
    view.rerender(visualNode(updatedEntry, { enableHistoryLoad: true }));
    finishHistoryRead({ ...entry.turn, response: null } as never);

    await waitFor(() => expect(screen.getByRole("button", {
      name: "FINAL RESPONSE · READY",
    })).toBeTruthy());
    expect(screen.getByText("Live final response")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Select Final response" })).toBeTruthy();
  });

  it("uses the real terminal status when a failed turn has a response", () => {
    renderVisual(makeEntry({ status: "failed", response: "Partial result" }));
    expect(screen.getByRole("button", {
      name: "FINAL RESPONSE · FAILED · RESULT AVAILABLE",
    })).toBeTruthy();
  });

  it("freezes elapsed time and reports stale data while disconnected", async () => {
    const latestReceivedAt = new Date("2026-11-18T10:05:31Z").getTime();
    const entry = makeEntry({ status: "running", finished_at: null });
    entry.jobs = [{
      job_id: "jb_latest",
      status: "running",
      created_at: "2026-11-18T10:01:00Z",
      started_at: "2026-11-18T10:02:00Z",
      finished_at: null,
    } as never];
    entry.toolCalls = [{
      tool_call_id: "tc_latest",
      status: "completed",
      started_at: "2026-11-18T10:02:30Z",
      ended_at: "2026-11-18T10:03:00Z",
    } as never];
    const view = render(visualNode(entry));
    expect(screen.getByText("00:31")).toBeTruthy();

    const updatedEntry = {
      ...entry,
      jobs: [{ ...entry.jobs[0], status: "waiting_human" }],
    } as TurnTimeline;
    view.rerender(visualNode(updatedEntry, {
      now: latestReceivedAt,
      connectionState: "offline",
    }));
    expect(screen.getByText("00:31")).toBeTruthy();
    expect(screen.getByText("OFFLINE")).toBeTruthy();
    expect(screen.getByText("DATA UPDATED")).toBeTruthy();
    expect(screen.getByText(new Date(latestReceivedAt).toLocaleTimeString())).toBeTruthy();
  });

  it("selects, opens, and locates message records with separate controls", async () => {
    const entry = makeEntry({});
    entry.jobs = [{ job_id: "jb_1", status: "completed", seq: 1, provider: "kimi" } as never];
    entry.messages = [{
      id: 2,
      message_id: "m_answer",
      job_id: "jb_1",
      role: "assistant",
      origin: "agent",
      text: "Completed answer",
      content: [],
      started_at: "2026-11-18T10:00:10Z",
      ended_at: "2026-11-18T10:00:20Z",
    } as never];
    renderVisual(entry);

    const select = screen.getByRole("button", { name: "Select Assistant output" });
    fireEvent.click(select);
    expect(select.getAttribute("aria-pressed")).toBe("true");
    expect(screen.queryByRole("dialog")).toBeNull();
    const card = select.closest("[data-record-id]") as HTMLElement;
    fireEvent.click(within(card).getByRole("button", { name: "OPEN" }));
    expect(screen.getByRole("dialog", { name: "Assistant output" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "CLOSE" }));
    fireEvent.click(within(card).getByRole("button", { name: "LOCATE" }));
    await waitFor(() => expect(useInstanceUiStore.getState().byKey["visual-test-tn_1"].visualSelectedObjectId)
      .toBe("message:jb_1:main:m_answer:message"));
  });

  it("reports unavailable chunk history without creating output blocks", () => {
    const entry = makeEntry({});
    entry.messages = [{
      id: 2,
      message_id: "m_answer",
      role: "assistant",
      origin: "agent",
      text: "Aggregate answer",
      content: [],
      started_at: "2026-11-18T10:00:10Z",
      ended_at: "2026-11-18T10:00:20Z",
    } as never];
    renderVisual(entry);
    expect(screen.getByText(/Chunk history unavailable/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Output block/ })).toBeNull();
  });

  it("moves focus into details, traps Tab, and restores the trigger focus", async () => {
    const entry = makeEntry({});
    entry.messages = [{
      id: 1,
      message_id: "m_input",
      role: "user",
      origin: "user",
      text: "Original request",
      content: [],
      started_at: "2026-11-18T10:00:01Z",
      ended_at: "2026-11-18T10:00:01Z",
    } as never];
    renderVisual(entry);
    const trigger = screen.getByRole("button", { name: "USER INPUT" });
    trigger.focus();
    fireEvent.click(trigger);
    const dialog = screen.getByRole("dialog", { name: "User input" });
    const close = screen.getByRole("button", { name: "CLOSE" });
    await waitFor(() => expect(document.activeElement).toBe(close));
    fireEvent.keyDown(document, { key: "Tab" });
    expect(document.activeElement).toBe(close);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(dialog.isConnected).toBe(false);
    await waitFor(() => expect(document.activeElement).toBe(trigger));
  });

  it("shows a live block on the target only after its flight ends", async () => {
    const entry = makeEntry({});
    entry.jobs = [{ job_id: "jb_1", status: "running", seq: 1, provider: "kimi" } as never];
    const view = renderVisual(entry);
    const updated = {
      ...entry,
      visualChunks: [{
        eventId: "ev_live",
        messageId: "m_live",
        jobId: "jb_1",
        role: "assistant" as const,
        subagent: null,
        blockIndex: 0,
        text: "new",
        ts: "2026-11-18T10:00:10Z",
        live: true,
      }],
    };
    view.rerender(visualNode(updated));
    await waitFor(() => expect(view.container.querySelector('[class*="flyingCube"]')).not.toBeNull());
    expect(screen.queryByRole("button", { name: "Output block ev_live" })).toBeNull();
    await waitFor(
      () => expect(screen.getByRole("button", { name: "Output block ev_live" })).toBeTruthy(),
      { timeout: 1500 },
    );
    expect(view.container.querySelector('[class*="flyingCube"]')).toBeNull();
  });

  it("keeps blocks for hidden message objects on the overflow target", () => {
    const entry = makeEntry({});
    entry.jobs = [{ job_id: "jb_1", status: "running", seq: 1, provider: "kimi" } as never];
    entry.visualChunks = Array.from({ length: 12 }, (_, index) => ({
      eventId: `ev_${index}`,
      messageId: `m_${index}`,
      jobId: "jb_1",
      role: "assistant" as const,
      subagent: null,
      blockIndex: index,
      text: String(index),
      ts: `2026-11-18T10:00:${String(index).padStart(2, "0")}Z`,
      live: false,
    }));
    renderVisual(entry);
    expect(screen.getAllByRole("button", { name: /Output block/ })).toHaveLength(12);
    expect(screen.getByLabelText("12 output blocks retained")).toBeTruthy();
  });

  it("locates an object from an older job that is normally omitted", async () => {
    const entry = makeEntry({ status: "running", finished_at: null });
    entry.jobs = [
      { job_id: "jb_old", step_id: "run", status: "completed", seq: 1, provider: "kimi", step_type: "agent" } as never,
      { job_id: "jb_new", step_id: "run", status: "running", seq: 2, provider: "kimi", step_type: "agent" } as never,
    ];
    entry.messages = [{
      id: 1,
      message_id: "m_old",
      job_id: "jb_old",
      role: "assistant",
      origin: "agent",
      subagent: null,
      text: "Old response",
      content: [],
      started_at: "2026-11-18T10:00:01Z",
      ended_at: "2026-11-18T10:00:02Z",
    } as never];
    renderVisual(entry);
    const card = screen.getByText("Old response").closest("[data-record-id]")!;
    fireEvent.click(within(card as HTMLElement).getByRole("button", { name: "LOCATE" }));
    const selected = screen.getByRole("button", { name: "Message, completed" });
    expect(selected.className).toContain("selectedObject");
  });

  it("opens an older provider job from the execution list without a completed record", () => {
    const entry = makeEntry({ status: "running", finished_at: null });
    entry.jobs = [
      { job_id: "jb_old", step_id: "run", status: "completed", seq: 1, provider: "old-provider", step_type: "agent" } as never,
      { job_id: "jb_new", step_id: "run", status: "running", seq: 2, provider: "new-provider", step_type: "agent" } as never,
    ];
    renderVisual(entry);
    expect(screen.queryByRole("button", { name: "old-provider, run, completed provider job" })).toBeNull();
    fireEvent.click(screen.getByRole("button", {
      name: "View execution run · old-provider · completed",
    }));
    const selected = screen.getByRole("button", { name: "old-provider, run, completed provider job" });
    expect(selected.className).toContain("selectedObject");
  });

  it("selects a sub-template call from the execution list without a provider sphere", () => {
    const entry = makeEntry({ status: "running", finished_at: null });
    entry.jobs = [
      {
        job_id: "jb_call",
        step_id: "call-template",
        status: "completed",
        seq: 1,
        provider: "sub_template",
        step_type: "sub_template",
        attempt_no: null,
      } as never,
      {
        job_id: "jb_nested",
        step_id: "call-template#1#analyze",
        status: "completed",
        seq: 2,
        provider: "provider-alpha",
        step_type: "agent",
        attempt_no: 1,
      } as never,
    ];
    entry.transitions = [
      { from_job_id: "jb_call", detail: { sub_call: "call-template#1" } } as never,
    ];
    renderVisual(entry);

    expect(screen.queryByRole("button", { name: "sub_template, completed provider job" })).toBeNull();
    expect(screen.getByRole("button", { name: "sub_template, completed call marker" })).toBeTruthy();
    const call = screen.getByRole("button", {
      name: "View execution call-template · Sub-template call · completed",
    });
    expect(call.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("button", { name: "provider-alpha, call-template#1#analyze, completed provider job" })).toBeNull();
    fireEvent.click(call);
    const nested = screen.getByRole("button", { name: "provider-alpha, call-template#1#analyze, completed provider job" });
    expect(call.className).toContain("executionSelected");
    expect(call.getAttribute("aria-expanded")).toBe("true");
    expect(nested.className).toContain("selectedObject");
    fireEvent.click(call);
    expect(call.className).not.toContain("executionSelected");
    expect(call.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("button", { name: "provider-alpha, call-template#1#analyze, completed provider job" })).toBeNull();
  });

  it("keeps a running sub-template provider and its output visible while the call is collapsed", () => {
    const entry = makeEntry({ status: "running", finished_at: null });
    entry.jobs = [
      {
        job_id: "jb_call",
        step_id: "call-template",
        status: "running",
        seq: 1,
        provider: "sub_template",
        step_type: "sub_template",
      } as never,
      {
        job_id: "jb_nested",
        step_id: "call-template#3#analyze",
        status: "running",
        seq: 2,
        provider: "provider-alpha",
        step_type: "agent",
      } as never,
    ];
    entry.visualChunks = [{
      eventId: "ev_nested",
      messageId: "m_nested",
      jobId: "jb_nested",
      role: "assistant",
      subagent: null,
      blockIndex: 0,
      text: "working",
      ts: "2026-11-18T10:00:02Z",
    }];
    const view = renderVisual(entry);

    expect(screen.getByRole("button", { name: "provider-alpha, call-template#3#analyze, running provider job" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Message, running" })).toBeTruthy();
    const call = screen.getByRole("button", {
      name: "View execution call-template · Sub-template call · running",
    });
    const callMarker = screen.getByRole("button", { name: "sub_template, running call marker" });
    expect(call.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(call);
    expect(call.getAttribute("aria-expanded")).toBe("false");
    expect(call.className).toContain("executionSelected");
    expect(callMarker.className).toContain("selectedObject");

    entry.transitions = [
      { from_job_id: "jb_call", detail: { sub_call: "call-template#3" } } as never,
    ];
    view.rerender(visualNode(entry));
    fireEvent.click(call);
    expect(call.getAttribute("aria-expanded")).toBe("true");
  });

  it("shows a human-only sub-template call when expanded", () => {
    const entry = makeEntry({ status: "running", finished_at: null });
    entry.jobs = [
      {
        job_id: "jb_call",
        step_id: "call-template",
        iteration: 1,
        status: "running",
        seq: 1,
        provider: "sub_template",
        step_type: "sub_template",
      } as never,
      {
        job_id: "jb_human",
        step_id: "call-template#1#confirm",
        iteration: 1,
        status: "waiting_human",
        seq: 2,
        provider: "",
        step_type: "human",
      } as never,
    ];
    entry.transitions = [
      { from_job_id: "jb_call", detail: { sub_call: "call-template#1" } } as never,
    ];
    renderVisual(entry);

    expect(screen.queryByRole("button", { name: "human, waiting_human wait marker" })).toBeNull();
    fireEvent.click(screen.getByRole("button", {
      name: "View execution call-template · Sub-template call · running",
    }));
    expect(screen.getByRole("button", { name: "human, waiting_human wait marker" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /waiting_human provider job/ })).toBeNull();
  });

  it("uses data markers for built-in jobs inside an expanded sub-template call", () => {
    const entry = makeEntry({ status: "completed" });
    entry.jobs = [
      { job_id: "jb_call", step_id: "call-template", status: "completed", seq: 1, provider: "sub_template", step_type: "sub_template" } as never,
      {
        job_id: "jb_each",
        step_id: "call-template#4#each",
        status: "completed",
        seq: 2,
        provider: "for_each",
        step_type: "for_each",
        execution_summary: { type: "for_each", index: 0, total: 3, has_item: true },
      } as never,
      {
        job_id: "jb_count",
        step_id: "call-template#4#count",
        status: "completed",
        seq: 3,
        provider: "loop_count_detector",
        step_type: "loop_count_detector",
        execution_summary: { type: "loop_count_detector", count: 2, limit: 4 },
      } as never,
    ];
    entry.transitions = [
      { from_job_id: "jb_call", detail: { sub_call: "call-template#4" } } as never,
    ];
    renderVisual(entry);

    fireEvent.click(screen.getByRole("button", {
      name: "View execution call-template · Sub-template call · completed",
    }));
    expect(screen.getByRole("button", { name: "for_each, completed data marker" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "loop_count_detector, completed data marker" })).toBeTruthy();
    expect(screen.getByText("1 / 3")).toBeTruthy();
    expect(screen.getByText("2 / 4")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /completed provider job/ })).toBeNull();
  });

  it("shows top-level built-in results and distinguishes for-each completion", () => {
    const entry = makeEntry({ status: "running", finished_at: null });
    entry.jobs = [
      {
        job_id: "jb_each_item",
        step_id: "each-item",
        status: "completed",
        seq: 1,
        provider: "for_each",
        step_type: "for_each",
        execution_summary: { type: "for_each", index: 3, total: 5, has_item: true },
      } as never,
      {
        job_id: "jb_each_done",
        step_id: "each-done",
        status: "completed",
        seq: 2,
        provider: "for_each",
        step_type: "for_each",
        execution_summary: { type: "for_each", index: 5, total: 5, has_item: false },
      } as never,
      {
        job_id: "jb_each_unknown_index",
        step_id: "each-unknown-index",
        status: "completed",
        seq: 3,
        provider: "for_each",
        step_type: "for_each",
        execution_summary: { type: "for_each", index: null, total: 5, has_item: true },
      } as never,
      {
        job_id: "jb_count",
        step_id: "count",
        status: "completed",
        seq: 4,
        provider: "loop_count_detector",
        step_type: "loop_count_detector",
        execution_summary: { type: "loop_count_detector", count: 2, limit: 4 },
      } as never,
    ];
    renderVisual(entry);

    expect(screen.getAllByRole("button", { name: "for_each, completed data marker" })).toHaveLength(3);
    expect(screen.getByRole("button", { name: "loop_count_detector, completed data marker" })).toBeTruthy();
    expect(screen.getByText("4 / 5")).toBeTruthy();
    expect(screen.getByText("DONE · 5")).toBeTruthy();
    expect(screen.getByText("— / 5")).toBeTruthy();
    expect(screen.getByText("2 / 4")).toBeTruthy();
  });

  it("counts a later record completed in the same millisecond", async () => {
    const endedAt = "2026-11-18T10:00:20.123Z";
    useInstanceUiStore.getState().save("visual-test-tn_1", {
      visualFollowingRecords: false,
      visualNewestRecordAt: endedAt,
    });
    const entry = makeEntry({});
    entry.messages = [{
      id: 1,
      message_id: "m_first",
      role: "assistant",
      origin: "agent",
      text: "First parallel result",
      content: [],
      started_at: "2026-11-18T10:00:19Z",
      ended_at: endedAt,
    } as never];
    const view = renderVisual(entry);
    await waitFor(() => expect(screen.getByRole("button", { name: "RETURN TO LATEST" })).toBeTruthy());

    view.rerender(visualNode({
      ...entry,
      liveRecordIds: { "message-2": true },
      messages: [
        ...entry.messages,
        {
          id: 2,
          message_id: "m_second",
          role: "assistant",
          origin: "agent",
          text: "Second parallel result",
          content: [],
          started_at: "2026-11-18T10:00:19Z",
          ended_at: endedAt,
        } as never,
      ],
    }));
    await waitFor(() => expect(screen.getByRole("button", { name: "NEW MESSAGES (1)" })).toBeTruthy());
  });

  it("does not count a historical record loaded from the same millisecond", async () => {
    const endedAt = "2026-11-18T10:00:20.123Z";
    useInstanceUiStore.getState().save("visual-test-tn_1", {
      visualFollowingRecords: false,
      visualNewestRecordAt: endedAt,
    });
    const entry = makeEntry({});
    entry.messages = [{
      id: 1,
      message_id: "m_first",
      role: "assistant",
      origin: "agent",
      text: "First result",
      content: [],
      started_at: "2026-11-18T10:00:19Z",
      ended_at: endedAt,
    } as never];
    const view = renderVisual(entry);
    await waitFor(() => expect(screen.getByRole("button", { name: "RETURN TO LATEST" })).toBeTruthy());

    view.rerender(visualNode({
      ...entry,
      messages: [
        ...entry.messages,
        {
          id: 2,
          message_id: "m_history",
          role: "assistant",
          origin: "agent",
          text: "History page result",
          content: [],
          started_at: "2026-11-18T10:00:19Z",
          ended_at: endedAt,
        } as never,
      ],
    }));
    await waitFor(() => expect(screen.getByText("History page result")).toBeTruthy());
    expect(screen.queryByRole("button", { name: /NEW MESSAGES/ })).toBeNull();
  });

  it("counts the first live completion after mounting with an empty list", async () => {
    useInstanceUiStore.getState().save("visual-test-tn_1", {
      visualFollowingRecords: false,
    });
    const entry = makeEntry({ status: "running", finished_at: null });
    const view = renderVisual(entry);
    view.rerender(visualNode({
      ...entry,
      liveRecordIds: { "message-1": true },
      messages: [{
        id: 1,
        message_id: "m_first",
        role: "assistant",
        origin: "agent",
        text: "First live result",
        content: [],
        started_at: "2026-11-18T10:00:19Z",
        ended_at: "2026-11-18T10:00:20Z",
      } as never],
    }));

    await waitFor(() => expect(screen.getByRole("button", { name: "NEW MESSAGES (1)" })).toBeTruthy());
  });

  it("does not replay records received while Visual was unmounted", async () => {
    const endedAt = "2026-11-18T10:00:20.123Z";
    useInstanceUiStore.getState().save("visual-test-tn_1", {
      visualFollowingRecords: false,
      visualNewestRecordAt: endedAt,
    });
    const entry = makeEntry({});
    entry.messages = [{
      id: 1,
      message_id: "m_first",
      role: "assistant",
      origin: "agent",
      text: "First result",
      content: [],
      started_at: "2026-11-18T10:00:19Z",
      ended_at: endedAt,
    } as never];
    const firstView = renderVisual(entry);
    firstView.unmount();

    renderVisual({
      ...entry,
      liveRecordIds: { "message-2": true },
      messages: [
        ...entry.messages,
        {
          id: 2,
          message_id: "m_while_hidden",
          role: "assistant",
          origin: "agent",
          text: "Completed while Message was open",
          content: [],
          started_at: "2026-11-18T10:00:21Z",
          ended_at: "2026-11-18T10:00:22Z",
        } as never,
      ],
    });

    await waitFor(() => expect(screen.getByText("Completed while Message was open")).toBeTruthy());
    expect(screen.queryByRole("button", { name: /NEW MESSAGES/ })).toBeNull();
  });
});
