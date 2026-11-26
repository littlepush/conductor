




//



import { act, render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import React from "react";



(globalThis as { __probe_react__?: typeof React }).__probe_react__ = React;


const { state } = vi.hoisted(() => ({ state: { markdownRenders: 0 } }));
vi.mock("react-markdown", () => ({
  default: () => {
    state.markdownRenders += 1;
    const React = (globalThis as { __probe_react__?: typeof import("react") }).__probe_react__;
    if (React) {
      return React.createElement("div", { "data-probe": state.markdownRenders });
    }
    return null;
  },
}));



class ObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.IntersectionObserver = ObserverStub as unknown as typeof IntersectionObserver;
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  },
);

import type { ServerEntry } from "../../../lib/api/types";
import type { Job, MessageItem, Turn } from "../../../lib/api/types";
import type { SessionTimeline, TurnTimeline } from "./model";
import { Markdown } from "../../../components/Markdown";
import { AssistantProse, ThinkingBlock } from "./rows";
import { Timeline } from "./Timeline";

const SERVER: ServerEntry = {
  id: "srv_local",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-11-09T10:00:00",
};

function makeTurn(overrides: Partial<Turn>): Turn {
  return {
    turn_id: "tn_x",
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
    created_at: "2026-11-09T10:00:00",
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

function makeMessage(id: number, turnId: string, text: string): MessageItem {
  return {
    id,
    turn_id: turnId,
    session_id: "cs_1",
    message_id: `m_${id}`,
    role: "assistant",
    subagent: null,
    origin: "agent",
    content: [],
    text,
    synthetic_message_id: false,
    started_at: "2026-11-09T10:00:00",
    ended_at: "2026-11-09T10:00:01",
  };
}

function makeEntry(turn: Turn, messages: MessageItem[]): TurnTimeline {
  return {
    turn,
    jobs: [] as Job[],
    messages,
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

function makeTimeline(entries: TurnTimeline[]): SessionTimeline {
  const turns: Record<string, TurnTimeline> = {};
  const order: string[] = [];
  for (const entry of entries) {
    turns[entry.turn.turn_id] = entry;
    order.push(entry.turn.turn_id);
  }
  return { turns, order, queue: [] };
}


describe("before memo", () => {
  it("Markdown / ThinkingBlock / AssistantProse memo", () => {
    const memoType = Symbol.for("react.memo");
    for (const component of [Markdown, ThinkingBlock, AssistantProse]) {
      expect((component as unknown as { $$typeof: symbol }).$$typeof).toBe(memoType);
    }
  });
});

describe("documented behavior", () => {
  it("only change of turn: change turn of Markdown again execute", () => {

    const entryA = makeEntry(
      makeTurn({ turn_id: "tn_a", status: "completed" }),
      [makeMessage(1, "tn_a", "A willow lake sun dune body"), makeMessage(2, "tn_a", "A thorn brook rain wave body")],
    );
    const entryB = makeEntry(makeTurn({ turn_id: "tn_b", status: "running" }), []);
    entryB.live = {
      "m_live_b/assistant/null": {
        messageId: "m_live_b",
        role: "assistant",
        subagent: null,
        text: "B coral snow coral wind body",
        startedAt: "2026-11-09T10:00:02",
        appliedEventIds: { ev_1: true },
      },
    };
    const view = render(<Timeline server={SERVER} sessionId="cs_1" timeline={makeTimeline([entryA, entryB])} draftKey="draft" visible onQueueChanged={() => undefined} onError={() => undefined} />);

    expect(state.markdownRenders).toBe(3);



    const grownEntryB = {
      ...entryB,
      live: {
        "m_live_b/assistant/null": {
          messageId: "m_live_b",
          role: "assistant",
          subagent: null,
          text: "B coral snow coral wind body teal hazel coral sky",
          startedAt: "2026-11-09T10:00:02",
          appliedEventIds: { ev_1: true, ev_2: true },
        },
      },
    };
    act(() => {
      view.rerender(
        <Timeline
          server={SERVER}
          sessionId="cs_1"
          timeline={makeTimeline([entryA, grownEntryB as TurnTimeline])}
          draftKey="draft"
          visible
          onQueueChanged={() => undefined}
          onError={() => undefined}
        />,
      );
    });

    expect(state.markdownRenders).toBe(4);
    view.unmount();
  });

  it("streaming turn change only with text change", () => {


    const entryB = makeEntry(makeTurn({ turn_id: "tn_b2", status: "running" }), [
      makeMessage(3, "tn_b2", "B fern wood ridge lake body"),
    ]);
    entryB.live = {
      "m_live_b2/assistant/null": {
        messageId: "m_live_b2",
        role: "assistant",
        subagent: null,
        text: "B coral snow coral wind body",
        startedAt: "2026-11-09T10:00:02",
        appliedEventIds: { ev_1: true },
      },
    };

    const baseline = state.markdownRenders;
    const view = render(<Timeline server={SERVER} sessionId="cs_2" timeline={makeTimeline([entryB])} draftKey="draft" visible onQueueChanged={() => undefined} onError={() => undefined} />);

    expect(state.markdownRenders - baseline).toBe(2);

    const grownEntryB = {
      ...entryB,
      live: {
        "m_live_b2/assistant/null": {
          messageId: "m_live_b2",
          role: "assistant",
          subagent: null,
          text: "B coral snow coral wind body teal hazel coral sky",
          startedAt: "2026-11-09T10:00:02",
          appliedEventIds: { ev_1: true, ev_2: true },
        },
      },
    };
    act(() => {
      view.rerender(
        <Timeline
          server={SERVER}
          sessionId="cs_2"
          timeline={makeTimeline([grownEntryB as TurnTimeline])}
          draftKey="draft"
          visible
          onQueueChanged={() => undefined}
          onError={() => undefined}
        />,
      );
    });

    expect(state.markdownRenders).toBe(baseline + 3);
    view.unmount();
  });
});
