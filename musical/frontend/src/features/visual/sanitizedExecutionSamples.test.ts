import { describe, expect, it } from "vitest";

import type { SessionTimeline, TurnTimeline } from "../console/timeline/model";
import samplesDocument from "./sanitizedExecutionSamples.json";
import {
  activeJobs,
  buildVisualScene,
  completedRecords,
  isExecutionListJob,
  isProviderJob,
  subTemplateCallJobs,
  visualChunks,
} from "./model";

type SampleName = keyof typeof samplesDocument.samples;

function sampleEntry(name: SampleName): TurnTimeline {
  const saved = samplesDocument.samples[name].entry;
  return {
    messages: [],
    toolCalls: [],
    live: {},
    visualChunks: [],
    visualChunkHistory: {},
    liveRecordIds: {},
    humanRequestId: null,
    humanRequests: [],
    usage: [],
    artifacts: [],
    transitions: [],
    collapsed: false,
    ...saved,
  } as unknown as TurnTimeline;
}

function sampleTimeline(entry: TurnTimeline): SessionTimeline {
  return {
    turns: { [entry.turn.turn_id]: entry },
    order: [entry.turn.turn_id],
    queue: [],
  };
}

describe("Visual execution data with sanitized samples", () => {
  it("records the source and sanitization applied to every saved sample", () => {
    expect(samplesDocument.capturedAt).toBe("2026-11-18");
    expect(samplesDocument.sanitization).toContain("Identifiers");
    const samples = Object.values(samplesDocument.samples);
    expect(samples).toHaveLength(7);
    expect(new Set(samples.map((sample) => sample.provenance.sourceDigest)).size).toBe(7);
    for (const sample of samples) {
      expect(sample.provenance.sourceKind).toMatch(/^Podium /);
      expect(sample.provenance.sourceDigest).toMatch(/^[0-9a-f]{64}$/);
    }
  });

  it("maps a single-step run to one provider and its completed message", () => {
    const entry = sampleEntry("singleStep");

    const scene = buildVisualScene(entry);
    expect(scene.regions.map((region) => region.job.job_id)).toEqual(["job-single"]);
    expect(scene.objects).toEqual(expect.arrayContaining([
      expect.objectContaining({ messageId: "message-single", jobId: "job-single", status: "completed" }),
    ]));
    expect(completedRecords(sampleTimeline(entry))).toEqual(expect.arrayContaining([
      expect.objectContaining({ kind: "final", objectId: "message:job-single:main:message-single:message" }),
    ]));
  });

  it("keeps overlapping parallel output assigned to its producing job", () => {
    const entry = sampleEntry("parallel");
    const [branchA, branchB] = entry.jobs;
    expect(branchA.started_at).not.toBeNull();
    expect(branchB.started_at).not.toBeNull();
    expect(branchA.started_at! < branchB.finished_at!).toBe(true);
    expect(branchB.started_at! < branchA.finished_at!).toBe(true);

    const scene = buildVisualScene(entry);
    expect(scene.objects).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: "message:job-parallel-a:main:message-parallel-a:message", jobId: "job-parallel-a" }),
      expect.objectContaining({ id: "message:job-parallel-b:main:message-parallel-b:message", jobId: "job-parallel-b" }),
    ]));
    expect(completedRecords(sampleTimeline(entry))).toEqual(expect.arrayContaining([
      expect.objectContaining({
        id: "message-2",
        kind: "message",
        objectId: "message:job-parallel-a:main:message-parallel-a:message",
      }),
      expect.objectContaining({
        id: "message-3",
        kind: "message",
        objectId: "message:job-parallel-b:main:message-parallel-b:message",
      }),
    ]));
  });

  it("maps a completed tool snapshot to its recorded job", () => {
    const entry = sampleEntry("tool");

    const scene = buildVisualScene(entry);
    expect(scene.objects).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: "tool:tool-inspect", jobId: "job-tool", status: "completed" }),
    ]));
    expect(visualChunks(entry)).toEqual([]);
    expect(completedRecords(sampleTimeline(entry))).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: "tool-tool-inspect", kind: "tool", summary: "completed · execute" }),
    ]));
  });

  it("shows loop control data as a marker and preserves its null attempt", () => {
    const entry = sampleEntry("loop");
    const control = entry.jobs.find((job) => job.step_type === "loop_count_detector");

    expect(control).toEqual(expect.objectContaining({
      provider: "loop_count_detector",
      attempt_no: null,
      started_at: null,
      finished_at: null,
      execution_summary: expect.objectContaining({ count: 1, limit: 3, reached: false }),
    }));
    expect(entry.artifacts).toEqual(expect.arrayContaining([
      expect.objectContaining({
        name: "count.loop",
        job_id: "job-loop-control",
        formatted: true,
        content: "false",
      }),
    ]));
    expect(buildVisualScene(entry).regions.map((region) => region.job.job_id)).toEqual([
      "job-loop-control",
      "job-loop-work",
    ]);
    expect(completedRecords(sampleTimeline(entry))).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: "artifact-turn-loop-count.loop", kind: "artifact", body: "false" }),
    ]));
  });

  it("keeps a sub-template call selectable without rendering it as a provider", () => {
    const entry = sampleEntry("subTemplate");
    const parent = entry.jobs.find((job) => job.step_type === "sub_template");
    expect(parent).toBeDefined();
    expect(parent).toEqual(expect.objectContaining({ attempt_no: null, started_at: null }));
    expect(isProviderJob(parent!)).toBe(false);
    expect(isExecutionListJob(parent!)).toBe(true);
    expect(subTemplateCallJobs(entry, parent!).map((job) => job.job_id)).toEqual([
      "job-sub-template-agent",
    ]);
    expect(entry.transitions).toEqual(expect.arrayContaining([
      expect.objectContaining({
        from_job_id: "job-sub-template-call",
        detail: expect.objectContaining({ sub_call: "call-template#1" }),
      }),
    ]));
    expect(entry.jobs).toEqual(expect.arrayContaining([
      expect.objectContaining({
        job_id: "job-sub-template-waiting",
        status: "waiting_human",
        step_type: "human",
        attempt_no: null,
      }),
    ]));
    expect(entry.artifacts).toEqual(expect.arrayContaining([
      expect.objectContaining({
        name: "call-template.step_response",
        job_id: "job-sub-template-call",
        content: "Sanitized nested result",
      }),
    ]));

    expect(buildVisualScene(entry).regions.map((region) => region.job.job_id)).toEqual([
      "job-sub-template-call",
      "job-sub-template-waiting",
    ]);
    const scene = buildVisualScene(
      entry,
      "job:job-sub-template-call",
      "job-sub-template-call",
    );
    expect(scene.regions.map((region) => region.job.job_id)).toEqual([
      "job-sub-template-call",
      "job-sub-template-agent",
      "job-sub-template-waiting",
    ]);
    expect(scene.objects).toEqual(expect.arrayContaining([
      expect.objectContaining({ messageId: "message-sub-template", jobId: "job-sub-template-agent" }),
    ]));
    expect(completedRecords(sampleTimeline(entry))).toEqual(expect.arrayContaining([
      expect.objectContaining({
        id: "message-2",
        kind: "message",
        objectId: "message:job-sub-template-agent:main:message-sub-template:message",
      }),
      expect.objectContaining({
        id: "artifact-turn-sub-template-call-template.step_response",
        kind: "artifact",
        body: "Sanitized nested result",
      }),
    ]));
    expect(completedRecords(sampleTimeline(entry)).some((record) => record.id === "human-turn-sub-template-request-sub-template")).toBe(false);
  });

  it("keeps the turn running while only the human job waits", () => {
    const entry = sampleEntry("waiting");
    expect(entry.turn.status).toBe("running");
    expect(entry.jobs).toEqual([
      expect.objectContaining({
        status: "waiting_human",
        step_type: "human",
        provider: "",
        attempt_no: null,
      }),
    ]);
    expect(activeJobs(entry)).toEqual([]);
    expect(buildVisualScene(entry).regions).toEqual([
      expect.objectContaining({
        active: false,
        job: expect.objectContaining({ job_id: "job-waiting", status: "waiting_human" }),
      }),
    ]);
    expect(completedRecords(sampleTimeline(entry)).some((record) => record.kind === "human")).toBe(false);
  });

  it("preserves the failed turn and error job facts", () => {
    const entry = sampleEntry("error");
    expect(entry.turn).toEqual(expect.objectContaining({
      status: "failed",
      error_code: "sample_error",
      duration_ms: null,
    }));
    expect(entry.jobs).toEqual([
      expect.objectContaining({ status: "error", iteration: 7, attempt_no: 1 }),
    ]);
    expect(buildVisualScene(entry).regions).toEqual([
      expect.objectContaining({ active: false, job: expect.objectContaining({ status: "error" }) }),
    ]);
  });
});
