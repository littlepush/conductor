// U6 fixture 数据：S2 / S2.1 / S2.2 / S2.3 / S2.5 五个页面态的确定性时间线数据，
// 复刻设计稿示例内容（会话 dev-pipeline: 支付模块重构 / turn tn_01J9X4KM /
// 模板 dev-pipeline v3 / 服务 opencode · archer / clara_review）。
// 时间轴统一锚在 2026-10-25T14:02:11Z（turn started），各 fixture 用 now 冻结时钟
// 推出设计稿的 elapsed 文案（S2 01:12 / S2.1 00:47 / S2.2 04:12）。
//
// 与设计稿的数据出入（已在 calibration/u6/README 留档）：
// - steps_total 恒 1：设计稿无 STEP n/m 展示位，真实编排 turn 由会话头追加
//   " · STEP n/m"（steps_total > 1 时），fixture 为像素一致不触发；
// - S2.2 的 ARTIFACTS 面板含 delivery_report（终态回复产物）共 3 条，
//   设计稿画 2 条（第 3 条只出现在 FINAL RESPONSE 卡内）——按真实数据形状呈现；
// - S2.2 FILES 末行 #n 归属按时间窗归属到 clara_review（#3），设计稿画 #4
//   （其 JOBS 面板只有 3 条，#4 无对应 job）。

import type { Artifact, Job, MessageItem, QueueItem, ToolCall, TransitionRecord, Turn } from "../lib/api/types";
import type { TurnTimeline } from "../features/console/timeline/model";
import type { TimelineFixtureData } from "../features/console/consoleFixture";
import type { UiHints } from "../features/console/timeline/store";

const SESSION_ID = "cs_dev_pipeline";
const TURN_ID = "tn_01J9X4KM";
const WORKDIR = "/Users/dev/Projects/conductor";
const STARTED = "2026-10-25T14:02:11Z";

// ---------- 造数小工具 ----------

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

// ---------- 走查批 D：右栏手风琴倒序共用的更早 turn（#1 收起行数据源） ----------

const TURN_PREV_ID = "tn_turn1";

/** 更早完成的 turn #1（设计稿右栏 #1 收起行：把对账模块… / completed / 42.1s；
 *  时间线排在当前 turn 之前，右栏倒序后排在最底下）。S2 / S2.1 / S2.3 共用。
 *  时间线内默认展开（走查批 G21：全部 turn 默认展开、新 turn 不自动折叠），
 *  右栏收起行样式由手风琴自身承载，不依赖时间线折叠态。 */
