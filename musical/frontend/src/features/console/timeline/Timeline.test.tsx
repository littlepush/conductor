







//




import { act, fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ensureTurnHistoryFor } from "../../../lib/ws/client";


vi.mock("../../../lib/ws/client", () => ({
  ensureTurnHistoryFor: vi.fn(),
}));
const ensureTurnHistoryForMock = vi.mocked(ensureTurnHistoryFor);

import type { Job, MessageItem, Turn } from "../../../lib/api/types";
import type { ServerEntry } from "../../../lib/api/types";
import type { SessionTimeline, TurnTimeline } from "./model";
import type { UiHints } from "./store";
import { useTimelineStore } from "./store";
import { Timeline } from "./Timeline";
import { useInstanceUiStore } from "../../../stores/instanceUi";

const SERVER: ServerEntry = {
  id: "srv_local",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-11-03T10:00:00",
};

let turnSeq = 0;
function makeTurn(overrides: Partial<Turn> = {}): Turn {
  turnSeq += 1;
  return {
    turn_id: `tn_${turnSeq}`,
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
    created_at: `2026-11-03T10:0${turnSeq % 10}:00`,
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

function makeEntry(turn: Turn, messages: MessageItem[] = []): TurnTimeline {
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

function makeMessage(id: number, overrides: Partial<MessageItem> = {}): MessageItem {
  return {
    id,
    turn_id: "tn_1",
    session_id: "cs_1",
    message_id: `m_${id}`,
    role: "assistant",
    subagent: null,
    origin: "agent",
    content: [],
    text: "body",
    synthetic_message_id: false,
    started_at: "2026-11-03T10:00:00",
    ended_at: "2026-11-03T10:00:01",
    ...overrides,
  };
}

function makeJob(overrides: Partial<Job> = {}): Job {
  return {
    job_id: "jb_1",
    turn_id: "tn_a",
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
    started_at: "2026-11-03T10:00:01",
    finished_at: "2026-11-03T10:00:40",
    created_at: "2026-11-03T10:00:00",
    wait_kind: null,
    waiting_request: null,
  inputs: null,
    attempt_no: null,
    previous_job_id: null,
    ...overrides,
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



const roObservers: { callback: ResizeObserverCallback; elements: Set<Element> }[] = [];

class ResizeObserverStub {
  callback: ResizeObserverCallback;
  elements = new Set<Element>();
  constructor(callback: ResizeObserverCallback) {
    this.callback = callback;
    roObservers.push(this);
  }
  observe(el: Element): void {
    this.elements.add(el);
  }
  unobserve(el: Element): void {
    this.elements.delete(el);
  }
  disconnect(): void {
    this.elements.clear();
  }
}


function fireResize(): void {
  for (const observer of roObservers) {
    const targets = observer.elements.size;
    for (let i = 0; i < targets; i += 1) {
      observer.callback([], observer as unknown as ResizeObserver);
    }
  }
}



interface IOStub {
  callback: IntersectionObserverCallback;
  elements: Set<Element>;
}

const ioObservers: IOStub[] = [];

class IntersectionObserverStub {
  callback: IntersectionObserverCallback;
  elements = new Set<Element>();
  constructor(callback: IntersectionObserverCallback) {
    this.callback = callback;
    ioObservers.push(this);
  }
  observe(el: Element): void {
    this.elements.add(el);
  }
  unobserve(el: Element): void {
    this.elements.delete(el);
  }
  disconnect(): void {
    this.elements.clear();
  }
}


function fireIntersection(): void {
  for (const observer of ioObservers) {
    const entries = [...observer.elements].map(
      (target) =>
        ({
          target,
          isIntersecting: true,
        }) as IntersectionObserverEntry,
    );
    if (entries.length > 0) {
      observer.callback(entries, observer as unknown as IntersectionObserver);
    }
  }
}


globalThis.IntersectionObserver =
  IntersectionObserverStub as unknown as typeof IntersectionObserver;



interface ScrollGeometry {
  scrollTop: number;
  scrollHeight: number;
  clientHeight: number;
}

function stubScrollGeometry(el: HTMLElement, geometry: ScrollGeometry): void {
  for (const key of ["scrollTop", "scrollHeight", "clientHeight"] as const) {
    Object.defineProperty(el, key, {
      get: () => geometry[key],
      set: (value: number) => {
        geometry[key] = value;
      },
      configurable: true,
    });
  }
}

function renderTimeline(timeline: SessionTimeline, waitingDetailsPending = false) {
  return render(
    <Timeline
      server={SERVER}
      sessionId="cs_1"
      timeline={timeline}
      draftKey="draft"
      visible
      waitingDetailsPending={waitingDetailsPending}
      onQueueChanged={() => undefined}
      onError={() => undefined}
    />,
  );
}

it("renders a focusable wait target before job details arrive", () => {
  const { container, getByText } = renderTimeline(makeTimeline([makeEntry(makeTurn())]), true);

  expect(container.querySelector("[data-human-wait]")).toBeTruthy();
  expect(getByText("WAITING FOR DETAILS")).toBeTruthy();
});




function mountWithGeometry(timeline: SessionTimeline, geometry: ScrollGeometry) {
  const { container, rerender } = renderTimeline(timeline);
  const viewport = container.querySelector('[class*="overlay-scroll"]') as HTMLElement;
  stubScrollGeometry(viewport, geometry);
  return { container, viewport, rerender };
}

const EMPTY_HINTS: UiHints = {
  collapsedJobs: [],
  expandedTools: [],
  expandedThinking: [],
  menuOpen: false,
  inspectorTab: "turn",
  downloadArtifacts: [],
};

beforeEach(() => {
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
  roObservers.length = 0;
  turnSeq = 0;
  useTimelineStore.setState({
    sessions: {},
    hydrated: {},
    enriched: {},
    inflight: {},
    followRequests: {},
    locateRequests: {},
    uiHints: EMPTY_HINTS,
  });
  // Timeline now reads and writes instanceUi timelineScroll across mounts
  // (save on unmount + restore on remount, Issue #277 item 5); reset it
  // between tests so one test's position cannot pollute the next
  useInstanceUiStore.setState({ byKey: {} });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Timeline scroll", () => {
it("load:turn (event / jobs), only", () => {
    const a = makeEntry(makeTurn({ turn_id: "tn_a" }));
    const b = makeEntry(makeTurn({ turn_id: "tn_b" }));

    const timeline = makeTimeline([a, b]);
    useTimelineStore.setState({ sessions: { [`${SERVER.id}/cs_1`]: timeline } });
    renderTimeline(timeline);

    fireIntersection();
    const ensured = ensureTurnHistoryForMock.mock.calls.map((call) => call[2]?.turn_id);
    expect(ensured).toContain("tn_a");
    expect(ensured).toContain("tn_b");

    fireIntersection();
    expect(ensureTurnHistoryForMock.mock.calls.length).toBe(2);
  });

  it("renders turn list changes from empty to populated", () => {

    const store = useTimelineStore.getState();
    store.ingestFrames(SERVER, "cs_1", [
      { frame: "turn", turn_id: "tn_a", turn: makeTurn({ turn_id: "tn_a" }) },
      { frame: "turn", turn_id: "tn_b", turn: makeTurn({ turn_id: "tn_b" }) },
    ]);
    const key = `${SERVER.id}/cs_1`;
    expect(useTimelineStore.getState().followRequests[key]).toBeDefined();

    renderTimeline(useTimelineStore.getState().sessions[key]);
    expect(useTimelineStore.getState().followRequests[key]).toBeUndefined();
  });

  it("remount restores the reading position: no bottom jump, restore once content is tall enough, no follow after", () => {
    // Issue #277 item 5: the mobile single instance unmounts on session
    // switch and remounts on return; the history reload (0->N fill) used
    // to overwrite the saved reading position with the bottom
    const key = `${SERVER.id}/cs_1`;
    useInstanceUiStore.getState().save(key, { timelineScroll: 180 });
    try {
      // store side: returning to the session reloads it -> follow request set
      useTimelineStore.getState().ingestFrames(SERVER, "cs_1", [
        { frame: "turn", turn_id: "tn_a", turn: makeTurn({ turn_id: "tn_a" }) },
      ]);
      // at remount the viewport is still empty (history not read back yet,
      // scrollHeight == clientHeight)
      const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 400, clientHeight: 400 };
      mountWithGeometry(useTimelineStore.getState().sessions[key], geometry);
      // the follow request is consumed without jumping to the bottom (a
      // session with a saved reading position is not treated as a first open)
      expect(useTimelineStore.getState().followRequests[key]).toBeUndefined();
      // history read back: once the content grows the position lands on the
      // saved value (not the bottom 600)
      geometry.scrollHeight = 1000;
      fireResize();
      expect(geometry.scrollTop).toBe(180);
      // no bottom-sticking after the restore: further content growth must
      // not pull the reading position back to the bottom
      geometry.scrollHeight = 1400;
      fireResize();
      expect(geometry.scrollTop).toBe(180);
    } finally {
      useInstanceUiStore.getState().clear(key);
    }
  });

  it("open session when height", () => {
    const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 600, clientHeight: 400 };
    mountWithGeometry(makeTimeline([makeEntry(makeTurn())]), geometry);

    geometry.scrollHeight = 900;
    fireResize();
    expect(geometry.scrollTop).toBe(0);
  });

  it("when content height ()", () => {
    const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 600, clientHeight: 400 };
    const { viewport } = mountWithGeometry(makeTimeline([makeEntry(makeTurn())]), geometry);

    geometry.scrollTop = 200;
    fireEvent.scroll(viewport);

    geometry.scrollHeight = 800;
    fireResize();
    expect(geometry.scrollTop).toBe(800);
  });

  it("user restore", () => {
    const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 600, clientHeight: 400 };
    const { viewport } = mountWithGeometry(makeTimeline([makeEntry(makeTurn())]), geometry);
    geometry.scrollTop = 200;
    fireEvent.scroll(viewport);

    geometry.scrollTop = 100;
    fireEvent.scroll(viewport);
    geometry.scrollHeight = 900;
    fireResize();
    expect(geometry.scrollTop).toBe(100);

    geometry.scrollTop = 495;
    fireEvent.scroll(viewport);
    geometry.scrollHeight = 1100;
    fireResize();
    expect(geometry.scrollTop).toBe(1100);
  });

  it("new turn (send /) restore follow", () => {
    const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 600, clientHeight: 400 };
    const one = makeTimeline([makeEntry(makeTurn())]);
    const { viewport, rerender } = mountWithGeometry(one, geometry);

    geometry.scrollTop = 50;
    fireEvent.scroll(viewport);
    const two = makeTimeline([makeEntry(makeTurn({ turn_id: "tn_old" })), makeEntry(makeTurn())]);
    rerender(
      <Timeline
        server={SERVER}
        sessionId="cs_1"
        timeline={two}
        draftKey="draft"
        visible
        onQueueChanged={() => undefined}
        onError={() => undefined}
      />,
    );
    expect(geometry.scrollTop).toBe(geometry.scrollHeight);

    geometry.scrollHeight = 1200;
    fireResize();
    expect(geometry.scrollTop).toBe(1200);
  });

  it("send empty", () => {
    useTimelineStore.getState().requestFollow("srv_local", "cs_1");
    const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 0, clientHeight: 400 };

    mountWithGeometry({ turns: {}, order: [], queue: [] }, geometry);

    geometry.scrollHeight = 500;
    fireResize();
    expect(geometry.scrollTop).toBe(500);

    expect(useTimelineStore.getState().consumeFollowRequest("srv_local", "cs_1")).toBe(false);
  });

  it("test data configuration thinking default expand; (without configuration) default collapse", () => {
    const entry = makeEntry(makeTurn(), [
      makeMessage(5, { role: "reasoning", text: "Reasoning details", started_at: "2026-11-03T10:00:00", ended_at: "2026-11-03T10:00:06" }),
    ]);

    const first = renderTimeline(makeTimeline([entry]));
    expect(first.container.querySelector('[class*="thinkingBody"]')).toBeNull();
    first.unmount();

    useTimelineStore.setState({ uiHints: { ...EMPTY_HINTS, expandedThinking: ["m5"] } });
    const second = renderTimeline(makeTimeline([entry]));
    expect(second.container.querySelector('[class*="thinkingBody"]')).not.toBeNull();
  });

  it("scroll (message scroll,S2 input)", () => {
    const entry = makeEntry(makeTurn());
    const withQueue: SessionTimeline = {
      ...makeTimeline([entry]),
      queue: [
        {
          queue_id: "qu_1",
          session_id: "cs_1",
          created_at: "2026-11-03T10:00:00",
          provider: "opencode",
          agent: null,
          thought_level: null,
          model: null,
          workdir: "/repo",
          prompt: [{ type: "text", text: "queued message" }],
          conductor_template: null,
          preferred: false,
        },
      ],
    };
    const { container } = renderTimeline(withQueue);
    const viewport = container.querySelector('[class*="overlay-scroll"]');
    const queueSection = container.querySelector('[class*="queueSection"], [class*="section"]');
    expect(queueSection).not.toBeNull();

    expect(viewport?.contains(queueSection as Node)).toBe(false);
  });
});

