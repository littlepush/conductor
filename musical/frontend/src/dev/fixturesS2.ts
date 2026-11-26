




//








import type { Artifact, Job, MessageItem, QueueItem, ToolCall, TransitionRecord, Turn } from "../lib/api/types";
import type { TurnTimeline } from "../features/console/timeline/model";
import type { TimelineFixtureData } from "../features/console/consoleFixture";
import type { UiHints } from "../features/console/timeline/store";

const SESSION_ID = "cs_dev_pipeline";
const TURN_ID = "tn_01J9X4KM";
const WORKDIR = "/Users/dev/Projects/conductor";
const STARTED = "2026-10-25T14:02:11Z";



function makeTurn(overrides: Partial<Turn>): Turn {
  return {
    turn_id: TURN_ID,
    session_id: SESSION_ID,
    provider: "opencode",
    agent: null,
    thought_level: "high",
    model: "opencode/k2",
    workdir: WORKDIR,
    status: "running",
    stop_reason: null,
    exit_code: null,
    baton_instance: null,
    baton_version: null,
    agent_session_id: null,
    error_code: null,
    error_message: null,
    created_at: STARTED,
    started_at: STARTED,
    finished_at: null,
    duration_ms: null,
    usage: null,
    prompt_summary: null,
    open_tool_calls: null,
    mode: "",
    template_name: "dev-pipeline",
    template_version: null,
    response: null,
    resumed_from: null,
    wait_kind: null,
    waiting_request: null,
    steps_total: 1,
    ...overrides,
  };
}

function makeJob(overrides: Partial<Job>): Job {
  return {
    job_id: "jb_x",
    turn_id: TURN_ID,
    session_id: SESSION_ID,
    kind: "step",
    step_id: "step",
    iteration: null,
    seq: 1,
    provider: "opencode",
    agent: "archer",
    conversation: null,
    status: "completed",
    exit_code: 0,
    error_code: null,
    error_message: null,
    output: null,
    usage: null,
    format_retry_count: null,
    duration_ms: null,
    started_at: null,
    finished_at: null,
    created_at: STARTED,
    wait_kind: null,
    waiting_request: null,
  inputs: null,
    attempt_no: null,
    previous_job_id: null,
    ...overrides,
  };
}

let messageSeq = 100;
function makeMessage(overrides: Partial<MessageItem>): MessageItem {
  messageSeq += 1;
  return {
    id: messageSeq,
    turn_id: TURN_ID,
    session_id: SESSION_ID,
    message_id: `m_${messageSeq}`,
    role: "assistant",
    subagent: null,
    origin: "agent",
    content: [],
    text: "",
    synthetic_message_id: false,
    started_at: STARTED,
    ended_at: STARTED,
    ...overrides,
  };
}

function makeTool(overrides: Partial<ToolCall>): ToolCall {
  return {
    turn_id: TURN_ID,
    tool_call_id: "tc_x",
    session_id: SESSION_ID,
    subagent: null,
    title: "",
    name: "Read",
    kind: "execute",
    action: "read_file",
    targets: null,
    status: "completed",
    background: false,
    content: null,
    locations: null,
    started_at: null,
    ended_at: null,
    ...overrides,
  };
}

function makeArtifact(overrides: Partial<Artifact>): Artifact {
  return {
    turn_id: TURN_ID,
    session_id: SESSION_ID,
    name: "plan",
    job_id: "jb_x",
    formatted: false,
    format: null,
    update_mode: "overwrite",
    consume: "always",
    content: "",
    created_at: STARTED,
    ...overrides,
  };
}

function makeTurnTimeline(overrides: Partial<TurnTimeline> & { turn: Turn }): TurnTimeline {
  return {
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
    ...overrides,
  };
}



const TURN_PREV_ID = "tn_turn1";





