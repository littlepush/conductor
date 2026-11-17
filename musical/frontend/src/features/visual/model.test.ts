import { describe, expect, it } from "vitest";

import type { SessionTimeline, TurnTimeline } from "../console/timeline/model";
import {
  PROVIDER_RADIUS,
  activeJobs,
  ballisticMotion,
  buildVisualScene,
  chunkAppearance,
  completedRecords,
  currentUserInput,
  usageRows,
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
  it("uses the approved ballistic path and duration", () => {
    const source = { x: 0, y: 100, z: 0 };
    const destination = { x: 600, y: 100, z: 0 };
    const motion = ballisticMotion(100, source, destination);
    expect(motion.durationMs).toBeCloseTo(400, 8);
    expect(motion.samples[0]).toMatchObject(source);
    expect(motion.samples[2].y).toBeCloseTo(160, 8);
    expect(motion.samples[4]).toMatchObject(destination);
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
      expect.objectContaining({ id: "message:m_1:assistant", jobId: "jb_run", kind: "message" }),
    ]));
  });

  it("keeps output block size and surface placement stable", () => {
    expect(chunkAppearance("ev_stable")).toEqual(chunkAppearance("ev_stable"));
    expect(chunkAppearance("ev_stable").size).toBeGreaterThanOrEqual(PROVIDER_RADIUS * 0.06);
    expect(chunkAppearance("ev_stable").size).toBeLessThanOrEqual(PROVIDER_RADIUS * 0.12 + 1);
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
});