describe("Timeline button (2026-11-07 user)", () => {
  const findButton = (container: HTMLElement) => container.querySelector('[class*="scrollToBottom"]');




  function mountButtonCase(geometry: ScrollGeometry) {
    const mounted = mountWithGeometry(makeTimeline([makeEntry(makeTurn())]), geometry);
    fireEvent.scroll(mounted.viewport);
    return mounted;
  }

  it("≥40px show (open session → button), hide", () => {
    const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 1000, clientHeight: 300 };
    const { container, viewport } = mountButtonCase(geometry);

    expect(findButton(container)).not.toBeNull();
    expect(findButton(container)?.className).not.toContain("Hidden");

    geometry.scrollTop = 695;
    fireEvent.scroll(viewport);
    expect(findButton(container)?.className).toContain("Hidden");

    geometry.scrollTop = 500;
    fireEvent.scroll(viewport);
    expect(findButton(container)?.className).not.toContain("Hidden");
  });

  it("when show (scrollHeight == scrollTop + clientHeight)", () => {
    const geometry: ScrollGeometry = { scrollTop: 700, scrollHeight: 1000, clientHeight: 300 };
    const { container } = mountButtonCase(geometry);
    expect(findButton(container)?.className).toContain("Hidden");
  });

  it("empty when show (scrollHeight == clientHeight, 0)", () => {
    const { container } = mountWithGeometry({ turns: {}, order: [], queue: [] }, {
      scrollTop: 0,
      scrollHeight: 0,
      clientHeight: 400,
    });
    fireEvent.scroll(container.querySelector('[class*="overlay-scroll"]') as HTMLElement);
    expect(findButton(container)?.className).toContain("Hidden");
  });

  it("content (restore)", () => {
    const geometry: ScrollGeometry = { scrollTop: 0, scrollHeight: 1000, clientHeight: 300 };
    const { container, viewport } = mountButtonCase(geometry);
    const scrollTo = vi.fn();
    viewport.scrollTo = scrollTo;
    fireEvent.click(findButton(container) as Element);
    expect(scrollTo).toHaveBeenCalledWith({ top: 1000, behavior: "smooth" });
  });
});