function makePrevTurn(): TurnTimeline {
  return makeTurnTimeline({
    turn: makeTurn({
      turn_id: TURN_PREV_ID,
      status: "completed",
      duration_ms: 42100,
      prompt_summary: "change the reconciliation storage engine to PostgreSQL plan",
      created_at: "2026-10-25T13:00:00Z",
      started_at: "2026-10-25T13:00:00Z",
      finished_at: "2026-10-25T13:00:42Z",
    }),
    jobs: [
      makeJob({ job_id: "jb_prev1", turn_id: TURN_PREV_ID, step_id: "archer", seq: 1, duration_ms: 38200, started_at: "2026-10-25T13:00:01Z", finished_at: "2026-10-25T13:00:39Z" }),
      makeJob({ job_id: "jb_prev2", turn_id: TURN_PREV_ID, step_id: "archer__formatter", kind: "formatter", seq: 2, duration_ms: 3900, started_at: "2026-10-25T13:00:40Z", finished_at: "2026-10-25T13:00:44Z", agent: "archer__formatter" }),
    ],
  });
}


const PLAN_CONTENT = `${"# payment module refactor plan\n## 1. module boundaries PaymentCore / ChannelAdapter / …\n".repeat(86)}`;



const REFACTOR_DOC_HEAD = [
  "# payment module refactor plan",
  "## 1. module boundaries PaymentCore / ChannelAdapter / …",
  ...Array.from({ length: 210 }, (_, i) => `// plan section ${i + 1} `.padEnd(19, "·").slice(0, 19)),
].join("\n");

const REFACTOR_DOC = REFACTOR_DOC_HEAD + "·".repeat(4302 - REFACTOR_DOC_HEAD.length);
if (REFACTOR_DOC.length !== 4302) {
  throw new Error("fixture REFACTOR_DOC length drift: " + REFACTOR_DOC.length);
}

function editDiff(added: number, removed: number): string {
  const lines = ["@@ -1,3 +1,3 @@"];
  for (let i = 0; i < added; i += 1) {
    lines.push(`+ added line ${i + 1}`);
  }
  for (let i = 0; i < removed; i += 1) {
    lines.push(`- removed line ${i + 1}`);
  }
  return lines.join("\n");
}

const USAGE = { input_tokens: 12400, output_tokens: 3100 };
const WAITING_REQUEST = {
  kind: "question",
  title: "please confirm database type",
  description: "The reconciliation storage engine affects the migration guide. Use PostgreSQL or MySQL?",
  options: ["PostgreSQL", "MySQL"],
};

const THINKING_CLARA = "The plan keeps reconciliation logic in the Reconciliation module, but the transaction isolation level affects consistency. I need the database choice before providing a result.";
const MSG_CLARA = "The overall structure is sound. Before I provide the review result, please answer one question that affects the migration guide.";
const MSG_ARCHER = "I reviewed the existing payment code and interfaces. The draft separates PaymentCore, ChannelAdapter, and Reconciliation, and the full plan is in .opencode/plans/payment-refactor.md.";
const CODE_BLOCK = "# payment module refactor plan\n## 1. module boundaries PaymentCore / ChannelAdapter / …";



function thinkingKey(message: MessageItem): string {
  return `m${message.id}`;
}

function queueItem(id: string, text: string, withAttachment: boolean): QueueItem {
  return {
    queue_id: id,
    session_id: SESSION_ID,
    created_at: "2026-10-25T14:02:40Z",
    provider: "opencode",
    agent: null,
    thought_level: "high",
    model: "opencode/k2",
    workdir: WORKDIR,
    prompt: [
      ...(withAttachment
        ? [{ type: "resource_link", uri: "file:///Users/dev/Projects/conductor/docs/spec.txt", name: "spec.txt" } as const]
        : []),
      { type: "text", text },
    ],
    conductor_template: { name: "dev-pipeline" },
    preferred: false,
  };
}





const THINKING_CLARA_MSG = makeMessage({
  role: "reasoning",
  text: THINKING_CLARA,
  started_at: "2026-10-25T14:02:20Z",
  ended_at: "2026-10-25T14:02:26.800Z",
});

