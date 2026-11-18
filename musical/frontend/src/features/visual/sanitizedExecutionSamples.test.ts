import { describe, expect, it } from "vitest";

import type { Job, MessageItem, ToolCall, Turn } from "../../lib/api/types";
import type { SessionTimeline, TurnTimeline, VisualChunk } from "../console/timeline/model";
import {
  activeJobs,
  buildVisualScene,
  completedRecords,
  visualChunks,
} from "./model";

const CREATED_AT = "2026-11-18T10:00:00Z";
const STARTED_AT = "2026-11-18T10:00:01Z";
const ENDED_AT = "2026-11-18T10:00:05Z";

function sampleTurn(overrides: Partial<Turn> = {}): Turn {
  return {
    turn_id: "turn-sample",
    session_id: "session-sample",
    provider: null,
    agent: null,
    thought_level: null,
    model: null,
    workdir: "/workspace/sample",
    status: "running",
    stop_reason: null,
    exit_code: null,
    baton_instance: null,
    baton_version: null,
    agent_session_id: null,
    error_code: null,
    error_message: null,
    created_at: CREATED_AT,
    started_at: STARTED_AT,
    finished_at: null,
    duration_ms: null,
    usage: null,
    prompt_summary: "Sample request",
    open_tool_calls: null,
    mode: "template",
    template_name: "sample-template",
    template_version: null,
    response: null,
    resumed_from: null,
    wait_kind: null,
    waiting_request: null,
    steps_total: 1,
    ...overrides,
  };
}

function sampleJob(
  jobId: string,
  overrides: Partial<Job> = {},
): Job {
  return {
    job_id: jobId,
    turn_id: "turn-sample",
    session_id: "session-sample",
    kind: "step",
    step_id: "run",
    iteration: 1,
    seq: 1,
    provider: "sample-provider",
    agent: null,
    conversation: null,
    status: "running",
    exit_code: null,
    error_code: null,
    error_message: null,
    output: null,
    usage: null,
    format_retry_count: 0,
    duration_ms: null,
    started_at: STARTED_AT,
    finished_at: null,
    created_at: CREATED_AT,
    wait_kind: null,
    waiting_request: null,
    inputs: null,
    attempt_no: 1,
    previous_job_id: null,
    step_type: "agent",
    execution_revision: 1,
    input_availability: "recorded",
    execution_summary: {
      type: "agent",
      availability: "recorded",
      latest_prompt_record_index: 1,
      prompt_state: "dispatch_attempted",
      repair_count: 0,
      input_count: 1,
    },
    ...overrides,
  };
}

function sampleMessage(
  id: number,
  messageId: string,
  jobId: string,
  overrides: Partial<MessageItem> = {},
): MessageItem {
  return {
    id,
    turn_id: "turn-sample",
    session_id: "session-sample",
    message_id: messageId,
    role: "assistant",
    subagent: null,
    origin: "agent",
    content: [{ type: "text", text: "Sample output" }],
    text: "Sample output",
    synthetic_message_id: false,
    started_at: STARTED_AT,
    ended_at: ENDED_AT,
    job_id: jobId,
    request_id: null,
    ...overrides,
  };
}

function sampleChunk(
  eventId: string,
  messageId: string,
  jobId: string,
  overrides: Partial<VisualChunk> = {},
): VisualChunk {
  return {
    eventId,
    messageId,
    jobId,
    role: "assistant",
    subagent: null,
    blockIndex: 0,
    text: "Sample output",
    ts: "2026-11-18T10:00:02Z",
    ...overrides,
  };
}

function sampleTool(
  toolCallId: string,
  jobId: string,
  overrides: Partial<ToolCall> = {},
): ToolCall {
  return {
    turn_id: "turn-sample",
    tool_call_id: toolCallId,
    session_id: "session-sample",
    job_id: jobId,
    subagent: null,
    title: "Read sample file",
    name: "read_file",
    kind: "tool",
    action: "read",
    targets: ["sample.txt"],
    status: "completed",
    background: false,
    content: { text: "sample" },
    locations: [],
    started_at: "2026-11-18T10:00:02Z",
    ended_at: "2026-11-18T10:00:03Z",
    ...overrides,
  };
}

function sampleEntry(overrides: Partial<TurnTimeline> = {}): TurnTimeline {
  return {
    turn: sampleTurn(),
    jobs: [],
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
    ...overrides,
  };
}

function sampleTimeline(entry: TurnTimeline): SessionTimeline {
  return {
    turns: { [entry.turn.turn_id]: entry },
    order: [entry.turn.turn_id],
    queue: [],
  };
}