function makePrevTurn(): TurnTimeline {
  return makeTurnTimeline({
    turn: makeTurn({
      turn_id: TURN_PREV_ID,
      status: "completed",
      duration_ms: 42100,
      prompt_summary: "把对账模块的存储引擎改为 PostgreSQL 方案",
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

// 4.2 KB 的产物内容（plan 的 size 注记来自 content 长度）
const PLAN_CONTENT = `${"# 支付模块重构方案\n## 1. 子模块划分 PaymentCore / ChannelAdapter / …\n".repeat(86)}`;
// 212 行的写入内容（FILES 行 +212 -0 的推导来源）
// 212 行共 4302 字节（设计稿 input { path, bytes: 4302 }、FILES +212、
// 展开代码块前两行 = 文档头两行的口径）
const REFACTOR_DOC_HEAD = [
  "# 支付模块重构方案",
  "## 1. 子模块划分 PaymentCore / ChannelAdapter / …",
  ...Array.from({ length: 210 }, (_, i) => `// plan section ${i + 1} `.padEnd(19, "·").slice(0, 19)),
].join("\n");
// 末行补齐到总长 4302 字节（换行 211 个）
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
  title: "请确认数据库类型",
  description: "对账子模块的存储引擎选型会影响迁移章节：PostgreSQL 还是 MySQL？",
  options: ["PostgreSQL", "MySQL"],
};

const THINKING_CLARA = "方案把对账逻辑集中在 Reconciliation 子模块，但存储引擎的事务隔离级别直接影响对账一致性方案——在给出 verdict 之前需要先确认数据库类型。";
const MSG_CLARA = "方案整体结构合理。在出具审查结论前，有一个会影响迁移章节的问题需要你确认。";
const MSG_ARCHER = "已读取支付模块现有代码与接口定义，方案草稿完成：拆分为 PaymentCore / ChannelAdapter / Reconciliation 三个子模块，完整文档写入.opencode/plans/payment-refactor.md。";
const CODE_BLOCK = "# 支付模块重构方案\n## 1. 子模块划分 PaymentCore / ChannelAdapter / …";

/** 时间线 thinking 节点键（与 timeline/model.ts assemble 的消息键同口径：`m<消息id>`），
    供 uiHints.expandedThinking 按定稿图固定默认展开的推理块。 */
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

// ---------- S2：waiting_human 基准态 ----------

// S2 基准定稿图的 clara 推理块是展开演示（THINKING · 6.8s + 斜体正文），
// 提到模块级以便 HINTS_S2 按节点键固定展开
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
    prompt_summary: "补充：数据库选型确定后更新迁移章节",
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
  // 走查批 D（Issue #19）：右栏手风琴倒序演示——更早完成的 turn #1 排最底，
  // #2（waiting_human）展开排第一
  turns: [makePrevTurn(), S2_TURN],
  queue: [
    queueItem("qu_q1", "把对账模块的存储引擎改为 PostgreSQL 方案", true),
    queueItem("qu_q2", "更新 README 安装章节（附带截图）", false),
  ],
  now: "2026-10-25T14:03:23Z",
};

export const HINTS_S2: Partial<UiHints> = {
  expandedThinking: [thinkingKey(THINKING_CLARA_MSG)],
  expandedTools: ["tc_write"],
};

// ---------- S2.1：running 流式态 ----------

const S21_TURN = makeTurnTimeline({
  turn: makeTurn({ status: "running", usage: USAGE, duration_ms: 47000, prompt_summary: "补充：数据库选型确定后更新迁移章节" }),
  jobs: [
    makeJob({ job_id: "jb1", step_id: "archer", seq: 1, duration_ms: 38200, started_at: "2026-10-25T14:00:00Z", finished_at: "2026-10-25T14:00:38Z" }),
    makeJob({ job_id: "jb2", step_id: "archer__formatter", kind: "formatter", seq: 2, duration_ms: 3900, started_at: "2026-10-25T14:02:01Z", finished_at: "2026-10-25T14:02:05Z", agent: "archer__formatter" }),
    makeJob({ job_id: "jb3", step_id: "clara_review", seq: 3, iteration: 1, duration_ms: 12400, started_at: "2026-10-25T14:00:40Z", finished_at: "2026-10-25T14:00:52Z", agent: "clara" }),
    makeJob({ job_id: "jb4", step_id: "archer", seq: 4, iteration: 2, duration_ms: 9800, started_at: "2026-10-25T14:01:50Z", finished_at: "2026-10-25T14:02:00Z" }),
    makeJob({ job_id: "jb5", step_id: "archer__formatter", kind: "formatter", seq: 5, iteration: 2, duration_ms: 2100, started_at: "2026-10-25T14:02:06Z", finished_at: "2026-10-25T14:02:08Z", agent: "archer__formatter" }),
    makeJob({ job_id: "jb6", step_id: "clara_review", seq: 6, iteration: 2, status: "running", started_at: STARTED, finished_at: null, agent: "clara" }),
  ],
  messages: [
    makeMessage({ role: "reasoning", text: "推演既有方案...", started_at: "2026-10-25T14:01:51Z", ended_at: "2026-10-25T14:01:55Z" }),
    makeMessage({ role: "assistant", text: MSG_ARCHER, started_at: "2026-10-25T14:01:56Z", ended_at: "2026-10-25T14:01:59Z" }),
    makeMessage({ role: "reasoning", text: "推演存储层假设：如果对账期间发生部分写入，补偿任务需要幂等键……", started_at: "2026-10-25T14:02:20Z", ended_at: "2026-10-25T14:02:26.800Z" }),
  ],
  live: {
    live_1: {
      messageId: "live_1",
      role: "assistant",
      subagent: null,
      text: "正在分析 Reconciliation 子模块的事务隔离方案，准备引入补偿任务表……",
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
  queue: [queueItem("qu_q1", "补充：数据库选型确定后更新迁移章节", true)],
  now: "2026-10-25T14:02:58Z",
};

export const HINTS_S2_1: Partial<UiHints> = {
  // 定稿图（!146 重导出）的 THINKING 行是收起态：真实态默认收起后与此对齐，
  // 无需 expandedThinking；collapsedThinking 是旧 JobCard 模型遗留（按 job_id
  // 键），事件流模型下无人消费，随本字段更新移除
  collapsedJobs: ["jb4"],
  expandedTools: ["tc_write"],
  downloadArtifacts: ["plan"],
};

// ---------- S2.2：completed 态 ----------

// 定稿图的 clara 推理块（JOB #3 分段，6.8s）是展开演示；archer 的第一块
// （THINKING · 4.1s）是收起态。提到模块级以便 HINTS_S2_2 按节点键固定展开
const THINKING_CLARA_22_MSG = makeMessage({
  role: "reasoning",
  text: "推演存储层假设：补偿任务表需要幂等键；迁移章节的风险点已覆盖——结论：通过。",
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
    response: "交付完成：支付模块重构已实施并通过最终验证，MR 已提交等待合并。完整说明见交付报告。",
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
    makeMessage({ role: "reasoning", text: "推理过程...", started_at: "2026-10-25T14:02:13Z", ended_at: "2026-10-25T14:02:17Z" }),
    makeMessage({ role: "assistant", text: MSG_ARCHER, started_at: "2026-10-25T14:02:18Z", ended_at: "2026-10-25T14:02:22Z" }),
    THINKING_CLARA_22_MSG,
    makeMessage({ role: "assistant", text: "方案评审通过：结构调整合理，补偿任务表设计可行，可以进入开发阶段。", started_at: "2026-10-25T14:03:13Z", ended_at: "2026-10-25T14:03:15Z" }),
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
    makeArtifact({ name: "delivery_report", job_id: "jb3", update_mode: "formatted", formatted: true, content: "# 交付报告\n\n支付模块重构已实施并通过最终验证。", created_at: "2026-10-25T14:06:20Z" }),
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
  // 定稿图：clara 推理块展开（JOB #3 分段内），archer 的第一块收起
  expandedThinking: [thinkingKey(THINKING_CLARA_22_MSG)],
  expandedTools: ["tc_write"],
  downloadArtifacts: ["plan"],
  menuOpen: true,
  inspectorTab: "files",
};

// ---------- S2.3：failed 态 ----------

const S23_TURN = makeTurnTimeline({
  turn: makeTurn({
    status: "failed",
    prompt_summary: "补充：数据库选型确定后更新迁移章节",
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
    makeMessage({ role: "reasoning", text: "推理过程...", started_at: "2026-10-25T14:01:05Z", ended_at: "2026-10-25T14:01:09Z" }),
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
  // 定稿图的 THINKING 行是收起态；提示文字（collapsed · click to expand）
  // 已于 2026-11-05 按用户决定删除，默认收起即对齐
  collapsedJobs: ["jb1"],
  expandedTools: ["tc_write"],
  downloadArtifacts: ["plan"],
};

// ---------- S2.5：折叠态（多 turn + 双栏收起） ----------

const TURN1_ID = "tn_turn1";
const S25_TURN1 = makeTurnTimeline({
  turn: makeTurn({
    turn_id: TURN1_ID,
    status: "completed",
    duration_ms: 42100,
    prompt_summary: "把对账模块的存储引擎改为 PostgreSQL 方案",
    created_at: "2026-10-25T13:00:00Z",
    started_at: "2026-10-25T13:00:00Z",
    finished_at: "2026-10-25T13:00:42Z",
    template_name: "dev-pipeline",
    template_version: null,
  }),
  // 显式收起 = 手动折叠演示（S2.5 折叠态；G21 后默认全部展开，这里的折叠
  // 对应用户点行头的手动折叠，fixture 直接种子该态）
  collapsed: true,
  jobs: [
    makeJob({ job_id: "jb_t1a", turn_id: TURN1_ID, step_id: "archer", seq: 1, duration_ms: 38200, started_at: "2026-10-25T13:00:01Z", finished_at: "2026-10-25T13:00:39Z" }),
    makeJob({ job_id: "jb_t1b", turn_id: TURN1_ID, step_id: "archer__formatter", kind: "formatter", seq: 2, duration_ms: 3900, started_at: "2026-10-25T13:00:40Z", finished_at: "2026-10-25T13:00:44Z", agent: "archer__formatter" }),
  ],
  // 两个文件改动：右栏窄轨 file 计数 = 2（设计稿 S2.5）；turn 在时间线里
  // 收起，这些 tool_call 行不渲染，不影响时间线像素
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
    prompt_summary: "补充：数据库选型确定后更新迁移章节",
  }),
  humanRequestId: "rq_7f2",
  jobs: S2_TURN.jobs,
  messages: [
    makeMessage({ role: "user", origin: "podium", text: "补充：数据库选型确定后更新迁移章节", started_at: "2026-10-25T14:02:11Z", ended_at: "2026-10-25T14:02:11Z" }),
    ...S2_TURN.messages,
  ],
  toolCalls: [],
  artifacts: S2_TURN.artifacts,
});

export const FIXTURE_S2_5: TimelineFixtureData = {
  sessionId: SESSION_ID,
  turns: [S25_TURN1, S25_TURN2],
  queue: [
    queueItem("qu_q1", "把对账模块的存储引擎改为 PostgreSQL 方案", true),
    queueItem("qu_q2", "更新 README 安装章节（附带截图）", false),
  ],
  now: "2026-10-25T14:03:23Z",
};

export const HINTS_S2_5: Partial<UiHints> = {
  expandedTools: [],
};