const S2_TURN = makeTurnTimeline({
  turn: makeTurn({
    status: "waiting_human",
    wait_kind: "agent_question",
    waiting_request: WAITING_REQUEST,
    usage: USAGE,
    duration_ms: 161000,
    prompt_summary: "Update the migration guide after choosing a database",
  }),
  humanRequestId: "rq_7f2",
  humanRequests: [
    {
      requestId: "rq_7f2",
      kind: "question",
      title: WAITING_REQUEST.title,
      description: WAITING_REQUEST.description,
      options: WAITING_REQUEST.options,
      ts: "2026-10-25T14:02:31Z",
      subagent: null,
      jobId: "jb_clara",
      closedAt: null,
    },
  ],
  jobs: [
    makeJob({ job_id: "jb_archer", step_id: "archer", seq: 1, duration_ms: 38200, started_at: "2026-10-25T14:01:00Z", finished_at: "2026-10-25T14:01:38Z" }),
    makeJob({ job_id: "jb_fmt", step_id: "archer__formatter", kind: "formatter", seq: 2, duration_ms: 3900, started_at: "2026-10-25T14:01:39Z", finished_at: "2026-10-25T14:01:43Z", agent: "archer__formatter" }),
    makeJob({ job_id: "jb_clara", step_id: "clara_review", seq: 3, status: "waiting_human", wait_kind: "agent_question", waiting_request: WAITING_REQUEST, started_at: STARTED, finished_at: null, agent: "clara" }),
  ],
  messages: [
    THINKING_CLARA_MSG,
    makeMessage({ role: "assistant", text: MSG_CLARA, started_at: "2026-10-25T14:02:28Z", ended_at: "2026-10-25T14:02:30Z" }),
  ],
  toolCalls: [
    makeTool({ tool_call_id: "tc_read", title: "src/payment/core.py", name: "Read", action: "read_file", targets: [`${WORKDIR}/src/payment/core.py`], started_at: "2026-10-25T14:01:05Z", ended_at: "2026-10-25T14:01:05.400" }),
    makeTool({ tool_call_id: "tc_write", title: ".opencode/plans/payment-refactor.md", name: "Write", kind: "edit", action: "write_file", targets: [`${WORKDIR}/.opencode/plans/payment-refactor.md`], started_at: "2026-10-25T14:01:10Z", ended_at: "2026-10-25T14:01:11.100", content: [{ type: "text", text: REFACTOR_DOC }] }),
  ],
  artifacts: [
    makeArtifact({ name: "plan", job_id: "jb_fmt", format: "read downstream via extra_inputs", content: PLAN_CONTENT, created_at: "2026-10-25T14:01:42Z" }),
    makeArtifact({ name: "review_verdict", job_id: "jb_clara", update_mode: "enum fmt", content: "", created_at: "2026-10-25T14:02:30Z" }),
  ],
});

export const FIXTURE_S2: TimelineFixtureData = {
  sessionId: SESSION_ID,


  turns: [makePrevTurn(), S2_TURN],
  queue: [
    queueItem("qu_q1", "change the reconciliation storage engine to PostgreSQL plan", true),
    queueItem("qu_q2", "Update the README installation section with screenshots", false),
  ],
  now: "2026-10-25T14:03:23Z",
};

export const HINTS_S2: Partial<UiHints> = {
  expandedThinking: [thinkingKey(THINKING_CLARA_MSG)],
  expandedTools: ["tc_write"],
};