describe("Visual execution data with sanitized samples", () => {
  it("maps a single-step run to one provider and its completed message", () => {
    const entry = sampleEntry({
      turn: sampleTurn({
        status: "completed",
        response: "Sample output",
        finished_at: ENDED_AT,
      }),
      jobs: [sampleJob("job-single", {
        status: "completed",
        duration_ms: 4000,
        finished_at: ENDED_AT,
      })],
      messages: [sampleMessage(1, "message-single", "job-single")],
      visualChunks: [sampleChunk("event-single", "message-single", "job-single")],
    });

    const scene = buildVisualScene(entry);
    expect(scene.regions.map((region) => region.job.job_id)).toEqual(["job-single"]);
    expect(scene.objects).toEqual(expect.arrayContaining([
      expect.objectContaining({ messageId: "message-single", jobId: "job-single", status: "completed" }),
    ]));
    expect(completedRecords(sampleTimeline(entry))).toEqual(expect.arrayContaining([
      expect.objectContaining({ kind: "final", objectId: "message:job-single:main:message-single:message" }),
    ]));
  });

  it("keeps parallel output assigned to its producing job", () => {
    const entry = sampleEntry({
      jobs: [
        sampleJob("job-parallel-a", { step_id: "branch-a", seq: 1 }),
        sampleJob("job-parallel-b", { step_id: "branch-b", seq: 2, provider: "sample-provider-b" }),
      ],
      visualChunks: [
        sampleChunk("event-parallel-a", "message-shared", "job-parallel-a"),
        sampleChunk("event-parallel-b", "message-shared", "job-parallel-b", { subagent: "reviewer" }),
      ],
    });

    const scene = buildVisualScene(entry);
    expect(activeJobs(entry).map((job) => job.job_id)).toEqual(["job-parallel-a", "job-parallel-b"]);
    expect(scene.objects).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: "message:job-parallel-a:main:message-shared:message", jobId: "job-parallel-a" }),
      expect.objectContaining({ id: "message:job-parallel-b:reviewer:message-shared:message", jobId: "job-parallel-b" }),
    ]));
  });

  it("maps a completed tool to its job without creating output blocks", () => {
    const entry = sampleEntry({
      jobs: [sampleJob("job-tool")],
      toolCalls: [sampleTool("tool-read", "job-tool")],
    });

    const scene = buildVisualScene(entry);
    expect(scene.objects).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: "tool:tool-read", jobId: "job-tool", status: "completed" }),
    ]));
    expect(visualChunks(entry)).toEqual([]);
    expect(completedRecords(sampleTimeline(entry))).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: "tool-tool-read", kind: "tool", summary: "completed · read" }),
    ]));
  });

  it("keeps loop control data out of provider regions", () => {
    const entry = sampleEntry({
      jobs: [
        sampleJob("job-loop-control", {
          step_id: "count",
          provider: "loop_count_detector",
          step_type: "loop_count_detector",
          status: "completed",
          execution_summary: {
            type: "loop_count_detector",
            availability: "recorded",
            watch: "work",
            limit: 3,
            count: 2,
            reached: false,
          },
        }),
        sampleJob("job-loop-work", { step_id: "work", iteration: 2, seq: 2 }),
      ],
    });

    expect(buildVisualScene(entry).regions.map((region) => region.job.job_id)).toEqual(["job-loop-work"]);
  });

  it("uses the nested agent rather than the sub-template control job as a provider", () => {
    const entry = sampleEntry({
      jobs: [
        sampleJob("job-sub-template", {
          step_id: "call-template",
          provider: "sub_template",
          step_type: "sub_template",
          status: "running",
          execution_summary: { type: "unknown", availability: "legacy" },
        }),
        sampleJob("job-nested-agent", {
          step_id: "call-template#write",
          seq: 2,
          provider: "sample-provider-nested",
        }),
      ],
      visualChunks: [sampleChunk("event-nested", "message-nested", "job-nested-agent")],
    });

    const scene = buildVisualScene(entry);
    expect(scene.regions.map((region) => region.job.job_id)).toEqual(["job-nested-agent"]);
    expect(scene.objects).toEqual(expect.arrayContaining([
      expect.objectContaining({ messageId: "message-nested", jobId: "job-nested-agent" }),
    ]));
  });

  it("keeps an unresolved human request out of completed records", () => {
    const entry = sampleEntry({
      turn: sampleTurn({
        status: "waiting_human",
        wait_kind: "agent_question",
        waiting_request: {
          kind: "question",
          title: "Choose an option",
          description: "Select one response.",
          options: ["Continue", "Stop"],
          request_id: "request-waiting",
        },
      }),
      jobs: [sampleJob("job-waiting", {
        status: "waiting_human",
        wait_kind: "agent_question",
      })],
      humanRequestId: "request-waiting",
      humanRequests: [{
        requestId: "request-waiting",
        kind: "question",
        title: "Choose an option",
        description: "Select one response.",
        options: ["Continue", "Stop"],
        ts: "2026-11-18T10:00:02Z",
        subagent: null,
        jobId: "job-waiting",
        closedAt: null,
      }],
    });

    const scene = buildVisualScene(entry);
    expect(activeJobs(entry)).toEqual([]);
    expect(scene.regions).toEqual([
      expect.objectContaining({ active: false, job: expect.objectContaining({ job_id: "job-waiting" }) }),
    ]);
    expect(completedRecords(sampleTimeline(entry)).some((record) => record.kind === "human")).toBe(false);
  });

  it("preserves failed job and tool completion facts", () => {
    const entry = sampleEntry({
      turn: sampleTurn({
        status: "failed",
        stop_reason: "error",
        error_code: "sample_error",
        error_message: "The sample run failed.",
        finished_at: ENDED_AT,
      }),
      jobs: [sampleJob("job-error", {
        status: "failed",
        exit_code: 1,
        error_code: "sample_error",
        error_message: "The sample job failed.",
        finished_at: ENDED_AT,
      })],
      toolCalls: [sampleTool("tool-error", "job-error", {
        status: "failed",
        content: { error: "Sample tool failure" },
      })],
    });

    const scene = buildVisualScene(entry);
    expect(scene.regions).toEqual([
      expect.objectContaining({ active: false, job: expect.objectContaining({ status: "failed" }) }),
    ]);
    expect(scene.objects).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: "tool:tool-error", status: "failed", jobId: "job-error" }),
    ]));
    expect(completedRecords(sampleTimeline(entry))).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: "tool-tool-error", summary: "failed · read" }),
    ]));
  });
});
