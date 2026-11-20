// MobileComposer send-button and human-takeover tests (2026-11-20 Issue #277):
// - running turn: empty text -> STOP, text -> QUEUE (same shared sendButtonState
//   as the web Composer), clearing the text returns to STOP;
// - Enter submits (append turn / queue), Shift+Enter only inserts a newline;
// - declared human text wait takeover: the button slot becomes INTERRUPT +
//   SUBMIT, SUBMIT is disabled with empty text and enabled with text, the
//   submit goes to the human-input endpoint, and the normal message draft
//   stays frozen and untouched.

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { appendTurn } from "../../lib/api/sessions";
import { submitHumanInput } from "../../lib/api/turns";
import type { Job, ServerEntry, SessionDetail, Turn } from "../../lib/api/types";
import type { SessionTimeline } from "../../features/console/timeline/model";
import { useTimelineStore } from "../../features/console/timeline/store";
import { useDraftStore } from "../../stores/draft";
import { MobileComposer } from "./MobileComposer";

vi.mock("../../lib/api/sessions", async () => {
  const actual = await vi.importActual("../../lib/api/sessions");
  return {
    ...actual,
    appendTurn: vi.fn().mockResolvedValue(undefined),
    createSession: vi.fn().mockResolvedValue({ session_id: "cs_new" }),
  };
});

vi.mock("../../lib/api/turns", async () => {
  const actual = await vi.importActual("../../lib/api/turns");
  return {
    ...actual,
    cancelTurn: vi.fn().mockResolvedValue(undefined),
    submitHumanInput: vi
      .fn()
      .mockResolvedValue({ job_id: "jb_1", status: "completed" }),
  };
});

vi.mock("../../lib/api/providers", async () => {
  const actual = await vi.importActual("../../lib/api/providers");
  return {
    ...actual,
    fetchMetadata: vi.fn().mockResolvedValue({ data: { providers: [] } }),
  };
});

vi.mock("../../lib/api/templates", async () => {
  const actual = await vi.importActual("../../lib/api/templates");
  return {
    ...actual,
    listTemplates: vi.fn().mockResolvedValue({ items: [] }),
  };
});

const SERVER: ServerEntry = {
  id: "srv_local",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-11-20T10:00:00",
};

const SESSION = {
  session_id: "cs_1",
  title: "test session",
  active_turn: { turn_id: "tn_1" },
} as unknown as SessionDetail;

/** Seed a timeline with a running turn (in-flight detection reads the timeline
 *  store, same as production). All turn parameter fields are explicit null so
 *  the G6 draft backfill writes nulls, exactly like a real turn payload. */
function seedRunningTimeline(jobs: Job[] = []): void {
  const turn = {
    turn_id: "tn_1",
    session_id: "cs_1",
    status: "running",
    provider: "opencode",
    agent: null,
    thought_level: null,
    template_name: null,
    model: null,
  } as unknown as Turn;
  const timeline: SessionTimeline = {
    turns: {
      tn_1: {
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
      },
    },
    order: ["tn_1"],
    queue: [],
  };
  useTimelineStore.setState({ sessions: { "srv_local/cs_1": timeline } });
}

/** A waiting job for a declared human text wait (form = input: empty options). */
function makeWaitingJob(): Job {
  return {
    job_id: "jb_1",
    turn_id: "tn_1",
    session_id: "cs_1",
    status: "waiting_human",
    wait_kind: "declared",
    waiting_request: { kind: "input", title: "", description: "", options: [] },
  } as unknown as Job;
}

function renderComposer() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={client}>
        <MobileComposer server={SERVER} session={SESSION} draftKey="cs_1" />
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  useTimelineStore.setState({ sessions: {} });
  useDraftStore.getState().updateDraft("cs_1", { text: "", attachments: [] });
});