const S21_TURN = makeTurnTimeline({
  turn: makeTurn({ status: "running", usage: USAGE, duration_ms: 47000, prompt_summary: "Update the migration guide after choosing a database" }),
  jobs: [
    makeJob({ job_id: "jb1", step_id: "archer", seq: 1, duration_ms: 38200, started_at: "2026-10-25T14:00:00Z", finished_at: "2026-10-25T14:00:38Z" }),
    makeJob({ job_id: "jb2", step_id: "archer__formatter", kind: "formatter", seq: 2, duration_ms: 3900, started_at: "2026-10-25T14:02:01Z", finished_at: "2026-10-25T14:02:05Z", agent: "archer__formatter" }),
    makeJob({ job_id: "jb3", step_id: "clara_review", seq: 3, iteration: 1, duration_ms: 12400, started_at: "2026-10-25T14:00:40Z", finished_at: "2026-10-25T14:00:52Z", agent: "clara" }),
    makeJob({ job_id: "jb4", step_id: "archer", seq: 4, iteration: 2, duration_ms: 9800, started_at: "2026-10-25T14:01:50Z", finished_at: "2026-10-25T14:02:00Z" }),
    makeJob({ job_id: "jb5", step_id: "archer__formatter", kind: "formatter", seq: 5, iteration: 2, duration_ms: 2100, started_at: "2026-10-25T14:02:06Z", finished_at: "2026-10-25T14:02:08Z", agent: "archer__formatter" }),
    makeJob({ job_id: "jb6", step_id: "clara_review", seq: 6, iteration: 2, status: "running", started_at: STARTED, finished_at: null, agent: "clara" }),
  ],
  messages: [
    makeMessage({ role: "reasoning", text: "Reviewing the existing plan...", started_at: "2026-10-25T14:01:51Z", ended_at: "2026-10-25T14:01:55Z" }),
    makeMessage({ role: "assistant", text: MSG_ARCHER, started_at: "2026-10-25T14:01:56Z", ended_at: "2026-10-25T14:01:59Z" }),
    makeMessage({ role: "reasoning", text: "Testing the storage assumptions: partial writes require an idempotent compensation task...", started_at: "2026-10-25T14:02:20Z", ended_at: "2026-10-25T14:02:26.800Z" }),
  ],
  live: {
    live_1: {
      messageId: "live_1",
      role: "assistant",
      subagent: null,
      text: "Analyzing transaction isolation for Reconciliation and preparing the compensation task table...",
      startedAt: "2026-10-25T14:02:30Z",
      appliedEventIds: {},
    },
  },
  toolCalls: [
    makeTool({ tool_call_id: "tc_read", title: "src/payment/core.py", name: "Read", action: "read_file", targets: [`${WORKDIR}/src/payment/core.py`], started_at: "2026-10-25T14:01:53Z", ended_at: "2026-10-25T14:01:53.400" }),
    makeTool({ tool_call_id: "tc_write", title: ".opencode/plans/payment-refactor.md", name: "Write", kind: "edit", action: "write_file", targets: [`${WORKDIR}/.opencode/plans/payment-refactor.md`], started_at: "2026-10-25T14:01:55Z", ended_at: "2026-10-25T14:01:56.100", content: [{ type: "text", text: CODE_BLOCK }] }),
  ],
  artifacts: [
    makeArtifact({ name: "plan", job_id: "jb2", content: PLAN_CONTENT, created_at: "2026-10-25T14:02:05Z" }),
    makeArtifact({ name: "review_verdict", job_id: "jb6", update_mode: "enum fmt", content: "", created_at: "2026-10-25T14:02:30Z" }),
  ],
});

export const FIXTURE_S2_1: TimelineFixtureData = {
  sessionId: SESSION_ID,
  turns: [makePrevTurn(), S21_TURN],
  queue: [queueItem("qu_q1", "Update the migration guide after choosing a database", true)],
  now: "2026-10-25T14:02:58Z",
};

export const HINTS_S2_1: Partial<UiHints> = {



  collapsedJobs: ["jb4"],
  expandedTools: ["tc_write"],
  downloadArtifacts: ["plan"],
};





const THINKING_CLARA_22_MSG = makeMessage({
  role: "reasoning",
  text: "The compensation task table needs an idempotency key, and the migration risks are covered. Result: approve.",
  started_at: "2026-10-25T14:03:05Z",
  ended_at: "2026-10-25T14:03:12Z",
});

