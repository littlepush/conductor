








import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Job, Turn } from "../../../lib/api/types";
import type { ServerEntry } from "../../../lib/api/types";
import type { TurnTimeline } from "./model";
import { useTimelineStore } from "./store";

const SERVER: ServerEntry = {
  id: "srv_local",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { type: "none" },
  createdAt: "2026-10-27T10:00:00",
};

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

function makeEntry(turn: Turn): TurnTimeline {
  return {
    turn,
    jobs: [] as Job[],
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

beforeEach(() => {

  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => ({ items: [] }) })));
});

afterEach(() => {
  vi.unstubAllGlobals();
  useTimelineStore.setState({
    sessions: {},
    sessionVersions: {},
    selection: {},
    hydrated: {},
    inflight: {},
    enriched: {},
    enrichInflight: {},
    enrichQueued: {},
    followRequests: {},
    locateRequests: {},
  });
});

describe("timeline store selection", () => {
  it("seedSession during new turn", () => {
    const older = makeEntry(makeTurn({ turn_id: "tn_old", created_at: "2026-10-25T14:00:00" }));
    const newer = makeEntry(makeTurn({ turn_id: "tn_new", created_at: "2026-10-25T14:01:00" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [older, newer], []);
    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBe("tn_new");
  });

  it("selectTurn turn", () => {
    const older = makeEntry(makeTurn({ turn_id: "tn_old", created_at: "2026-10-25T14:00:00" }));
    const newer = makeEntry(makeTurn({ turn_id: "tn_new", created_at: "2026-10-25T14:01:00" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [older, newer], []);
    useTimelineStore.getState().selectTurn("srv_local", "cs_1", "tn_old");
    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBe("tn_old");
  });

  it("select when new turn → new", () => {
    const first = makeEntry(makeTurn({ turn_id: "tn_1", created_at: "2026-10-25T14:00:00" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [first], []);
    useTimelineStore.setState({ selection: {} });
    const second = makeTurn({ turn_id: "tn_2", created_at: "2026-10-25T14:02:00" });
    useTimelineStore.getState().ingestFrame(SERVER, "cs_1", { frame: "turn", turn_id: "tn_2", turn: second });
    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBe("tn_2");
  });

  it("select during new turn when new turn → new", () => {
    const first = makeEntry(makeTurn({ turn_id: "tn_1", created_at: "2026-10-25T14:00:00" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [first], []);
    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBe("tn_1");
    const second = makeTurn({ turn_id: "tn_2", created_at: "2026-10-25T14:02:00" });
    useTimelineStore.getState().ingestFrame(SERVER, "cs_1", { frame: "turn", turn_id: "tn_2", turn: second });
    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBe("tn_2");
  });

  it("turn when new turn → user select", () => {
    const older = makeEntry(makeTurn({ turn_id: "tn_old", created_at: "2026-10-25T14:00:00" }));
    const newer = makeEntry(makeTurn({ turn_id: "tn_new", created_at: "2026-10-25T14:01:00" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [older, newer], []);
    useTimelineStore.getState().selectTurn("srv_local", "cs_1", "tn_old");
    const third = makeTurn({ turn_id: "tn_3", created_at: "2026-10-25T14:03:00" });
    useTimelineStore.getState().ingestFrame(SERVER, "cs_1", { frame: "turn", turn_id: "tn_3", turn: third });
    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBe("tn_old");
  });

  it("resetSession during", () => {
    const first = makeEntry(makeTurn({ turn_id: "tn_1" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [first], []);
    useTimelineStore.getState().resetSession("srv_local", "cs_1");
    expect(useTimelineStore.getState().selection["srv_local/cs_1"]).toBeUndefined();
  });

  it("resetSession session of hydrated / enriched / inflight (hugo session JOBS empty)", () => {
    const first = makeEntry(makeTurn({ turn_id: "tn_1" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [first], []);

    useTimelineStore.setState({
      hydrated: { "srv_local/cs_1/tn_1": true, "srv_local/cs_1/tn_2": true, "srv_local/cs_9/tn_x": true },
      enriched: { "srv_local/cs_1/tn_1": true },
      inflight: { "srv_local/cs_1/tn_2": true },
      enrichQueued: {
        "srv_local/cs_1/tn_2": { force: true, live: true, markEnriched: true },
      },
    });
    useTimelineStore.getState().resetSession("srv_local", "cs_1");
    expect(useTimelineStore.getState().hydrated).toEqual({ "srv_local/cs_9/tn_x": true });
    expect(useTimelineStore.getState().enriched).toEqual({});
    expect(useTimelineStore.getState().inflight).toEqual({});
    expect(useTimelineStore.getState().enrichQueued).toEqual({});

    expect(useTimelineStore.getState().inflight["srv_local/cs_1/tn_1"]).toBeUndefined();
  });
});

describe("timeline store request", () => {
  it("requestFollow → consumeFollowRequest during ()", () => {
    useTimelineStore.getState().requestFollow("srv_local", "cs_new");
    expect(useTimelineStore.getState().consumeFollowRequest("srv_local", "cs_new")).toBe(true);

    expect(useTimelineStore.getState().consumeFollowRequest("srv_local", "cs_new")).toBe(false);
  });

  it("request return false(failure after key of after continue open)", () => {
    useTimelineStore.getState().requestFollow("srv_local", "cs_new");

    const stale = { ...useTimelineStore.getState().followRequests };
    for (const key of Object.keys(stale)) {
      stale[key] -= 11_000;
    }
    useTimelineStore.setState({ followRequests: stale });
    expect(useTimelineStore.getState().consumeFollowRequest("srv_local", "cs_new")).toBe(false);
  });

  it("different session of request", () => {
    useTimelineStore.getState().requestFollow("srv_local", "cs_a");
    expect(useTimelineStore.getState().consumeFollowRequest("srv_local", "cs_b")).toBe(false);
    expect(useTimelineStore.getState().consumeFollowRequest("srv_local", "cs_a")).toBe(true);
  });

  it("resetSession session request", () => {
    useTimelineStore.getState().requestFollow("srv_local", "cs_new");
    useTimelineStore.getState().resetSession("srv_local", "cs_new");
    expect(useTimelineStore.getState().consumeFollowRequest("srv_local", "cs_new")).toBe(false);
  });
});

describe("timeline store expandTurn(before)", () => {
  it("turn → expand", () => {
    const first = makeEntry(makeTurn({ turn_id: "tn_1" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [first], []);
    useTimelineStore.getState().toggleTurn("srv_local", "cs_1", "tn_1");
    expect(useTimelineStore.getState().sessions["srv_local/cs_1"].turns["tn_1"].collapsed).toBe(true);
    useTimelineStore.getState().expandTurn("srv_local", "cs_1", "tn_1");
    expect(useTimelineStore.getState().sessions["srv_local/cs_1"].turns["tn_1"].collapsed).toBe(false);
  });

  it("turn → keep expand (toggleTurn)", () => {
    const first = makeEntry(makeTurn({ turn_id: "tn_1" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [first], []);
    useTimelineStore.getState().expandTurn("srv_local", "cs_1", "tn_1");
    expect(useTimelineStore.getState().sessions["srv_local/cs_1"].turns["tn_1"].collapsed).toBe(false);
  });

  it("missing of turn → session state unchanged", () => {
    const first = makeEntry(makeTurn({ turn_id: "tn_1" }));
    useTimelineStore.getState().seedSession("srv_local", "cs_1", [first], []);
    const before = useTimelineStore.getState().sessions["srv_local/cs_1"];
    useTimelineStore.getState().expandTurn("srv_local", "cs_1", "tn_missing");
    expect(useTimelineStore.getState().sessions["srv_local/cs_1"]).toBe(before);
  });
});

describe("timeline store locateRequests()", () => {
  it("requestLocate → consumeLocateRequest during ()", () => {
    useTimelineStore.getState().requestLocate("srv_local", "cs_1", "turn", "tn_1");
    expect(useTimelineStore.getState().consumeLocateRequest("srv_local", "cs_1")).toEqual({
      kind: "turn",
      id: "tn_1",
      at: expect.any(Number),
    });

    expect(useTimelineStore.getState().consumeLocateRequest("srv_local", "cs_1")).toBe(null);
  });

  it("job locate request unchanged kind / id", () => {
    useTimelineStore.getState().requestLocate("srv_local", "cs_1", "job", "jb_1");
    expect(useTimelineStore.getState().consumeLocateRequest("srv_local", "cs_1")?.kind).toBe("job");
    expect(useTimelineStore.getState().consumeLocateRequest("srv_local", "cs_1")).toBe(null);
  });

  it("request return null(TTL and request 10 seconds)", () => {
    useTimelineStore.getState().requestLocate("srv_local", "cs_1", "turn", "tn_1");
    const stale = useTimelineStore.getState().locateRequests["srv_local/cs_1"];
    useTimelineStore.setState({
      locateRequests: { "srv_local/cs_1": { kind: "turn", id: "tn_1", at: (stale?.at ?? Date.now()) - 11_000 } },
    });
    expect(useTimelineStore.getState().consumeLocateRequest("srv_local", "cs_1")).toBe(null);
  });

  it("different session of request", () => {
    useTimelineStore.getState().requestLocate("srv_local", "cs_a", "turn", "tn_a");
    expect(useTimelineStore.getState().consumeLocateRequest("srv_local", "cs_b")).toBe(null);
    expect(useTimelineStore.getState().consumeLocateRequest("srv_local", "cs_a")?.id).toBe("tn_a");
  });

  it("resetSession session request", () => {
    useTimelineStore.getState().requestLocate("srv_local", "cs_1", "turn", "tn_1");
    useTimelineStore.getState().resetSession("srv_local", "cs_1");
    expect(useTimelineStore.getState().consumeLocateRequest("srv_local", "cs_1")).toBe(null);
  });
});




describe("timeline store enrichment timing", () => {
  function makeJob(overrides: Partial<Job> = {}): Job {
    return {
      job_id: "jb_1",
      turn_id: "tn_1",
      session_id: "cs_1",
      kind: "step",
      step_id: "design",
      iteration: 1,
      seq: 1,
      provider: "zcode",
      agent: null,
      conversation: null,
      status: "completed",
      exit_code: null,
      error_code: null,
      error_message: null,
      output: null,
      usage: null,
      format_retry_count: null,
      duration_ms: null,
      started_at: null,
      finished_at: null,
      created_at: "2026-11-09T19:50:42.969Z",
      wait_kind: null,
      waiting_request: null,
      inputs: null,
      attempt_no: null,
      previous_job_id: null,
      ...overrides,
    };
  }

  it.each(["running", "waiting", "completed"] as const)(
    "restores artifacts when reopening a %s turn with completed steps",
    async (status) => {
      const turn = makeTurn({ turn_id: "tn_1", status });
      const artifact = { name: "design.result", value: "saved result" };
      const transition = { id: 1, turn_id: "tn_1" };
      const jobs = [makeJob(), makeJob({ job_id: "jb_2", seq: 2, status: "running" })];
      const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
        const endpoint = String(input).split("/").pop();
        const items = endpoint === "jobs" ? jobs : endpoint === "artifacts" ? [artifact] : [transition];
        return { ok: true, status: 200, text: async () => JSON.stringify({ items }) } as Response;
      });
      vi.stubGlobal("fetch", fetchMock);

      // Reload and close/reopen both start with an empty session store.
      for (let open = 0; open < 2; open += 1) {
        useTimelineStore.getState().ingestFrames(SERVER, "cs_1", [
          { frame: "turn", turn_id: turn.turn_id, turn },
        ]);
        await vi.waitFor(() => {
          const entry = useTimelineStore.getState().sessions["srv_local/cs_1"].turns.tn_1;
          expect(entry.artifacts).toEqual([artifact]);
          expect(entry.transitions).toEqual([transition]);
        });
        useTimelineStore.getState().resetSession("srv_local", "cs_1");
      }
      expect(fetchMock.mock.calls.filter(([url]) => String(url).endsWith("/artifacts"))).toHaveLength(2);
    },
  );



  function stubFetchCounting(): { artifactCalls: () => number } {
    let artifactCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/artifacts")) {
          artifactCalls += 1;
        }
        const body = JSON.stringify({ items: [] });
        return { ok: true, status: 200, json: async () => ({ items: [] }), text: async () => body } as Response;
      }),
    );
    return { artifactCalls: () => artifactCalls };
  }

  function seedRunningTurn(turnId = "tn_1"): void {
    useTimelineStore.getState().seedSession(
      "srv_local",
      "cs_1",
      [makeEntry(makeTurn({ turn_id: turnId, status: "running" }))],
      [],
    );
  }

  it("does not restore a cleared session after a job list request returns", async () => {
    let releaseRequest = (): void => undefined;
    const requestMayReturn = new Promise<void>((resolve) => {
      releaseRequest = resolve;
    });
    const fetchMock = vi.fn(async () => {
      await requestMayReturn;
      return {
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ items: [makeJob()] }),
      } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    seedRunningTurn();

    useTimelineStore.getState().hydrateTurn(SERVER, "cs_1", "tn_1");
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    useTimelineStore.getState().resetSession("srv_local", "cs_1");
    releaseRequest();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(useTimelineStore.getState().sessions["srv_local/cs_1"]).toBeUndefined();
    expect(useTimelineStore.getState().hydrated["srv_local/cs_1/tn_1"]).toBeUndefined();
  });

  it("does not let an older job list replace a reopened session", async () => {
    const oldJob = makeJob({ status: "running" });
    const currentJob = makeJob({ status: "waiting_human", wait_kind: "declared" });
    let releaseOldRequest = (): void => undefined;
    const oldRequestMayReturn = new Promise<void>((resolve) => {
      releaseOldRequest = resolve;
    });
    let requestCount = 0;
    const fetchMock = vi.fn(async () => {
      requestCount += 1;
      const isOldRequest = requestCount === 1;
      if (isOldRequest) await oldRequestMayReturn;
      return {
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ items: [isOldRequest ? oldJob : currentJob] }),
      } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    seedRunningTurn();

    useTimelineStore.getState().hydrateTurn(SERVER, "cs_1", "tn_1");
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    useTimelineStore.getState().resetSession("srv_local", "cs_1");
    seedRunningTurn();
    useTimelineStore.getState().hydrateTurn(SERVER, "cs_1", "tn_1");
    await vi.waitFor(() => {
      const entry = useTimelineStore.getState().sessions["srv_local/cs_1"].turns.tn_1;
      expect(entry.jobs[0]?.status).toBe("waiting_human");
      expect(entry.jobSnapshotStartedOrder).toEqual(expect.any(Number));
      expect(useTimelineStore.getState().hydrated["srv_local/cs_1/tn_1"]).toBe(true);
    });

    releaseOldRequest();
    await new Promise((resolve) => setTimeout(resolve, 0));
    const entry = useTimelineStore.getState().sessions["srv_local/cs_1"].turns.tn_1;
    expect(entry.jobs[0]?.status).toBe("waiting_human");
    expect(useTimelineStore.getState().inflight["srv_local/cs_1/tn_1"]).toBe(false);
  });

  it("refreshes a hydrated job list when explicitly requested", async () => {
    const firstJob = makeJob({ status: "running" });
    const secondJob = makeJob({ status: "completed" });
    let jobRequestCount = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const isJobRequest = String(input).endsWith("/jobs");
      if (isJobRequest) jobRequestCount += 1;
      return {
        ok: true,
        status: 200,
        text: async () => JSON.stringify({
          items: isJobRequest
            ? [jobRequestCount === 1 ? firstJob : secondJob]
            : [],
        }),
      } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    seedRunningTurn();

    useTimelineStore.getState().hydrateTurn(SERVER, "cs_1", "tn_1");
    await vi.waitFor(() => {
      const entry = useTimelineStore.getState().sessions["srv_local/cs_1"].turns.tn_1;
      expect(entry.jobs[0]?.status).toBe("running");
      expect(useTimelineStore.getState().hydrated["srv_local/cs_1/tn_1"]).toBe(true);
    });

    useTimelineStore.getState().refreshTurnJobs(SERVER, "cs_1", "tn_1");
    await vi.waitFor(() => {
      const entry = useTimelineStore.getState().sessions["srv_local/cs_1"].turns.tn_1;
      expect(entry.jobs[0]?.status).toBe("completed");
    });
    expect(jobRequestCount).toBe(2);
  });

  it("does not cache the identity request before the internal job completes", async () => {
    const transition = {
      id: 1,
      turn_id: "tn_1",
      from_job_id: "jb_call",
      step_id: "call-template",
      matched: 0,
      detail: { sub_call: "call-template#1" },
      next_step_id: "call-template#1#analyze",
      created_at: "2026-11-18T10:00:00Z",
    };
    const artifact = { name: "call-template#1#analyze.step_response", value: "saved result" };
    let transitionCalls = 0;
    let artifactCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        const isTransitions = url.endsWith("/transitions");
        if (isTransitions) transitionCalls += 1;
        if (url.endsWith("/artifacts")) artifactCalls += 1;
        const items = isTransitions
          ? [transition]
          : artifactCalls > 1
            ? [artifact]
            : [];
        return {
          ok: true,
          status: 200,
          text: async () => JSON.stringify({ items }),
        } as Response;
      }),
    );
    seedRunningTurn();
    const store = useTimelineStore.getState();
    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({
        job_id: "jb_call",
        step_id: "call-template",
        provider: "sub_template",
        step_type: "sub_template",
        status: "running",
      }),
    } as Parameters<typeof store.ingestFrame>[2]);
    expect(transitionCalls).toBe(0);

    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({
        job_id: "jb_child",
        step_id: "call-template#1#analyze",
        seq: 2,
        status: "running",
      }),
    } as Parameters<typeof store.ingestFrame>[2]);

    await vi.waitFor(() => {
      expect(useTimelineStore.getState().sessions["srv_local/cs_1"].turns.tn_1.transitions)
        .toEqual([transition]);
    });
    expect(transitionCalls).toBe(1);
    expect(useTimelineStore.getState().enriched["srv_local/cs_1/tn_1"]).toBeUndefined();

    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({
        job_id: "jb_child",
        step_id: "call-template#1#analyze",
        seq: 2,
        status: "completed",
        execution_data_ready: true,
      }),
    } as Parameters<typeof store.ingestFrame>[2]);

    await vi.waitFor(() => {
      expect(useTimelineStore.getState().sessions["srv_local/cs_1"].turns.tn_1.artifacts)
        .toEqual([artifact]);
    });
    expect(artifactCalls).toBe(2);
    expect(transitionCalls).toBe(2);
    expect(useTimelineStore.getState().enriched["srv_local/cs_1/tn_1"]).toBe(true);
  });

  it("runs the newest request after an earlier request finishes", async () => {
    const transition = {
      id: 1,
      turn_id: "tn_1",
      from_job_id: "jb_call",
      step_id: "call-template",
      matched: 0,
      detail: { sub_call: "call-template#1" },
      next_step_id: "call-template#1#analyze",
      created_at: "2026-11-18T10:00:00Z",
    };
    const artifact = { name: "final", value: "latest result" };
    let releaseFirstRequest = (): void => undefined;
    const firstRequest = new Promise<void>((resolve) => {
      releaseFirstRequest = resolve;
    });
    let transitionCalls = 0;
    let artifactCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        const isTransitions = url.endsWith("/transitions");
        const isArtifacts = url.endsWith("/artifacts");
        const call = isTransitions
          ? ++transitionCalls
          : isArtifacts
            ? ++artifactCalls
            : 0;
        if (call === 1) await firstRequest;
        const items = call > 1
          ? isTransitions
            ? [transition]
            : [artifact]
          : [];
        return {
          ok: true,
          status: 200,
          text: async () => JSON.stringify({ items }),
        } as Response;
      }),
    );
    seedRunningTurn();
    const store = useTimelineStore.getState();
    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({ job_id: "jb_before" }),
    } as Parameters<typeof store.ingestFrame>[2]);
    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({
        job_id: "jb_call",
        step_id: "call-template",
        seq: 2,
        provider: "sub_template",
        step_type: "sub_template",
        status: "running",
      }),
    } as Parameters<typeof store.ingestFrame>[2]);
    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({
        job_id: "jb_child",
        step_id: "call-template#1#analyze",
        seq: 3,
        status: "running",
      }),
    } as Parameters<typeof store.ingestFrame>[2]);
    const turn = makeTurn({ turn_id: "tn_1", status: "completed" });
    store.ingestFrame(SERVER, "cs_1", { frame: "turn", turn_id: "tn_1", turn });

    expect(useTimelineStore.getState().enrichQueued["srv_local/cs_1/tn_1"])
      .toEqual({ force: true, live: true, markEnriched: true });
    releaseFirstRequest();

    await vi.waitFor(() => {
      const entry = useTimelineStore.getState().sessions["srv_local/cs_1"].turns.tn_1;
      expect(entry.transitions).toEqual([transition]);
      expect(entry.artifacts).toEqual([artifact]);
    });
    expect(transitionCalls).toBe(2);
    expect(artifactCalls).toBe(2);
    expect(useTimelineStore.getState().enrichQueued).toEqual({});
  });

  it("each data-ready frame refreshes results for parallel completed steps", async () => {
    const { artifactCalls } = stubFetchCounting();
    seedRunningTurn();
    const store = useTimelineStore.getState();
    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({ job_id: "jb_1", execution_data_ready: true }),
    } as Parameters<typeof store.ingestFrame>[2]);
    await vi.waitFor(() => {
      expect(useTimelineStore.getState().enriched["srv_local/cs_1/tn_1"]).toBe(true);
    });
    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({ job_id: "jb_2", seq: 2, execution_data_ready: true }),
    } as Parameters<typeof store.ingestFrame>[2]);
    await vi.waitFor(() => {
      expect(useTimelineStore.getState().enrichInflight["srv_local/cs_1/tn_1"]).toBeFalsy();
    });
    expect(artifactCalls()).toBe(2);
  });

  it("refreshes artifacts when a turn reaches a terminal state", async () => {
    const { artifactCalls } = stubFetchCounting();
    seedRunningTurn();
    const store = useTimelineStore.getState();

    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({ execution_data_ready: true }),
    } as Parameters<typeof store.ingestFrame>[2]);
    await vi.waitFor(() => {
      expect(useTimelineStore.getState().enriched["srv_local/cs_1/tn_1"]).toBe(true);
    });
    expect(artifactCalls()).toBe(1);

    const turn = makeTurn({ turn_id: "tn_1", status: "completed" });
    store.ingestFrame(SERVER, "cs_1", { frame: "turn", turn_id: "tn_1", turn });
    await vi.waitFor(() => {
      expect(artifactCalls()).toBe(2);
    });
  });

  it("refreshes a formatted result only after the parent data-ready frame", async () => {
    const artifact = { name: "call-template#1#format.step_response", value: "formatted result" };
    const identityTransition = {
      from_job_id: "jb_call",
      detail: { job_status: "running", sub_call: "call-template#1" },
    };
    const completedTransition = {
      from_job_id: "jb_agent",
      detail: { job_status: "completed", matched: 0 },
    };
    let artifactCalls = 0;
    let transitionCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/artifacts")) {
          artifactCalls += 1;
        }
        if (url.endsWith("/transitions")) {
          transitionCalls += 1;
        }
        const items = url.endsWith("/artifacts")
          ? [artifact]
          : url.endsWith("/transitions")
            ? [identityTransition, completedTransition]
            : [];
        return {
          ok: true,
          status: 200,
          text: async () => JSON.stringify({ items }),
        } as Response;
      }),
    );
    seedRunningTurn();
    const session = useTimelineStore.getState().sessions["srv_local/cs_1"];
    useTimelineStore.setState({
      enriched: { "srv_local/cs_1/tn_1": true },
      sessions: {
        "srv_local/cs_1": {
          ...session,
          turns: {
            ...session.turns,
            tn_1: {
              ...session.turns.tn_1,
              transitions: [identityTransition] as never,
              jobs: [
                makeJob({
                  job_id: "jb_call",
                  step_id: "call-template",
                  provider: "sub_template",
                  step_type: "sub_template",
                  status: "running",
                }),
                makeJob({
                  job_id: "jb_agent",
                  step_id: "call-template#1#format",
                  seq: 2,
                }),
              ],
            },
          },
        },
      },
    });
    const store = useTimelineStore.getState();
    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({
        job_id: "jb_agent",
        kind: "step",
        step_id: "call-template#1#format",
        seq: 2,
        execution_data_ready: true,
      }),
    } as Parameters<typeof store.ingestFrame>[2]);

    await vi.waitFor(() => {
      expect(artifactCalls).toBe(1);
      expect(useTimelineStore.getState().sessions["srv_local/cs_1"].turns.tn_1.artifacts)
        .toEqual([artifact]);
    });
    expect(transitionCalls).toBe(1);
  });

  it("reads a sub-template result from its data-ready frame", async () => {
    const artifact = { name: "call-template.step_response", value: "parent result" };
    let artifactCalls = 0;
    const identityTransition = {
      from_job_id: "jb_call",
      detail: { job_status: "running", sub_call: "call-template#1" },
    };
    const completedTransition = {
      from_job_id: "jb_call",
      detail: { job_status: "completed", matched: 0 },
    };
    let transitionCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/artifacts")) artifactCalls += 1;
        if (url.endsWith("/transitions")) transitionCalls += 1;
        const items = url.endsWith("/artifacts")
          ? [artifact]
          : url.endsWith("/transitions")
            ? [identityTransition, completedTransition]
            : [];
        return {
          ok: true,
          status: 200,
          text: async () => JSON.stringify({ items }),
        } as Response;
      }),
    );
    seedRunningTurn();
    useTimelineStore.setState({ enriched: { "srv_local/cs_1/tn_1": true } });
    const store = useTimelineStore.getState();
    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({
        job_id: "jb_call",
        step_id: "call-template",
        provider: "sub_template",
        step_type: "sub_template",
        status: "completed",
        execution_data_ready: true,
      }),
    } as Parameters<typeof store.ingestFrame>[2]);

    // An unrelated parallel update does not start another list request.
    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({
        job_id: "jb_parallel",
        step_id: "parallel",
        seq: 2,
        status: "running",
      }),
    } as Parameters<typeof store.ingestFrame>[2]);

    await vi.waitFor(() => {
      expect(useTimelineStore.getState().sessions["srv_local/cs_1"].turns.tn_1.artifacts)
        .toEqual([artifact]);
    });
    expect(artifactCalls).toBe(1);
    expect(transitionCalls).toBe(1);
  });

  it("loads every transition page before reading a completed sub-template result", async () => {
    const artifact = { name: "call-template.step_response", value: "parent result" };
    const firstPage = Array.from({ length: 50 }, (_, index) => ({
      from_job_id: `jb_old_${index}`,
      detail: { job_status: "completed" },
    }));
    const identityTransition = {
      from_job_id: "jb_call",
      detail: { job_status: "running", sub_call: "call-template#51" },
    };
    const completedTransition = {
      from_job_id: "jb_call",
      detail: { job_status: "completed", matched: 0 },
    };
    const transitionUrls: string[] = [];
    let artifactCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/transitions")) {
          transitionUrls.push(url);
          const items = url.includes("offset=50")
            ? [identityTransition, completedTransition]
            : firstPage;
          return {
            ok: true,
            status: 200,
            text: async () => JSON.stringify({ items, total: 52 }),
          } as Response;
        }
        if (url.endsWith("/artifacts")) artifactCalls += 1;
        return {
          ok: true,
          status: 200,
          text: async () => JSON.stringify({ items: [artifact] }),
        } as Response;
      }),
    );
    seedRunningTurn();
    useTimelineStore.setState({ enriched: { "srv_local/cs_1/tn_1": true } });
    const store = useTimelineStore.getState();

    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({
        job_id: "jb_call",
        step_id: "call-template",
        provider: "sub_template",
        step_type: "sub_template",
        status: "completed",
        execution_data_ready: true,
      }),
    } as Parameters<typeof store.ingestFrame>[2]);

    await vi.waitFor(() => {
      const entry = useTimelineStore.getState().sessions["srv_local/cs_1"].turns.tn_1;
      expect(entry.artifacts).toEqual([artifact]);
      expect(entry.transitions).toHaveLength(52);
    });
    expect(transitionUrls).toHaveLength(2);
    expect(transitionUrls[0]).toMatch(/\/transitions$/);
    expect(transitionUrls[1]).toContain("limit=1000&offset=50");
    expect(artifactCalls).toBe(1);
  });

  it("retries a data-ready refresh after a request failure", async () => {
    const artifact = { name: "design.step_response", value: "saved result" };
    let artifactCalls = 0;
    let transitionCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/artifacts")) {
          artifactCalls += 1;
          if (artifactCalls === 1) throw new Error("connection closed");
        }
        if (url.endsWith("/transitions")) transitionCalls += 1;
        const items = url.endsWith("/artifacts") ? [artifact] : [];
        return {
          ok: true,
          status: 200,
          text: async () => JSON.stringify({ items }),
        } as Response;
      }),
    );
    seedRunningTurn();
    const store = useTimelineStore.getState();
    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({ execution_data_ready: true }),
    } as Parameters<typeof store.ingestFrame>[2]);

    await vi.waitFor(() => {
      expect(useTimelineStore.getState().sessions["srv_local/cs_1"].turns.tn_1.artifacts)
        .toEqual([artifact]);
    });
    expect(artifactCalls).toBe(2);
    expect(transitionCalls).toBe(2);
  });

  it("does not restore a cleared session after a refresh returns", async () => {
    let releaseRequests = (): void => undefined;
    const requestsMayReturn = new Promise<void>((resolve) => {
      releaseRequests = resolve;
    });
    const fetchMock = vi.fn(async () => {
      await requestsMayReturn;
      return {
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ items: [] }),
      } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    seedRunningTurn();
    const store = useTimelineStore.getState();
    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({ execution_data_ready: true }),
    } as Parameters<typeof store.ingestFrame>[2]);
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));

    store.resetSession("srv_local", "cs_1");
    releaseRequests();
    await vi.waitFor(() => {
      expect(useTimelineStore.getState().enrichInflight).toEqual({});
    });
    expect(useTimelineStore.getState().sessions["srv_local/cs_1"]).toBeUndefined();
    expect(useTimelineStore.getState().enriched["srv_local/cs_1/tn_1"]).toBeUndefined();
    expect(useTimelineStore.getState().enrichQueued).toEqual({});
  });

  it("does not let an older refresh replace data after the same session reopens", async () => {
    const oldArtifact = { name: "design.step_response", value: "old result" };
    const newArtifact = { name: "design.step_response", value: "new result" };
    let releaseOldRequests = (): void => undefined;
    const oldRequestsMayReturn = new Promise<void>((resolve) => {
      releaseOldRequests = resolve;
    });
    let requestCount = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      requestCount += 1;
      const belongsToOldRequest = requestCount <= 2;
      if (belongsToOldRequest) await oldRequestsMayReturn;
      const items = String(input).endsWith("/artifacts")
        ? [belongsToOldRequest ? oldArtifact : newArtifact]
        : [];
      return {
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ items }),
      } as Response;
    });
    vi.stubGlobal("fetch", fetchMock);
    seedRunningTurn();
    const store = useTimelineStore.getState();
    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({ execution_data_ready: true }),
    } as Parameters<typeof store.ingestFrame>[2]);
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));

    useTimelineStore.getState().resetSession("srv_local", "cs_1");
    seedRunningTurn();
    store.ingestFrame(SERVER, "cs_1", {
      frame: "job",
      turn_id: "tn_1",
      job: makeJob({ execution_data_ready: true }),
    } as Parameters<typeof store.ingestFrame>[2]);
    await vi.waitFor(() => {
      expect(useTimelineStore.getState().sessions["srv_local/cs_1"].turns.tn_1.artifacts)
        .toEqual([newArtifact]);
    });

    releaseOldRequests();
    await vi.waitFor(() => {
      expect(useTimelineStore.getState().enrichInflight).toEqual({});
    });
    expect(useTimelineStore.getState().sessions["srv_local/cs_1"].turns.tn_1.artifacts)
      .toEqual([newArtifact]);
    expect(useTimelineStore.getState().enriched["srv_local/cs_1/tn_1"]).toBe(true);
  });

  it("does not refresh artifact lists for repeated running updates", async () => {
    const { artifactCalls } = stubFetchCounting();
    seedRunningTurn();
    useTimelineStore.setState({ enriched: { "srv_local/cs_1/tn_1": true } });
    const store = useTimelineStore.getState();
    for (let revision = 1; revision <= 3; revision += 1) {
      store.ingestFrame(SERVER, "cs_1", {
        frame: "job",
        turn_id: "tn_1",
        job: makeJob({
          job_id: "jb_running",
          status: "running",
          execution_revision: revision,
        }),
      } as Parameters<typeof store.ingestFrame>[2]);
    }
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(artifactCalls()).toBe(0);
  });

  it("terminal state turn ()", async () => {
    const { artifactCalls } = stubFetchCounting();
    seedRunningTurn();
    const store = useTimelineStore.getState();
    const turn = makeTurn({ turn_id: "tn_1", status: "completed" });
    store.ingestFrame(SERVER, "cs_1", { frame: "turn", turn_id: "tn_1", turn });
    await vi.waitFor(() => {
      expect(useTimelineStore.getState().enrichInflight["srv_local/cs_1/tn_1"]).toBeFalsy();
    });
    expect(artifactCalls()).toBe(1);

    store.ingestFrame(SERVER, "cs_1", { frame: "turn", turn_id: "tn_1", turn });
    expect(useTimelineStore.getState().enrichInflight["srv_local/cs_1/tn_1"]).toBeFalsy();
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(artifactCalls()).toBe(1);
  });
});
