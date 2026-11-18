import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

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

function renderVisual(entry: TurnTimeline) {
  const timeline: SessionTimeline = { turns: { [entry.turn.turn_id]: entry }, order: [entry.turn.turn_id], queue: [] };
  return render(
    <VisualMode
      timeline={timeline}
      now={new Date("2026-11-18T10:00:31Z").getTime()}
      onOpenMessage={() => undefined}
      server={{ id: "srv_1" } as never}
      sessionId="cs_1"
      instanceKey={`visual-test-${entry.turn.turn_id}`}
      enableHistoryLoad={false}
    />,
  );
}

describe("Visual mode interaction", () => {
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
    expect(screen.getByText("Chunk history unavailable")).toBeTruthy();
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
});