const VERDICT_TRANSITIONS: TransitionRecord[] = [
  {
    id: 1,
    from_job_id: "jb3",
    step_id: "clara_review",
    matched: 0,
    detail: { rules: [{ index: 0, when: "marker contract", to: "cody", eligible: true, matched: true }] },
    next_step_id: "cody",
    created_at: "2026-10-25T14:03:52Z",
  },
];

const S22_TURN = makeTurnTimeline({
  turn: makeTurn({
    status: "completed",
    response: "Delivery complete: the payment refactor passed final verification and the merge request is ready. See the delivery report for details.",
    usage: USAGE,
    duration_ms: 252000,
    finished_at: "2026-10-25T14:06:23Z",
  }),
  jobs: [
    makeJob({ job_id: "jb1", step_id: "archer", seq: 1, duration_ms: 38200, started_at: "2026-10-25T14:02:12Z", finished_at: "2026-10-25T14:02:50Z" }),
    makeJob({ job_id: "jb2", step_id: "archer__formatter", kind: "formatter", seq: 2, duration_ms: 3900, started_at: "2026-10-25T14:02:51Z", finished_at: "2026-10-25T14:02:55Z", agent: "archer__formatter" }),
    makeJob({ job_id: "jb3", step_id: "clara_review", seq: 3, duration_ms: 52100, started_at: "2026-10-25T14:03:00Z", finished_at: "2026-10-25T14:03:52Z", agent: "clara" }),
  ],
  messages: [
    makeMessage({ role: "reasoning", text: "reasoning process...", started_at: "2026-10-25T14:02:13Z", ended_at: "2026-10-25T14:02:17Z" }),
    makeMessage({ role: "assistant", text: MSG_ARCHER, started_at: "2026-10-25T14:02:18Z", ended_at: "2026-10-25T14:02:22Z" }),
    THINKING_CLARA_22_MSG,
    makeMessage({ role: "assistant", text: "Review approved: the module boundaries are clear and the compensation task design is ready for implementation.", started_at: "2026-10-25T14:03:13Z", ended_at: "2026-10-25T14:03:15Z" }),
  ],
  toolCalls: [
    makeTool({ tool_call_id: "tc_read", title: "src/payment/core.py", name: "Read", action: "read_file", targets: [`${WORKDIR}/src/payment/core.py`], started_at: "2026-10-25T14:02:20Z", ended_at: "2026-10-25T14:02:20.400" }),
    makeTool({ tool_call_id: "tc_write", title: ".opencode/plans/payment-refactor.md", name: "Write", kind: "edit", action: "write_file", targets: [`${WORKDIR}/.opencode/plans/payment-refactor.md`], started_at: "2026-10-25T14:02:25Z", ended_at: "2026-10-25T14:02:26.100", content: [{ type: "text", text: CODE_BLOCK }] }),
    makeTool({ tool_call_id: "tc_edit_core", title: "src/payment/core.py", name: "Edit", kind: "edit", action: "edit_file", targets: [`${WORKDIR}/src/payment/core.py`], started_at: "2026-10-25T14:03:10Z", ended_at: "2026-10-25T14:03:15Z", content: [{ type: "text", text: editDiff(86, 41) }] }),
    makeTool({ tool_call_id: "tc_write_recon", title: "src/payment/reconciliation.py", name: "Write", kind: "edit", action: "edit_file", targets: [`${WORKDIR}/src/payment/reconciliation.py`], started_at: "2026-10-25T14:03:30Z", ended_at: "2026-10-25T14:03:35Z", content: [{ type: "text", text: editDiff(54, 12) }] }),
    makeTool({ tool_call_id: "tc_edit_readme", title: "README.md", name: "Edit", kind: "edit", action: "edit_file", targets: [`${WORKDIR}/README.md`], started_at: "2026-10-25T14:03:45Z", ended_at: "2026-10-25T14:03:47Z", content: [{ type: "text", text: editDiff(9, 2) }] }),
  ],
  artifacts: [
    makeArtifact({ name: "plan", job_id: "jb2", content: PLAN_CONTENT, created_at: "2026-10-25T14:02:55Z" }),
    makeArtifact({ name: "review_verdict", job_id: "jb3", update_mode: "enum fmt", content: "", created_at: "2026-10-25T14:03:52Z" }),
    makeArtifact({ name: "delivery_report", job_id: "jb3", update_mode: "formatted", formatted: true, content: "# Delivery report\n\nThe payment refactor passed final verification.", created_at: "2026-10-25T14:06:20Z" }),
  ],
  transitions: VERDICT_TRANSITIONS,
});

