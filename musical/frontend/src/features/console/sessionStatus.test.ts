

import { describe, expect, it } from "vitest";

import type { SessionItem, Turn } from "../../lib/api/types";
import { sessionDot, sessionMetaFirstLabel } from "./sessionStatus";
import { shortId, turnStatusRender } from "./SessionHeader";

function makeSession(activeTurn: Partial<Turn> | null): SessionItem {
  return {
    session_id: "cs_x",
    title: "t",
    default_provider: "opencode",
    default_workdir: "~/p",
    default_model: null,
    created_at: "2026-10-27T10:00:00",
    updated_at: "2026-10-27T10:00:00",
    active_turn: activeTurn ? ({ status: "running", ...activeTurn } as Turn) : null,
  };
}


function makeSessionWithLastStatus(
  lastTurnStatus: string | null,
  activeTurn: Partial<Turn> | null = null,
): SessionItem {
  return { ...makeSession(activeTurn), last_turn_status: lastTurnStatus };
}

describe("sessionDot", () => {
  it("empty → warn(design S2.4)", () => {
    expect(sessionDot(null, true)).toBe("warn");
  });

  it("in progress turn running → warn", () => {
    expect(sessionDot(makeSession({ status: "running" }), false)).toBe("warn");
  });

  it("in progress turn waiting_human → wait(empty + and)", () => {
    expect(sessionDot(makeSession({ status: "waiting_human" }), false)).toBe("wait");
  });

  it("failed / error → err", () => {
    expect(sessionDot(makeSession({ status: "failed" }), false)).toBe("err");
    expect(sessionDot(makeSession({ status: "error" }), false)).toBe("err");
  });

  it("without in progress turn → ok", () => {
    expect(sessionDot(makeSession(null), false)).toBe("ok");
  });
});

describe("sessionDot · last_turn_status server (Issue #12)", () => {
  it("new turn terminal state failed → err(failure fix: without)", () => {
    expect(sessionDot(makeSessionWithLastStatus("failed"), false)).toBe("err");
  });

  it("new turn terminal state error / incomplete()→ err", () => {
    expect(sessionDot(makeSessionWithLastStatus("error"), false)).toBe("err");
    expect(sessionDot(makeSessionWithLastStatus("incomplete"), false)).toBe("err");
  });

  it("new turn terminal state completed → ok", () => {
    expect(sessionDot(makeSessionWithLastStatus("completed"), false)).toBe("ok");
  });

  it("new turn terminal state cancelled → dim(Issue #53: cancel after without)", () => {
    expect(sessionDot(makeSessionWithLastStatus("cancelled"), false)).toBe("dim");
  });

  it("new turn in progress pending / running → warn,waiting_human → wait", () => {
    expect(sessionDot(makeSessionWithLastStatus("pending"), false)).toBe("warn");
    expect(sessionDot(makeSessionWithLastStatus("running"), false)).toBe("warn");
    expect(sessionDot(makeSessionWithLastStatus("waiting_human"), false)).toBe("wait");
  });

  it("waiting_human (server waiting) during → wait: waiting turn keep running", () => {


    const waiting = { ...makeSessionWithLastStatus("running"), waiting_human: true };
    expect(sessionDot(waiting, false)).toBe("wait");

    const legacy = { ...makeSession({ status: "running" }), waiting_human: true };
    expect(sessionDot(legacy, false)).toBe("wait");

    expect(sessionDot({ ...makeSessionWithLastStatus("running"), waiting_human: false }, false)).toBe("warn");
  });

  it("uses the error status for a failed waiting-human turn with a stale marker", () => {
    expect(sessionDot({ ...makeSessionWithLastStatus("failed"), waiting_human: true }, false)).toBe("err");
  });

  it("in progress when and active_turn ()", () => {
    const session = makeSessionWithLastStatus("running", { status: "running" });
    expect(session.active_turn?.status).toBe("running");
    expect(sessionDot(session, false)).toBe("warn");
  });

  it("last_turn_status active_turn: terminal state failed +", () => {

    const session = makeSessionWithLastStatus("failed", null);
    expect(session.active_turn).toBeNull();
    expect(sessionDot(session, false)).toBe("err");
  });

  it("without turn of session (last_turn_status null)→ ok", () => {
    expect(sessionDot(makeSessionWithLastStatus(null), false)).toBe("ok");
  });
});