describe("MobileComposer send button (Issue #277 item 1)", () => {
  it("shows STOP with no QUEUE for empty text while running", () => {
    seedRunningTimeline();
    renderComposer();
    expect(screen.getByText("■ STOP")).toBeTruthy();
    expect(screen.queryByText("QUEUE")).toBeNull();
  });

  it("switches to QUEUE with text while running and back to STOP when cleared", () => {
    seedRunningTimeline();
    renderComposer();
    const textarea = screen.getByPlaceholderText("Type a message…");
    fireEvent.change(textarea, { target: { value: "hello" } });
    expect(screen.getByText("QUEUE")).toBeTruthy();
    expect(screen.queryByText("■ STOP")).toBeNull();
    fireEvent.change(textarea, { target: { value: "" } });
    expect(screen.getByText("■ STOP")).toBeTruthy();
  });

  it("Enter submits an appended turn, Shift+Enter only newline", async () => {
    seedRunningTimeline();
    renderComposer();
    const textarea = screen.getByPlaceholderText("Type a message…");
    fireEvent.change(textarea, { target: { value: "queued message" } });
    fireEvent.keyDown(textarea, { key: "Enter", shiftKey: true });
    expect(appendTurn).not.toHaveBeenCalled();
    fireEvent.keyDown(textarea, { key: "Enter" });
    await waitFor(() => expect(appendTurn).toHaveBeenCalledTimes(1));
    // after the submit the draft is cleared and the button returns to STOP
    expect(useDraftStore.getState().drafts["cs_1"]?.text).toBe("");
  });
});

describe("MobileComposer chip option flyout (Issue #277 item 3)", () => {
  it("opens above the chip row in a non-scrolling layer and closes on outside tap", () => {
    seedRunningTimeline();
    renderComposer();
    // closed at first: no scrim and no "none" option button (the TEMPLATE
    // chip itself still displays the value "none")
    expect(screen.queryByLabelText("close options")).toBeNull();
    expect(screen.queryByRole("button", { name: "none" })).toBeNull();
    // open the TEMPLATE flyout
    fireEvent.click(screen.getByText("TEMPLATE"));
    // the flyout renders its option list (the mocked template list is empty,
    // so only the "none" entry) — the option is a button named exactly "none",
    // while the chip itself reads "TEMPLATE none"
    expect(screen.getByRole("button", { name: "none" })).toBeTruthy();
    // ... together with the outside-tap scrim
    const scrim = screen.getByLabelText("close options");
    expect(scrim).toBeTruthy();
    // tapping the scrim closes the flyout (the chip value "none" stays)
    fireEvent.click(scrim);
    expect(screen.queryByLabelText("close options")).toBeNull();
    expect(screen.queryByRole("button", { name: "none" })).toBeNull();
  });

  it("switching chips replaces the open flyout", () => {
    seedRunningTimeline();
    renderComposer();
    fireEvent.click(screen.getByText("TEMPLATE"));
    expect(screen.getByText("GET /API/TEMPLATES")).toBeTruthy();
    fireEvent.click(screen.getByText("MODEL"));
    // the model flyout has no source footer, the template one is gone
    expect(screen.queryByText("GET /API/TEMPLATES")).toBeNull();
    expect(screen.getByLabelText("close options")).toBeTruthy();
  });
});

describe("MobileComposer declared human text takeover (Issue #277 item 2)", () => {
  it("shows INTERRUPT + SUBMIT while waiting, SUBMIT toggles with text", () => {
    seedRunningTimeline([makeWaitingJob()]);
    useDraftStore.getState().updateDraft("cs_1", { text: "normal draft" });
    renderComposer();
    expect(screen.getByText("INTERRUPT")).toBeTruthy();
    const submit = screen.getByText("SUBMIT") as HTMLButtonElement;
    expect(submit.disabled).toBe(true);
    fireEvent.change(screen.getByPlaceholderText(/Type your input/), {
      target: { value: "human answer" },
    });
    expect((screen.getByText("SUBMIT") as HTMLButtonElement).disabled).toBe(false);
    // the takeover input does not touch the normal message draft
    expect(useDraftStore.getState().drafts["cs_1"]?.text).toBe("normal draft");
  });

  it("SUBMIT posts to the human-input endpoint", async () => {
    seedRunningTimeline([makeWaitingJob()]);
    renderComposer();
    fireEvent.change(screen.getByPlaceholderText(/Type your input/), {
      target: { value: "  human answer  " },
    });
    fireEvent.click(screen.getByText("SUBMIT"));
    await waitFor(() => expect(submitHumanInput).toHaveBeenCalledTimes(1));
    expect(submitHumanInput).toHaveBeenCalledWith(
      SERVER,
      "cs_1",
      "tn_1",
      { text: "human answer" },
    );
    // the human answer does not go through the normal message channel
    expect(appendTurn).not.toHaveBeenCalled();
  });
});