export const FIXTURE_S2_2: TimelineFixtureData = {
  sessionId: SESSION_ID,
  turns: [S22_TURN],
  queue: [],
  now: "2026-10-25T14:06:23Z",
};

export const HINTS_S2_2: Partial<UiHints> = {
  collapsedJobs: ["jb1"],

  expandedThinking: [thinkingKey(THINKING_CLARA_22_MSG)],
  expandedTools: ["tc_write"],
  downloadArtifacts: ["plan"],
  menuOpen: true,
  inspectorTab: "files",
};



const S23_TURN = makeTurnTimeline({
  turn: makeTurn({
    status: "failed",
    prompt_summary: "Update the migration guide after choosing a database",
    usage: USAGE,
    error_code: "output_format_error",
    error_message: "flow terminated: clara_review output contract validation failed · rerun budget exhausted",
    finished_at: "2026-10-25T14:02:32Z",
    duration_ms: 113000,
  }),
  jobs: [
    makeJob({ job_id: "jb1", step_id: "archer", seq: 1, duration_ms: 38200, started_at: "2026-10-25T14:01:00Z", finished_at: "2026-10-25T14:01:38Z" }),
    makeJob({ job_id: "jb2", step_id: "archer__formatter", kind: "formatter", seq: 2, duration_ms: 3900, started_at: "2026-10-25T14:01:39Z", finished_at: "2026-10-25T14:01:43Z", agent: "archer__formatter" }),
    makeJob({ job_id: "jb3", step_id: "clara_review", seq: 3, status: "failed", error_code: "output_format_error", error_message: "after two format-repair reruns, the reply still lacks the marker the orchestrator needs", format_retry_count: 2, duration_ms: 21300, started_at: "2026-10-25T14:02:11Z", finished_at: "2026-10-25T14:02:32Z", agent: "clara" }),
  ],
  messages: [
    makeMessage({ role: "reasoning", text: "reasoning process...", started_at: "2026-10-25T14:01:05Z", ended_at: "2026-10-25T14:01:09Z" }),
    makeMessage({ role: "assistant", text: MSG_ARCHER, started_at: "2026-10-25T14:01:10Z", ended_at: "2026-10-25T14:01:14Z" }),
  ],
  toolCalls: [
    makeTool({ tool_call_id: "tc_read", title: "src/payment/core.py", name: "Read", action: "read_file", targets: [`${WORKDIR}/src/payment/core.py`], started_at: "2026-10-25T14:01:05Z", ended_at: "2026-10-25T14:01:05.400" }),
    makeTool({ tool_call_id: "tc_write", title: ".opencode/plans/payment-refactor.md", name: "Write", kind: "edit", action: "write_file", targets: [`${WORKDIR}/.opencode/plans/payment-refactor.md`], started_at: "2026-10-25T14:01:10Z", ended_at: "2026-10-25T14:01:11.100", content: [{ type: "text", text: CODE_BLOCK }] }),
  ],
  artifacts: [
    makeArtifact({ name: "plan", job_id: "jb2", content: PLAN_CONTENT, created_at: "2026-10-25T14:01:42Z" }),
    makeArtifact({ name: "review_verdict", job_id: "jb3", update_mode: "enum fmt", content: "", created_at: "2026-10-25T14:02:30Z" }),
  ],
});