describe("Timeline request (locateRequests)", () => {
  beforeEach(() => {

    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => ({ items: [] }) })));
  });

  it("turn locate: turn scroll (block:\"start\")", async () => {
    const a = makeEntry(makeTurn({ turn_id: "tn_a" }));
    const timeline = makeTimeline([a]);
    useTimelineStore.setState({ sessions: { "srv_local/cs_1": timeline } });
    const { container } = mountWithGeometry(timeline, { scrollTop: 0, scrollHeight: 1000, clientHeight: 300 });
    const section = container.querySelector('[data-turn-id="tn_a"]') as HTMLElement;
    const scrollIntoView = vi.fn();
    section.scrollIntoView = scrollIntoView;
    act(() => {
      useTimelineStore.getState().requestLocate("srv_local", "cs_1", "turn", "tn_a");
    });
    await act(async () => {
      await new Promise((resolve) => requestAnimationFrame(resolve));
    });
    expect(scrollIntoView).toHaveBeenCalledWith({ behavior: "smooth", block: "start" });

    expect(useTimelineStore.getState().locateRequests["srv_local/cs_1"]).toBeUndefined();
  });

  it("job locate: query job during scroll (with)", async () => {


    const a = makeEntry(makeTurn({ turn_id: "tn_a" }));
    a.jobs = [
      makeJob({ job_id: "jb_1", seq: 1, status: "running", started_at: "2026-11-03T10:00:01", finished_at: null }),
      makeJob({ job_id: "jb_2", seq: 2, status: "running", started_at: "2026-11-03T10:00:41", finished_at: null }),
    ];
    const timeline = makeTimeline([a]);
    useTimelineStore.setState({ sessions: { "srv_local/cs_1": timeline } });
    const { container } = mountWithGeometry(timeline, { scrollTop: 0, scrollHeight: 1000, clientHeight: 300 });
    const jobHeader = container.querySelector('[data-job-id="jb_1"]') as HTMLElement;
    expect(jobHeader).not.toBeNull();
    const scrollIntoView = vi.fn();
    jobHeader.scrollIntoView = scrollIntoView;
    act(() => {
      useTimelineStore.getState().requestLocate("srv_local", "cs_1", "job", "jb_1");
    });
    await act(async () => {
      await new Promise((resolve) => requestAnimationFrame(resolve));
    });
    expect(scrollIntoView).toHaveBeenCalledWith({ behavior: "smooth", block: "center" });
  });

  it("hide instance (visible=false) request", () => {
    const a = makeEntry(makeTurn({ turn_id: "tn_a" }));
    const timeline = makeTimeline([a]);
    useTimelineStore.setState({ sessions: { "srv_local/cs_1": timeline } });
    render(
      <Timeline
        server={SERVER}
        sessionId="cs_1"
        timeline={timeline}
        draftKey="draft"
        visible={false}
        onQueueChanged={() => undefined}
        onError={() => undefined}
      />,
    );
    act(() => {
      useTimelineStore.getState().requestLocate("srv_local", "cs_1", "turn", "tn_a");
    });

    expect(useTimelineStore.getState().locateRequests["srv_local/cs_1"]).toBeDefined();
  });
});
