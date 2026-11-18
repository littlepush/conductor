import { describe, expect, it } from "vitest";

import type { SessionTimeline, TurnTimeline } from "../console/timeline/model";
import {
  PROVIDER_RADIUS,
  activeJobs,
  ballisticMotion,
  buildVisualScene,
  chunkAppearance,
  chunkSurfacePoint,
  completedRecords,
  currentUserInput,
  fitCameraToPoints,
  hasNewCompletedRecord,
  latestWaitingRequestCount,
  messageObjectId,
  missingChunkHistoryCount,
  overflowObjectId,
  projectWorldPoint,
  subTemplateCallJobs,
  usageRows,
  visualInputState,
  visualChunks,
} from "./model";

function makeEntry(overrides: Partial<TurnTimeline> = {}): TurnTimeline {
  return {
    turn: {
      turn_id: "tn_1",
      session_id: "cs_1",
      status: "running",
      created_at: "2026-11-18T10:00:00Z",
      started_at: "2026-11-18T10:00:01Z",
      finished_at: null,
      duration_ms: null,
      usage: null,
      response: null,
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
    ...overrides,
  };
}

describe("Visual mode model", () => {
  it("uses the latest turn for the shared composer waiting state", () => {
    const olderWaiting = makeEntry({
      turn: { ...makeEntry().turn, turn_id: "tn_old" },
      jobs: [{ job_id: "jb_old", status: "waiting_human" } as never],
    });
    const latestRunning = makeEntry({
      turn: { ...makeEntry().turn, turn_id: "tn_latest" },
    });
    const timeline: SessionTimeline = {
      turns: { tn_old: olderWaiting, tn_latest: latestRunning },
      order: ["tn_old", "tn_latest"],
      queue: [],
    };

    expect(latestWaitingRequestCount(timeline)).toBe(0);
    timeline.turns.tn_latest.jobs = [
      { job_id: "jb_wait_1", status: "waiting_human" } as never,
      { job_id: "jb_wait_2", status: "waiting_human" } as never,
    ];
    expect(latestWaitingRequestCount(timeline)).toBe(2);
  });

  it("uses a turn request when no waiting job is present", () => {
    const latest = makeEntry({
      turn: {
        ...makeEntry().turn,
        wait_kind: "agent_question",
        waiting_request: { request_id: "rq_1" } as never,
      },
    });
    const timeline: SessionTimeline = {
      turns: { tn_1: latest },
      order: ["tn_1"],
      queue: [],
    };

    expect(latestWaitingRequestCount(timeline)).toBe(1);
    expect(latestWaitingRequestCount(undefined)).toBe(0);
  });

  it("does not show Open Message when wait metadata cannot render the Message request", () => {
    const timeline: SessionTimeline = {
      turns: {
        tn_1: makeEntry({
          turn: { ...makeEntry().turn, wait_kind: "declared" },
        }),
      },
      order: ["tn_1"],
      queue: [],
    };

    expect(latestWaitingRequestCount(timeline)).toBe(0);
  });

  it("keeps the Composer unavailable until the session and latest jobs are known", () => {
    const timeline: SessionTimeline = {
      turns: { tn_1: makeEntry() },
      order: ["tn_1"],
      queue: [],
    };

    expect(visualInputState(timeline, null, false)).toEqual({
      waitingRequestCount: 0,
      composerVisible: false,
    });
    expect(visualInputState(timeline, { waiting_human: true }, false)).toEqual({
      waitingRequestCount: 0,
      composerVisible: false,
    });
    expect(visualInputState(timeline, { waiting_human: false }, false)).toEqual({
      waitingRequestCount: 0,
      composerVisible: true,
    });
  });

  it("uses loaded or live jobs before a stale session wait flag", () => {
    const timeline: SessionTimeline = {
      turns: { tn_1: makeEntry() },
      order: ["tn_1"],
      queue: [],
    };

    expect(visualInputState(timeline, { waiting_human: true }, true)).toEqual({
      waitingRequestCount: 0,
      composerVisible: true,
    });

    timeline.turns.tn_1.jobs = [{ job_id: "jb_old", status: "completed" } as never];
    expect(visualInputState(timeline, { waiting_human: true }, false)).toEqual({
      waitingRequestCount: 0,
      composerVisible: false,
    });

    timeline.turns.tn_1.waitingJobObserved = true;
    timeline.turns.tn_1.jobs = [{ job_id: "jb_wait", status: "completed" } as never];
    expect(visualInputState(timeline, { waiting_human: true }, false)).toEqual({
      waitingRequestCount: 0,
      composerVisible: true,
    });

    timeline.turns.tn_1.jobs = [{ job_id: "jb_wait", status: "waiting_human" } as never];
    expect(visualInputState(timeline, { waiting_human: true }, false)).toEqual({
      waitingRequestCount: 1,
      composerVisible: false,
    });
  });

  it("uses the approved ballistic path and duration", () => {
    const source = { x: 0, y: 100, z: 0 };
    const destination = { x: 600, y: 100, z: 0 };
    const motion = ballisticMotion(100, source, destination);
    expect(motion.durationMs).toBeCloseTo(400, 8);
    expect(motion.samples[0]).toMatchObject(source);
    expect(motion.samples[2].y).toBeCloseTo(160, 8);
    expect(motion.samples[4]).toMatchObject(destination);
  });

  it("lands on a lower target after passing the approved apex", () => {
    const source = { x: 120, y: 80, z: 40 };
    const destination = { x: 720, y: 20, z: 260 };
    const motion = ballisticMotion(100, source, destination);
    const peak = Math.max(...motion.samples.map((sample) => sample.y));

    expect(peak).toBeGreaterThan(source.y);
    expect(peak).toBeGreaterThan(destination.y);
    expect(motion.samples[3].y).toBeGreaterThan(motion.samples[4].y);
    expect(motion.samples[4]).toMatchObject(destination);
  });

  it("projects the ground and objects through one perspective camera", () => {
    const camera = { zoom: 1, yaw: 0, pitch: 54, panX: 0, panY: 0 };
    const ground = projectWorldPoint({ x: 500, y: 0, z: 315 }, camera);
    const raised = projectWorldPoint({ x: 500, y: 76, z: 315 }, camera);
    const unrotated = projectWorldPoint({ x: 650, y: 0, z: 315 }, camera);
    const rotated = projectWorldPoint({ x: 650, y: 0, z: 315 }, { ...camera, yaw: 90 });
    expect(raised.y).toBeLessThan(ground.y);
    expect(raised.scale).toBeLessThan(ground.scale);
    expect(Math.abs(rotated.x - 500)).toBeLessThan(Math.abs(unrotated.x - 500));
  });

  it("fits the camera to the current visible point distribution", () => {
    const compact = fitCameraToPoints([{ x: 500, y: 20, z: 310 }]);
    const spread = fitCameraToPoints([
      { x: 80, y: 20, z: 60 },
      { x: 920, y: 20, z: 570 },
    ]);

    expect(compact.zoom).toBeGreaterThan(spread.zoom);
    expect(spread.zoom).toBeGreaterThanOrEqual(0.58);
  });

  it("fits points inside the measured unobstructed viewport", () => {
    const points = [
      { x: 120, y: 20, z: 80 },
      { x: 880, y: 20, z: 540 },
    ];
    const wide = fitCameraToPoints(points, { left: 120, top: 60, right: 880, bottom: 560 });
    const narrowViewport = { left: 550, top: 300, right: 670, bottom: 540 };
    const narrow = fitCameraToPoints(points, narrowViewport);

    expect(narrow.zoom).toBeLessThan(wide.zoom);
    const projected = points.map((point) => projectWorldPoint(point, narrow));
    expect(projected.every((point) =>
      point.x >= narrowViewport.left && point.x <= narrowViewport.right)).toBe(true);
    expect(projected.every((point) =>
      point.y >= narrowViewport.top && point.y <= narrowViewport.bottom)).toBe(true);
  });

  it("uses one stable chunk landing point before and after arrival", () => {
    const target = { x: 680, y: 19, z: 300 };
    expect(chunkSurfacePoint("ev_1", target)).toEqual(chunkSurfacePoint("ev_1", target));
    expect(chunkSurfacePoint("ev_1", target)).not.toEqual(chunkSurfacePoint("ev_2", target));
  });

  it("keeps missing token categories explicit", () => {
    expect(usageRows({ input_tokens: 120, output_tokens: 40 })).toEqual([
      { label: "INPUT", value: 120 },
      { label: "OUTPUT", value: 40 },
      { label: "CACHE READ", value: null },
      { label: "CACHE WRITE", value: null },
      { label: "REASONING", value: null },
    ]);
  });

  it("never creates blocks from aggregate message text", () => {
    const entry = makeEntry({
      messages: [
        {
          id: 1,
          message_id: "m_1",
          role: "assistant",
          text: "This is a long aggregate response without retained chunk events.".repeat(20),
          ended_at: "2026-11-18T10:00:05Z",
        } as never,
      ],
    });
    expect(visualChunks(entry)).toEqual([]);
  });

  it("keeps the submitted user input available before the turn ends", () => {
    const entry = makeEntry({
      messages: [
        { id: 1, message_id: "m_user", role: "user", origin: "user", text: "Review this", content: [], started_at: "2026-11-18T10:00:01Z", ended_at: null } as never,
      ],
    });
    expect(currentUserInput(entry)).toEqual(expect.objectContaining({ title: "User input", body: "Review this" }));
  });

  it("uses only running jobs as active providers and maps chunks to message objects", () => {
    const entry = makeEntry({
      jobs: [
        { job_id: "jb_run", status: "running", seq: 1, provider: "kimi" } as never,
        { job_id: "jb_wait", status: "waiting_human", seq: 2, provider: "zcode" } as never,
        { job_id: "jb_done", status: "completed", seq: 3, provider: "opencode" } as never,
      ],
      visualChunks: [
        {
          eventId: "ev_1",
          messageId: "m_1",
          jobId: "jb_run",
          role: "assistant",
          subagent: null,
          blockIndex: 0,
          text: "hello",
          ts: "2026-11-18T10:00:02Z",
        },
      ],
    });
    expect(activeJobs(entry).map((job) => job.job_id)).toEqual(["jb_run"]);
    const scene = buildVisualScene(entry);
    expect(scene.regions.find((region) => region.job.job_id === "jb_run")?.active).toBe(true);
    expect(scene.regions.find((region) => region.job.job_id === "jb_run")?.center).toMatchObject({ x: 500, z: 315 });
    expect(scene.regions.find((region) => region.job.job_id === "jb_wait")?.active).toBe(false);
    expect(scene.objects).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: "message:jb_run:main:m_1:message", jobId: "jb_run", kind: "message" }),
    ]));
  });

  it("keeps repeated sub-template calls separated by their recorded namespace", () => {
    const entry = makeEntry({
      jobs: [
        { job_id: "jb_call_1", step_id: "call", iteration: 1, seq: 1, provider: "sub_template", step_type: "sub_template", status: "completed" } as never,
        { job_id: "jb_child_1", step_id: "call#1#run", iteration: 1, seq: 2, provider: "provider-alpha", step_type: "agent", status: "completed" } as never,
        { job_id: "jb_call_2", step_id: "call", iteration: 2, seq: 3, provider: "sub_template", step_type: "sub_template", status: "completed" } as never,
        { job_id: "jb_child_2", step_id: "call#3#run", iteration: 1, seq: 4, provider: "provider-beta", step_type: "agent", status: "completed" } as never,
      ],
      transitions: [
        { from_job_id: "jb_call_1", detail: { sub_call: "call#1" } } as never,
        { from_job_id: "jb_call_2", detail: { sub_call: "call#3" } } as never,
      ],
    });

    expect(subTemplateCallJobs(entry, entry.jobs[0]).map((job) => job.job_id)).toEqual(["jb_child_1"]);
    expect(subTemplateCallJobs(entry, entry.jobs[2]).map((job) => job.job_id)).toEqual(["jb_child_2"]);
    expect(buildVisualScene(entry).regions.map((region) => region.job.job_id)).toEqual([
      "jb_call_1",
      "jb_call_2",
    ]);
    expect(buildVisualScene(entry, "job:jb_call_1", "jb_call_1").regions).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ job: expect.objectContaining({ job_id: "jb_child_1" }), callJobId: "jb_call_1" }),
      ]),
    );
    expect(buildVisualScene(entry, "job:jb_call_2", "jb_call_2").regions).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ job: expect.objectContaining({ job_id: "jb_child_2" }), callJobId: "jb_call_2" }),
      ]),
    );
  });

  it("shows a running provider inside a collapsed sub-template call", () => {
    const entry = makeEntry({
      jobs: [
        { job_id: "jb_call", step_id: "call", iteration: 1, seq: 1, provider: "sub_template", step_type: "sub_template", status: "running" } as never,
        { job_id: "jb_child", step_id: "call#1#run", iteration: 1, seq: 2, provider: "provider-alpha", step_type: "agent", status: "running" } as never,
      ],
      visualChunks: [{
        eventId: "ev_child",
        messageId: "m_child",
        jobId: "jb_child",
        role: "assistant",
        subagent: null,
        blockIndex: 0,
        text: "working",
        ts: "2026-11-18T10:00:02Z",
      }],
      transitions: [
        { from_job_id: "jb_call", detail: { sub_call: "call#1" } } as never,
      ],
    });

    const scene = buildVisualScene(entry);
    expect(scene.regions).toEqual(expect.arrayContaining([
      expect.objectContaining({ job: expect.objectContaining({ job_id: "jb_call" }), callJobId: null }),
      expect.objectContaining({ job: expect.objectContaining({ job_id: "jb_child" }), callJobId: "jb_call" }),
    ]));
    expect(scene.regions.find((region) => region.job.job_id === "jb_child")?.center)
      .toMatchObject({ x: 500, z: 315 });
    expect(scene.regions.find((region) => region.job.job_id === "jb_call")?.center)
      .not.toMatchObject({ x: 500, z: 315 });
    expect(scene.objects).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: "message:jb_child:main:m_child:message", jobId: "jb_child" }),
    ]));
  });

  it("uses the recorded transition identity when sub-template calls overlap", () => {
    const entry = makeEntry({
      jobs: [
        { job_id: "jb_call_a", step_id: "call", iteration: 1, seq: 1, provider: "sub_template", step_type: "sub_template", status: "completed" } as never,
        { job_id: "jb_call_b", step_id: "call", iteration: 2, seq: 2, provider: "sub_template", step_type: "sub_template", status: "completed" } as never,
        { job_id: "jb_child_4", step_id: "call#4#run", iteration: 1, seq: 3, provider: "provider-alpha", step_type: "agent", status: "completed" } as never,
        { job_id: "jb_child_7", step_id: "call#7#run", iteration: 1, seq: 4, provider: "provider-beta", step_type: "agent", status: "completed" } as never,
      ],
      transitions: [
        { from_job_id: "jb_call_a", detail: { sub_call: "call#7" } } as never,
        { from_job_id: "jb_call_b", detail: { sub_call: "call#4" } } as never,
      ],
    });

    expect(subTemplateCallJobs(entry, entry.jobs[0]).map((job) => job.job_id)).toEqual(["jb_child_7"]);
    expect(subTemplateCallJobs(entry, entry.jobs[1]).map((job) => job.job_id)).toEqual(["jb_child_4"]);
  });

  it("does not infer a sub-template call identity from job order", () => {
    const entry = makeEntry({
      jobs: [
        { job_id: "jb_call_a", step_id: "call", seq: 1, provider: "sub_template", step_type: "sub_template", status: "running" } as never,
        { job_id: "jb_call_b", step_id: "call", seq: 2, provider: "sub_template", step_type: "sub_template", status: "running" } as never,
        { job_id: "jb_child", step_id: "call#8#run", seq: 3, provider: "provider-alpha", step_type: "agent", status: "running" } as never,
      ],
    });

    expect(subTemplateCallJobs(entry, entry.jobs[0])).toEqual([]);
    expect(subTemplateCallJobs(entry, entry.jobs[1])).toEqual([]);
    expect(buildVisualScene(entry).regions.map((region) => region.callJobId)).toEqual([
      null,
      null,
      null,
    ]);
  });

  it("shows human and built-in jobs when a sub-template call is expanded", () => {
    const entry = makeEntry({
      jobs: [
        { job_id: "jb_call", step_id: "call", iteration: 1, seq: 1, provider: "sub_template", step_type: "sub_template", status: "running" } as never,
        { job_id: "jb_human", step_id: "call#1#approve", iteration: 1, seq: 2, provider: "", step_type: "human", status: "waiting_human" } as never,
        { job_id: "jb_loop", step_id: "call#1#count", iteration: 1, seq: 3, provider: "loop_count_detector", step_type: "loop_count_detector", status: "completed" } as never,
      ],
      transitions: [
        { from_job_id: "jb_call", detail: { sub_call: "call#1" } } as never,
      ],
    });

    expect(subTemplateCallJobs(entry, entry.jobs[0]).map((job) => job.job_id)).toEqual([
      "jb_human",
      "jb_loop",
    ]);
    expect(buildVisualScene(entry).regions.map((region) => region.job.job_id)).toEqual([
      "jb_call",
    ]);
    expect(buildVisualScene(entry, "job:jb_call", "jb_call").regions.map((region) => region.job.job_id)).toEqual([
      "jb_call",
      "jb_human",
      "jb_loop",
    ]);
  });

  it("shows top-level built-in and waiting jobs as markers", () => {
    const entry = makeEntry({
      jobs: [
        { job_id: "jb_each", step_id: "each", seq: 1, provider: "for_each", step_type: "for_each", status: "completed" } as never,
        { job_id: "jb_count", step_id: "count", seq: 2, provider: "loop_count_detector", step_type: "loop_count_detector", status: "completed" } as never,
        { job_id: "jb_human", step_id: "confirm", seq: 3, provider: "", step_type: "human", status: "waiting_human" } as never,
      ],
    });

    expect(buildVisualScene(entry).regions.map((region) => region.job.job_id)).toEqual([
      "jb_each",
      "jb_count",
      "jb_human",
    ]);
  });

  it("uses job and producer identity when message ids overlap", () => {
    const entry = makeEntry({
      jobs: [
        { job_id: "jb_a", status: "running", seq: 1, provider: "kimi" } as never,
        { job_id: "jb_b", status: "running", seq: 2, provider: "opencode" } as never,
      ],
      visualChunks: [
        { eventId: "ev_a", messageId: "m_same", jobId: "jb_a", role: "assistant", subagent: null, blockIndex: 0, text: "a", ts: "2026-11-18T10:00:02Z" },
        { eventId: "ev_b", messageId: "m_same", jobId: "jb_b", role: "assistant", subagent: "reviewer", blockIndex: 0, text: "b", ts: "2026-11-18T10:00:03Z" },
      ],
    });
    expect(buildVisualScene(entry).objects.map((object) => object.id)).toEqual(expect.arrayContaining([
      "message:jb_a:main:m_same:message",
      "message:jb_b:reviewer:m_same:message",
    ]));
  });

  it("keeps control markers while omitting old provider attempts and excess outer objects", () => {
    const jobs = [
      { job_id: "jb_old", step_id: "run", status: "completed", seq: 1, provider: "kimi", step_type: "agent" },
      { job_id: "jb_new", step_id: "run", status: "running", seq: 2, provider: "kimi", step_type: "agent" },
      { job_id: "jb_human", step_id: "ask", status: "running", seq: 3, provider: "kimi", step_type: "human" },
    ] as never;
    const visual = Array.from({ length: 12 }, (_, index) => ({
      eventId: `ev_${index}`,
      messageId: `m_${index}`,
      jobId: "jb_new",
      role: "assistant" as const,
      subagent: null,
      blockIndex: index,
      text: String(index),
      ts: `2026-11-18T10:00:${String(index).padStart(2, "0")}Z`,
    }));
    const scene = buildVisualScene(makeEntry({ jobs, visualChunks: visual }));
    expect(scene.regions.map((region) => region.job.job_id)).toEqual(["jb_new", "jb_human"]);
    expect(scene.objects).toHaveLength(8);
    expect(scene.objects.some((object) => object.id === overflowObjectId("jb_new"))).toBe(true);
  });

  it("temporarily includes an old job and hidden object when that object is selected", () => {
    const jobs = [
      { job_id: "jb_old", step_id: "run", status: "completed", seq: 1, provider: "kimi", step_type: "agent" },
      { job_id: "jb_new", step_id: "run", status: "running", seq: 2, provider: "kimi", step_type: "agent" },
    ] as never;
    const visual = Array.from({ length: 12 }, (_, index) => ({
      eventId: `ev_${index}`,
      messageId: `m_${index}`,
      jobId: index === 0 ? "jb_old" : "jb_new",
      role: "assistant" as const,
      subagent: null,
      blockIndex: index,
      text: String(index),
      ts: `2026-11-18T10:00:${String(index).padStart(2, "0")}Z`,
    }));
    const objectId = messageObjectId("m_0", "assistant", "jb_old", null);
    const scene = buildVisualScene(makeEntry({ jobs, visualChunks: visual }), objectId);
    expect(scene.regions.map((region) => region.job.job_id)).toContain("jb_old");
    expect(scene.objects.some((object) => object.id === objectId)).toBe(true);
  });

  it("does not infer a tool job from the number of provider jobs", () => {
    const scene = buildVisualScene(makeEntry({
      jobs: [{ job_id: "jb_1", status: "running", seq: 1, provider: "kimi" } as never],
      toolCalls: [{ tool_call_id: "tc_1", name: "read_file", title: "Read", status: "completed", job_id: null } as never],
    }));
    expect(scene.objects.find((object) => object.id === "tool:tc_1")?.jobId).toBeNull();
  });

  it("reports missing history per completed message but ignores open messages", () => {
    const entry = makeEntry({
      messages: [
        { id: 1, message_id: "m_with", role: "assistant", subagent: null, text: "A", ended_at: "2026-11-18T10:00:02Z" } as never,
        { id: 2, message_id: "m_missing", role: "reasoning", subagent: null, text: "B", ended_at: "2026-11-18T10:00:03Z" } as never,
        { id: 3, message_id: "m_open", role: "assistant", subagent: null, text: "C", ended_at: null } as never,
      ],
      visualChunks: [{ eventId: "ev_1", messageId: "m_with", jobId: null, role: "assistant", subagent: null, blockIndex: 0, text: "A", ts: "2026-11-18T10:00:02Z" }],
      visualChunkHistory: {
        [JSON.stringify(["m_with", "assistant", null, null])]: true,
      },
    });
    expect(missingChunkHistoryCount(entry)).toBe(1);
  });

  it("does not report messages whose blocks left the normal render limit", () => {
    const visualChunks = Array.from({ length: 512 }, (_, index) => ({
      eventId: `ev_${index}`,
      messageId: "m_recent",
      jobId: "jb_1",
      role: "assistant" as const,
      subagent: null,
      blockIndex: index,
      text: String(index),
      ts: `2026-11-18T10:${String(Math.floor(index / 60)).padStart(2, "0")}:${String(index % 60).padStart(2, "0")}Z`,
    }));
    const entry = makeEntry({
      messages: [
        { id: 1, message_id: "m_old", job_id: "jb_1", role: "assistant", subagent: null, text: "Old", ended_at: "2026-11-18T09:59:00Z" } as never,
        { id: 2, message_id: "m_recent", job_id: "jb_1", role: "assistant", subagent: null, text: "Recent", ended_at: "2026-11-18T10:09:00Z" } as never,
      ],
      visualChunks,
      visualChunkHistory: {
        [JSON.stringify(["m_old", "assistant", null, "jb_1"])]: true,
        [JSON.stringify(["m_recent", "assistant", null, "jb_1"])]: true,
      },
    });
    expect(missingChunkHistoryCount(entry)).toBe(0);
  });

  it("reports an older aggregate message when no stored chunk identity exists", () => {
    const entry = makeEntry({
      messages: [{
        id: 1,
        message_id: "m_missing",
        job_id: "jb_1",
        role: "assistant",
        subagent: null,
        text: "Aggregate only",
        ended_at: "2026-11-18T09:59:00Z",
      } as never],
      visualChunks: Array.from({ length: 512 }, (_, index) => ({
        eventId: `ev_${index}`,
        messageId: "m_recent",
        jobId: "jb_1",
        role: "assistant" as const,
        subagent: null,
        blockIndex: index,
        text: String(index),
        ts: "2026-11-18T10:00:00Z",
      })),
      visualChunkHistory: {
        [JSON.stringify(["m_recent", "assistant", null, "jb_1"])]: true,
      },
    });
    expect(missingChunkHistoryCount(entry)).toBe(1);
  });

  it("keeps output block size and surface placement stable", () => {
    expect(chunkAppearance("ev_stable")).toEqual(chunkAppearance("ev_stable"));
    expect(chunkAppearance("ev_stable").size).toBeGreaterThanOrEqual(PROVIDER_RADIUS * 0.06);
    expect(chunkAppearance("ev_stable").size).toBeLessThanOrEqual(PROVIDER_RADIUS * 0.12 + 1);
  });

  it("animates card movement only for a newly completed record", () => {
    const known = new Set(["record-current"]);
    const historical = [{ id: "record-history", endedAt: "2026-11-18T09:59:00Z", live: false }] as never;
    const newlyCompleted = [{ id: "record-new", endedAt: "2026-11-18T10:01:00Z", live: true }] as never;
    const sameMillisecond = [{ id: "record-parallel", endedAt: "2026-11-18T10:00:00Z", live: true }] as never;
    const sameMillisecondHistory = [{
      id: "record-page",
      endedAt: "2026-11-18T10:00:00Z",
      live: false,
    }] as never;
    expect(hasNewCompletedRecord(historical, known, "2026-11-18T10:00:00Z")).toBe(false);
    expect(hasNewCompletedRecord(newlyCompleted, known, "2026-11-18T10:00:00Z")).toBe(true);
    expect(hasNewCompletedRecord(sameMillisecond, known, "2026-11-18T10:00:00Z")).toBe(true);
    expect(hasNewCompletedRecord(sameMillisecondHistory, known, "2026-11-18T10:00:00Z")).toBe(false);
    expect(hasNewCompletedRecord(sameMillisecond, new Set(), null)).toBe(true);
  });

  it("collects readable records across every turn", () => {
    const first = makeEntry({
      turn: { ...makeEntry().turn, turn_id: "tn_1", status: "completed", response: "First answer" },
      messages: [
        { id: 1, message_id: "m_u1", role: "user", origin: "user", text: "First input", content: [], ended_at: "2026-11-18T10:00:01Z" } as never,
        { id: 2, message_id: "m_a1", role: "assistant", origin: "agent", text: "First answer", content: [], ended_at: "2026-11-18T10:00:02Z" } as never,
      ],
    });
    const second = makeEntry({
      turn: { ...makeEntry().turn, turn_id: "tn_2", status: "completed", response: null },
      artifacts: [{ turn_id: "tn_2", name: "report.md", update_mode: "replace", formatted: false, content: "Report body", created_at: "2026-11-18T10:01:00Z" } as never],
    });
    const timeline: SessionTimeline = { turns: { tn_1: first, tn_2: second }, order: ["tn_1", "tn_2"], queue: [] };
    expect(completedRecords(timeline)).toEqual(expect.arrayContaining([
      expect.objectContaining({ turnId: "tn_1", kind: "input", body: "First input" }),
      expect.objectContaining({ turnId: "tn_1", kind: "final", body: "First answer" }),
      expect.objectContaining({ turnId: "tn_2", kind: "artifact", body: "Report body" }),
    ]));
  });

  it("keeps attachments and non-text input blocks without substituting prompt summaries", () => {
    const entry = makeEntry({
      turn: { ...makeEntry().turn, prompt_summary: "short summary" },
      messages: [{
        id: 1,
        message_id: "m_user",
        role: "user",
        origin: "user",
        text: "Review this",
        content: [
          { type: "resource_link", uri: "file:///uploads/plan.pdf", name: "plan.pdf" },
          { type: "image", source: "inline" },
        ],
        started_at: "2026-11-18T10:00:01Z",
        ended_at: null,
      } as never],
    });
    expect(currentUserInput(entry)).toEqual(expect.objectContaining({
      body: expect.stringContaining("image: type: image"),
      attachments: [{ name: "plan.pdf", uri: "file:///uploads/plan.pdf" }],
    }));
    expect(currentUserInput(makeEntry({ turn: { ...makeEntry().turn, prompt_summary: "summary only" } }))).toBeNull();
  });

  it("keeps waiting requests out of completed records and emits one final response", () => {
    const entry = makeEntry({
      turn: {
        ...makeEntry().turn,
        status: "waiting_human",
        response: "Same answer",
        waiting_request: { request_id: "rq_wait" },
      } as never,
      humanRequestId: "rq_wait",
      humanRequests: [
        { requestId: "rq_wait", kind: "question", title: "Waiting", description: "Choose", options: [], ts: "2026-11-18T10:00:04Z", subagent: null, jobId: "jb_1", closedAt: null },
        { requestId: "rq_closed", kind: "question", title: "Closed", description: "Done", options: [], ts: "2026-11-18T10:00:01Z", subagent: null, jobId: "jb_1", closedAt: "2026-11-18T10:00:02Z" },
      ],
      messages: [
        { id: 1, message_id: "m_a", role: "assistant", text: "Same answer", ended_at: "2026-11-18T10:00:02Z" } as never,
        { id: 2, message_id: "m_b", role: "assistant", text: "Same answer", ended_at: "2026-11-18T10:00:03Z" } as never,
      ],
    });
    const timeline: SessionTimeline = { turns: { tn_1: entry }, order: ["tn_1"], queue: [] };
    const records = completedRecords(timeline);
    expect(records.filter((record) => record.kind === "final")).toHaveLength(1);
    expect(records.find((record) => record.kind === "final")?.id).toBe("message-2");
    expect(records.some((record) => record.id === "human-tn_1-rq_wait")).toBe(false);
    expect(records.find((record) => record.id === "human-tn_1-rq_closed")).toEqual(expect.objectContaining({
      summary: "Request closed",
      endedAt: "2026-11-18T10:00:02Z",
    }));
  });

  it("uses the resolved result and time for an answered request", () => {
    const entry = makeEntry({
      humanRequestId: "rq_answered",
      humanRequests: [{
        requestId: "rq_answered",
        kind: "question",
        title: "Answered",
        description: "Choose",
        options: [],
        ts: "2026-11-18T10:00:01Z",
        subagent: null,
        jobId: "jb_1",
        closedAt: null,
      }],
      messages: [{
        id: 1,
        message_id: "m_after",
        role: "user",
        origin: "human",
        job_id: "jb_1",
        text: "Continued",
        content: [],
        started_at: "2026-11-18T10:00:05Z",
        ended_at: "2026-11-18T10:00:06Z",
      } as never],
    });
    const timeline: SessionTimeline = { turns: { tn_1: entry }, order: ["tn_1"], queue: [] };
    expect(completedRecords(timeline).find((record) => record.id === "human-tn_1-rq_answered")).toEqual(
      expect.objectContaining({ summary: "Response submitted", endedAt: "2026-11-18T10:00:05Z" }),
    );
  });
});