export const FIXTURE_S2_3: TimelineFixtureData = {
  sessionId: SESSION_ID,
  turns: [makePrevTurn(), S23_TURN],
  queue: [],
  now: "2026-10-25T14:06:23Z",
};

export const HINTS_S2_3: Partial<UiHints> = {


  collapsedJobs: ["jb1"],
  expandedTools: ["tc_write"],
  downloadArtifacts: ["plan"],
};



const TURN1_ID = "tn_turn1";
const S25_TURN1 = makeTurnTimeline({
  turn: makeTurn({
    turn_id: TURN1_ID,
    status: "completed",
    duration_ms: 42100,
    prompt_summary: "change the reconciliation storage engine to PostgreSQL plan",
    created_at: "2026-10-25T13:00:00Z",
    started_at: "2026-10-25T13:00:00Z",
    finished_at: "2026-10-25T13:00:42Z",
    template_name: "dev-pipeline",
    template_version: null,
  }),


  collapsed: true,
  jobs: [
    makeJob({ job_id: "jb_t1a", turn_id: TURN1_ID, step_id: "archer", seq: 1, duration_ms: 38200, started_at: "2026-10-25T13:00:01Z", finished_at: "2026-10-25T13:00:39Z" }),
    makeJob({ job_id: "jb_t1b", turn_id: TURN1_ID, step_id: "archer__formatter", kind: "formatter", seq: 2, duration_ms: 3900, started_at: "2026-10-25T13:00:40Z", finished_at: "2026-10-25T13:00:44Z", agent: "archer__formatter" }),
  ],


  toolCalls: [
    makeTool({ tool_call_id: "tc_t1_edit", turn_id: TURN1_ID, title: "src/payment/core.py", name: "Edit", kind: "edit", action: "edit_file", targets: [`${WORKDIR}/src/payment/core.py`], started_at: "2026-10-25T13:00:02Z", ended_at: "2026-10-25T13:00:02.400", content: [{ type: "text", text: editDiff(86, 41) }] }),
    makeTool({ tool_call_id: "tc_t1_write", turn_id: TURN1_ID, title: ".opencode/plans/payment-refactor.md", name: "Write", kind: "edit", action: "write_file", targets: [`${WORKDIR}/.opencode/plans/payment-refactor.md`], started_at: "2026-10-25T13:00:20Z", ended_at: "2026-10-25T13:00:21.100", content: [{ type: "text", text: "plan v1" }] }),
  ],
});

const S25_TURN2 = makeTurnTimeline({
  turn: makeTurn({
    status: "waiting_human",
    wait_kind: "agent_question",
    waiting_request: WAITING_REQUEST,
    usage: USAGE,
    duration_ms: 161000,
    prompt_summary: "Update the migration guide after choosing a database",
  }),
  humanRequestId: "rq_7f2",
  jobs: S2_TURN.jobs,
  messages: [
    makeMessage({ role: "user", origin: "podium", text: "Update the migration guide after choosing a database", started_at: "2026-10-25T14:02:11Z", ended_at: "2026-10-25T14:02:11Z" }),
    ...S2_TURN.messages,
  ],
  toolCalls: [],
  artifacts: S2_TURN.artifacts,
});

export const FIXTURE_S2_5: TimelineFixtureData = {
  sessionId: SESSION_ID,
  turns: [S25_TURN1, S25_TURN2],
  queue: [
    queueItem("qu_q1", "change the reconciliation storage engine to PostgreSQL plan", true),
    queueItem("qu_q2", "Update the README installation section with screenshots", false),
  ],
  now: "2026-10-25T14:03:23Z",
};

export const HINTS_S2_5: Partial<UiHints> = {
  expandedTools: [],
};