describe("sessionDot · (2026-11-06 user request, state stores/unreadSessions.ts)", () => {
  it("unread + new turn terminal state completed → info(after)", () => {
    expect(sessionDot(makeSessionWithLastStatus("completed"), false, true)).toBe("info");
  });

  it("unread + without turn of session ()→ info", () => {
    expect(sessionDot(makeSessionWithLastStatus(null), false, true)).toBe("info");
    expect(sessionDot(makeSession(null), false, true)).toBe("info");
  });

  it("maps running to the warning status", () => {
    expect(sessionDot(makeSessionWithLastStatus("running"), false, true)).toBe("warn");
  });

  it("maps waiting_human to the waiting status", () => {
    expect(sessionDot(makeSessionWithLastStatus("waiting_human"), false, true)).toBe("wait");
  });

  it("maps failed to the error status", () => {
    expect(sessionDot(makeSessionWithLastStatus("failed"), false, true)).toBe("err");
  });

  it("maps user cancellation to the dim status", () => {
    expect(sessionDot(makeSessionWithLastStatus("cancelled"), false, true)).toBe("dim");
  });

  it("session keep (unread default false, old)", () => {
    expect(sessionDot(makeSessionWithLastStatus("completed"), false)).toBe("ok");
  });
});

describe("sessionMetaFirstLabel · (Issue #115)", () => {
  it("regular session show default_provider", () => {
    expect(sessionMetaFirstLabel(makeSession(null))).toBe("opencode");
  });

  it("template mode session with session template", () => {

    const templateSession = { ...makeSession(null), default_provider: null, first_template_name: "Archetector" };
    expect(sessionMetaFirstLabel(templateSession)).toBe("Archetector");
  });

  it("default_provider template session after turn show", () => {
    const both = { ...makeSession(null), first_template_name: "Archetector" };
    expect(sessionMetaFirstLabel(both)).toBe("opencode");
  });

  it("shows an em dash when a session has no turn metadata", () => {
    const plain = { ...makeSession(null), default_provider: null, first_template_name: null };
    expect(sessionMetaFirstLabel(plain)).toBe("—");
  });

  it("shows an em dash when session metadata is unavailable", () => {
    expect(sessionMetaFirstLabel(null)).toBe("—");
    expect(sessionMetaFirstLabel(undefined)).toBe("—");
    const legacy = { ...makeSession(null), default_provider: null };
    delete (legacy as Partial<SessionItem>).first_template_name;
    expect(sessionMetaFirstLabel(legacy)).toBe("—");
  });
});

describe("session header state text (Issue #11: session_id instead of turn_id)", () => {
  it("shortId before + 8 position (design cs_01J9X4KM rule)", () => {
    expect(shortId("cs_01jbj0q4wfhp4s8f6pz87jmvy3")).toBe("cs_01jbj0q4");
    expect(shortId("tn_01J9X4KM8W2H3J4K5L6M7N8")).toBe("tn_01J9X4KM");
  });

  it("state text before = session_id turn_id", () => {
    const base = makeSession({}).active_turn as Turn;
    const entry = {
      turn: {
        ...base,
        turn_id: "tn_zzzzzz999",
        status: "waiting_human",
        wait_kind: "agent_question" as const,
        started_at: "2026-10-25T14:00:00",
      },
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
    };
    const render = turnStatusRender(entry, new Date("2026-10-25T14:01:12").getTime(), "cs_01jbj0q4wfhp4s8f6pz87jmvy3");
    expect(render?.text.startsWith("cs_01jbj0q4 · WAITING HUMAN")).toBe(true);
    expect(render?.text).not.toContain("tn_");
  });

  it("terminal state turn of state text also with session_id before", () => {
    const base = makeSession({}).active_turn as Turn;
    const entry = {
      turn: {
        ...base,
        turn_id: "tn_x",
        status: "completed",
        started_at: "2026-10-25T14:00:00",
        finished_at: "2026-10-25T14:04:12",
        duration_ms: 252000,
      },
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
    };
    const render = turnStatusRender(entry, Date.now(), "cs_abc");
    expect(render?.text).toBe("cs_abc · COMPLETED · 04:12");
  });
});
