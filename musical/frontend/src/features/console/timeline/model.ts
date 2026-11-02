// S2 消息时间线的纯数据层（方案 §4.4「时间线」：turn 为组、按序平铺的内存结构）。
// 本文件只做无副作用的纯函数：帧归约（turn/job/message/event/queue）、
// 平铺条目装配（thinking / tool_call / message / formatter / artifact 同级的
// 渲染模型）、STEP n/m 统计、FILES 行计算、Transcript markdown 拼接。
// 订阅与 REST 补齐在 store.ts，本文件便于 vitest 全覆盖。
//
// 数据来源口径（podium/docs/api.md）：
// - turn / job / message 帧与 REST 列表同构（§4.2b / §4.2c / §5）；
// - event 帧是 baton envelope 原样（report-protocol-v1.md §5.2），
//   时间线消费其中的 tool_call（全量快照）/ message_chunk（流式增量）/
//   human_request（横幅的 request_id）；
// - queue 帧四种 action（§4.2h），重连后以 GET …/queue 快照重建（不进补洞序列）；
// - artifacts / transitions 只有 REST（§4.2c），turn 终态后由 store 拉取补齐。

import type {
  Artifact,
  Job,
  MessageItem,
  QueueItem,
  ToolCall,
  TransitionRecord,
  Turn,
} from "../../../lib/api/types";
import type { BatonEvent, ClientFrame, QueueFrame } from "../../../lib/ws/frames";

/** 流式聚合中的消息（message_chunk 事件累积，闭合后被 message 帧取代）。 */
export interface LiveMessage {
  messageId: string;
  role: "assistant" | "reasoning";
  text: string;
  /** 首块事件时间（thinking 时长的起点） */
  startedAt: string;
  /**
   * 已应用的 chunk 事件编号集合。流式块是纯追加聚合：重订阅时连接层按游标
   * 完整重放历史事件（含进行中 turn 的 message_chunk），store 里的累积文本
   * 已包含重放前的块，直接再追加会拼接两遍。块级按事件编号去重是最后防线——
   * 连接层 EventDeduper 的 seen 集合是 FIFO 封顶的（长会话挤出最老编号，见
   * lib/ws/events.ts），挡不住「对 store 只交付一次」的要求。消息闭合
   * （message 帧到达）时 live 项连同本集合一起删除，内存有界。
   */
  appliedEventIds: Record<string, true>;
}

/** 一个 turn 的时间线状态（按 turn_id upsert）。 */
export interface TurnTimeline {
  turn: Turn;
  /** seq 升序（seq 为空时按 created_at 稳定排序） */
  jobs: Job[];
  /** id 升序 */
  messages: MessageItem[];
  /** tool_call 事件累积的全量快照（首见顺序） */
  toolCalls: ToolCall[];
  /** message_chunk 累积的未闭合消息 */
  live: Record<string, LiveMessage>;
  /** human_request 事件的 request_id（横幅头部展示；declared 等待为 null） */
  humanRequestId: string | null;
  /** REST 补齐：产物（null = 尚未拉取） */
  artifacts: Artifact[] | null;
  /** REST 补齐：转移评估（null = 尚未拉取） */
  transitions: TransitionRecord[] | null;
  /** 折叠态（S2.5 折叠行；全部 turn 默认展开，仅用户点行头手动折叠） */
  collapsed: boolean;
}

/** 一个会话的时间线状态（会话打开期间存活于内存）。 */
export interface SessionTimeline {
  turns: Record<string, TurnTimeline>;
  /** turn_id 按 created_at 升序（时间线从最旧一排到最新） */
  order: string[];
  /** 队列快照（FIFO，队首在前） */
  queue: QueueItem[];
}

/** 空会话时间线。 */
export function emptyTimeline(): SessionTimeline {
  return { turns: {}, order: [], queue: [] };
}

/** turn 终态集合（podium 状态机；waiting_human 不算终态）。 */
const TURN_TERMINAL = new Set(["completed", "failed", "cancelled", "incomplete", "error"]);

export function isTerminalStatus(status: string): boolean {
  return TURN_TERMINAL.has(status);
}

/** job 终态集合。 */
const JOB_TERMINAL = new Set(["completed", "failed", "cancelled"]);

export function isJobTerminal(status: string): boolean {
  return JOB_TERMINAL.has(status);
}

// ---------- 帧归约 ----------

/**
 * 应用一帧到时间线，返回新状态（纯函数，store 里 set 使用）。
 * 全部按「按键更新的状态」消费：turn 按 turn_id、job 按 job_id、
 * message 按消息 id、tool_call 按 tool_call_id upsert，乱序/重复安全。
 */
export function applyFrame(state: SessionTimeline, frame: ClientFrame): SessionTimeline {
  switch (frame.frame) {
    case "turn":
      return upsertTurn(state, frame.turn);
    case "job":
      return upsertJob(state, frame.job);
    case "message":
      return upsertMessage(state, frame.message);
    case "event":
      return applyEvent(state, frame.event);
    case "queue":
      return applyQueueFrame(state, frame);
  }
}

function upsertTurn(state: SessionTimeline, turn: Turn): SessionTimeline {
  const existing = state.turns[turn.turn_id];
  const entry: TurnTimeline = existing
    ? { ...existing, turn }
    : {
        turn,
        jobs: [],
        messages: [],
        toolCalls: [],
        live: {},
        humanRequestId: null,
        artifacts: null,
        transitions: null,
        collapsed: false,
      };
  const turns = { ...state.turns, [turn.turn_id]: entry };
  // 新 turn 到达不再自动折叠更早终态 turn（走查批 G21 定稿规则：全部 turn 默认
  // 展开、用户输入行打开即可见；折叠只由用户点行头手动触发，见 toggleCollapsed）
  const order = existing
    ? state.order
    : [...state.order, turn.turn_id].sort((a, b) => {
        const ta = turns[a].turn.created_at;
        const tb = turns[b].turn.created_at;
        return ta === tb ? (a < b ? -1 : 1) : ta < tb ? -1 : 1;
      });
  return { ...state, turns, order };
}

function upsertJob(state: SessionTimeline, job: Job): SessionTimeline {
  const turnEntry = state.turns[job.turn_id];
  if (!turnEntry) {
    return state;
  }
  const index = turnEntry.jobs.findIndex((item) => item.job_id === job.job_id);
  const jobs = index >= 0 ? turnEntry.jobs.map((item) => (item.job_id === job.job_id ? job : item)) : [...turnEntry.jobs, job];
  jobs.sort(compareJobs);
  return { ...state, turns: { ...state.turns, [job.turn_id]: { ...turnEntry, jobs } } };
}

function compareJobs(a: Job, b: Job): number {
  const sa = a.seq ?? Number.MAX_SAFE_INTEGER;
  const sb = b.seq ?? Number.MAX_SAFE_INTEGER;
  if (sa !== sb) {
    return sa - sb;
  }
  return a.created_at === b.created_at ? 0 : a.created_at < b.created_at ? -1 : 1;
}

function upsertMessage(state: SessionTimeline, message: MessageItem): SessionTimeline {
  const turnEntry = state.turns[message.turn_id];
  if (!turnEntry) {
    return state;
  }
  const index = turnEntry.messages.findIndex((item) => item.id === message.id);
  const messages =
    index >= 0
      ? turnEntry.messages.map((item) => (item.id === message.id ? message : item))
      : [...turnEntry.messages, message];
  messages.sort((a, b) => a.id - b.id);
  // 闭合消息取代同 message_id 的流式聚合
  const live = { ...turnEntry.live };
  delete live[message.message_id];
  return { ...state, turns: { ...state.turns, [message.turn_id]: { ...turnEntry, messages, live } } };
}

/** 从 event 帧提取 tool_call 全量快照（baton 补丁合并后上报，字段可能缺）。 */
export function toolCallFromEvent(event: BatonEvent): ToolCall | null {
  if (event.event !== "tool_call") {
    return null;
  }
  const data = event.data ?? {};
  const toolCallId = data.tool_call_id;
  if (typeof toolCallId !== "string" || !toolCallId) {
    return null;
  }
  return {
    turn_id: "",
    tool_call_id: toolCallId,
    session_id: event.session_id,
    title: (data.title as string | null) ?? null,
    name: typeof data.name === "string" ? data.name : null,
    kind: typeof data.kind === "string" ? data.kind : null,
    action: typeof data.action === "string" ? data.action : "other",
    targets: (data.targets as ToolCall["targets"]) ?? null,
    status: typeof data.status === "string" ? data.status : "pending",
    background: Boolean(data.background),
    content: (data.content as ToolCall["content"]) ?? null,
    locations: (data.locations as ToolCall["locations"]) ?? null,
    started_at: (data.started_at as string | null) ?? event.ts,
    ended_at: (data.ended_at as string | null) ?? null,
  };
}

function applyEvent(state: SessionTimeline, event: BatonEvent): SessionTimeline {
  if (event.event === "message_chunk") {
    return applyChunk(state, event);
  }
  if (event.event === "tool_call") {
    const snapshot = toolCallFromEvent(event);
    if (!snapshot) {
      return state;
    }
    // tool_call 事件不带 turn_id：按已挂载 turn 的 tool_call_id 就近归并
    return upsertToolCall(state, snapshot);
  }
  if (event.event === "human_request") {
    const requestId = event.data?.request_id as string | undefined;
    // 等待中的 turn 至多一个：挂到最新的非终态 turn
    const target = latestOpenTurn(state);
    if (!target || !requestId) {
      return state;
    }
    const entry = state.turns[target];
    return { ...state, turns: { ...state.turns, [target]: { ...entry, humanRequestId: requestId } } };
  }
  return state;
}

function upsertToolCall(state: SessionTimeline, snapshot: ToolCall): SessionTimeline {
  // 事件没有 turn 归属：找已包含该 tool_call_id 的 turn，否则挂到最新 turn
  let turnId: string | null = null;
  for (const id of state.order) {
    if (state.turns[id].toolCalls.some((item) => item.tool_call_id === snapshot.tool_call_id)) {
      turnId = id;
      break;
    }
  }
  turnId = turnId ?? state.order[state.order.length - 1] ?? null;
  if (!turnId) {
    return state;
  }
  const entry = state.turns[turnId];
  const withTurn = { ...snapshot, turn_id: turnId };
  const index = entry.toolCalls.findIndex((item) => item.tool_call_id === withTurn.tool_call_id);
  const toolCalls =
    index >= 0
      ? entry.toolCalls.map((item) => (item.tool_call_id === withTurn.tool_call_id ? withTurn : item))
      : [...entry.toolCalls, withTurn];
  return { ...state, turns: { ...state.turns, [turnId]: { ...entry, toolCalls } } };
}

/** 从 message_chunk 事件累积流式文本（按 message_id 追加 text 块）。 */
function applyChunk(state: SessionTimeline, event: BatonEvent): SessionTimeline {
  const data = event.data ?? {};
  const messageId = data.message_id;
  if (typeof messageId !== "string" || !messageId) {
    return state;
  }
  const role = data.role === "reasoning" ? "reasoning" : "assistant";
  const block = data.content;
  const text = extractChunkText(block);
  const turnId = latestOpenTurn(state);
  if (!turnId) {
    return state;
  }
  const entry = state.turns[turnId];
  const existing = entry.live[messageId];
  let live: LiveMessage;
  if (existing) {
    // 重放 / 重复投递的块（重订阅历史重放、补洞与实时重叠）按事件编号跳过，
    // 保证进行中 turn 的流式文本不重不漏（LiveMessage.appliedEventIds 注释）
    if (existing.appliedEventIds[event.event_id]) {
      return state;
    }
    live = {
      ...existing,
      text: existing.text + text,
      appliedEventIds: { ...existing.appliedEventIds, [event.event_id]: true },
    };
  } else {
    live = { messageId, role, text, startedAt: event.ts, appliedEventIds: { [event.event_id]: true } };
  }
  return {
    ...state,
    turns: { ...state.turns, [turnId]: { ...entry, live: { ...entry.live, [messageId]: live } } },
  };
}

/** MCP ContentBlock / 字符串块 → 纯文本（取 text 字段，其他类型忽略）。
 *  兼容两种嵌套形态：{type:"text", text} 与 {type:"content", content:{type:"text", text}}
 *  （zcode 的 tool_call content 用后者包一层）。 */
export function extractChunkText(block: unknown): string {
  if (typeof block === "string") {
    return block;
  }
  if (block && typeof block === "object") {
    const text = (block as Record<string, unknown>).text;
    if (typeof text === "string") {
      return text;
    }
    const inner = (block as Record<string, unknown>).content;
    if (inner !== undefined && inner !== block) {
      return extractChunkText(inner);
    }
  }
  return "";
}

/** 最新的非终态 turn（流式事件 / 人工请求的归属目标）。 */
function latestOpenTurn(state: SessionTimeline): string | null {
  for (let i = state.order.length - 1; i >= 0; i -= 1) {
    const entry = state.turns[state.order[i]];
    if (entry && !isTerminalStatus(entry.turn.status)) {
      return state.order[i];
    }
  }
  return state.order[state.order.length - 1] ?? null;
}

function applyQueueFrame(state: SessionTimeline, frame: QueueFrame): SessionTimeline {
  switch (frame.action) {
    case "enqueue": {
      if (!frame.item) {
        return state;
      }
      if (state.queue.some((item) => item.queue_id === frame.item?.queue_id)) {
        return state;
      }
      return { ...state, queue: [...state.queue, frame.item] };
    }
    case "prefer": {
      if (!frame.queue_id) {
        return state;
      }
      return {
        ...state,
        queue: state.queue.map((item) => ({ ...item, preferred: item.queue_id === frame.queue_id })),
      };
    }
    case "dequeue":
    case "withdraw": {
      if (!frame.queue_id) {
        return state;
      }
      return { ...state, queue: state.queue.filter((item) => item.queue_id !== frame.queue_id) };
    }
  }
}

// ---------- REST 补齐（store 调用） ----------

/** 整批替换某 turn 的 jobs（历史拉取）。 */
export function setJobs(state: SessionTimeline, turnId: string, jobs: Job[]): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry) {
    return state;
  }
  const sorted = [...jobs].sort(compareJobs);
  return { ...state, turns: { ...state.turns, [turnId]: { ...entry, jobs: sorted } } };
}

/** 整批替换某 turn 的工具调用快照（历史拉取，含首见顺序）。 */
export function setToolCalls(state: SessionTimeline, turnId: string, toolCalls: ToolCall[]): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry) {
    return state;
  }
  return { ...state, turns: { ...state.turns, [turnId]: { ...entry, toolCalls } } };
}

/** 写入产物（终态后拉取）。 */
export function setArtifacts(state: SessionTimeline, turnId: string, artifacts: Artifact[]): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry) {
    return state;
  }
  return { ...state, turns: { ...state.turns, [turnId]: { ...entry, artifacts } } };
}

/** 写入转移评估（step job 终态后拉取）。 */
export function setTransitions(state: SessionTimeline, turnId: string, transitions: TransitionRecord[]): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry) {
    return state;
  }
  return { ...state, turns: { ...state.turns, [turnId]: { ...entry, transitions } } };
}

/** 整批替换队列快照（重连重建）。 */
export function setQueue(state: SessionTimeline, items: QueueItem[]): SessionTimeline {
  return { ...state, queue: [...items] };
}

/** 切换 turn 折叠态。 */
export function toggleCollapsed(state: SessionTimeline, turnId: string): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry) {
    return state;
  }
  return { ...state, turns: { ...state.turns, [turnId]: { ...entry, collapsed: !entry.collapsed } } };
}

/** 直接覆盖 turn（fixture 种子 / 测试构造）。 */
export function seedTurn(state: SessionTimeline, timeline: TurnTimeline): SessionTimeline {
  return upsertTurnFull(state, timeline);
}

function upsertTurnFull(state: SessionTimeline, timeline: TurnTimeline): SessionTimeline {
  const exists = Boolean(state.turns[timeline.turn.turn_id]);
  const turns = { ...state.turns, [timeline.turn.turn_id]: timeline };
  const order = exists
    ? state.order
    : [...state.order, timeline.turn.turn_id].sort((a, b) => {
        const ta = turns[a].turn.created_at;
        const tb = turns[b].turn.created_at;
        return ta === tb ? (a < b ? -1 : 1) : ta < tb ? -1 : 1;
      });
  return { ...state, turns, order };
}

// ---------- 派生：STEP n/m ----------

/**
 * STEP n/m（api.md §4.2b）：
 * m = turn.steps_total；n = kind='step' 的 job 按 step_id 去重计数
 * （formatter 不算独立步骤；同一步骤多次迭代只计 1）。
 */
export function stepProgress(turn: Turn, jobs: Job[]): { n: number; m: number } {
  const seen = new Set<string>();
  for (const job of jobs) {
    if (job.kind === "step" && job.step_id) {
      seen.add(job.step_id);
    }
  }
  return { n: seen.size, m: Math.max(turn.steps_total, 1) };
}

// ---------- 派生：平铺渲染条目 ----------

/** 归属到 job 卡片内的消息（thinking 取 reasoning 的闭合或流式消息）。 */
export interface JobMessages {
  /**
   * thinking 分条列表（reasoning 角色，按 started_at 排序）。一个 job 内可以有
   * 多段 reasoning（provider 每段独立 message_id 分条输出，Issue #53），每段各占
   * 一条：流式分段追加自己的新条，闭合消息只替换自己 message_id 对应的条，
   * 不再挤同一个槽位互相覆盖。
   */
  thinking: ThinkingRender[];
  /** assistant 正文（闭合 + 流式） */
  assistant: MsgRender[];
}

export interface ThinkingRender {
  /** 消息 id（渲染 key；同一 id 的闭合帧只替换自己的条） */
  messageId: string;
  text: string;
  /** 时长秒（闭合消息按 started→ended；流式按首块→now） */
  durationSec: number | null;
  live: boolean;
}

export interface MsgRender {
  text: string;
  live: boolean;
}

export interface VerdictRender {
  /** 命中规则下标（无命中为 null） */
  matched: number | null;
  /** 命中规则的 when / to（detail.rules[matched]）；无 detail 时为 null */
  rule: { when: string; to: string } | null;
  nextStepId: string | null;
}

/** 一个 step job 的完整渲染块（卡片 + 归属消息 + VERDICT）。 */
export interface JobItem {
  kind: "job";
  job: Job;
  /** JOBS 面板与卡片头的序号（seq 升序 1 起） */
  ordinal: number;
  messages: JobMessages;
  verdicts: VerdictRender[];
}

export interface FormatterItem {
  kind: "formatter";
  job: Job;
  ordinal: number;
}

export interface ToolItem {
  kind: "tool";
  tool: ToolCall;
}

export interface ArtifactItem {
  kind: "artifact";
  artifact: Artifact;
}

export interface UserItem {
  kind: "user";
  message: MessageItem;
}

export interface FinalResponseItem {
  kind: "final";
  turn: Turn;
  artifacts: Artifact[];
}

export interface TurnFailedItem {
  kind: "turnError";
  turn: Turn;
}

/** turn 内按序平铺的一等条目（design-spec §一.3：同级平铺，禁止套分组容器）。 */
export type TimelineItem =
  | UserItem
  | JobItem
  | FormatterItem
  | ToolItem
  | ArtifactItem
  | FinalResponseItem
  | TurnFailedItem;

/** 条目排序键：各数据形态的时间戳统一比较。 */
function timeKey(iso: string | null | undefined): string {
  return iso ?? "9999";
}

/**
 * 装配一个 turn 的平铺条目（纯函数）：
 * - user 消息（origin=podium）平铺在最前按时间；
 * - step job → 卡片块（归属消息、VERDICT 吃进块内）；
 * - formatter job → ⌞ 行；tool_call → 工具行；artifact → 产物行；
 *   三者按时间混排（同刻按 kind 稳定序）；
 * - completed 且 response 非空 → FINAL RESPONSE 块；failed → TURN FAILED 块。
 */
export function buildItems(entry: TurnTimeline): TimelineItem[] {
  const items: { key: string; order: number; item: TimelineItem }[] = [];
  let order = 0;

  for (const message of entry.messages) {
    if (message.role === "user" && message.origin === "podium") {
      items.push({ key: timeKey(message.started_at), order: order += 1, item: { kind: "user", message } });
    }
  }

  const ordinals = new Map<string, number>();
  entry.jobs.forEach((job, index) => ordinals.set(job.job_id, index + 1));

  // step job 卡片 + 归属消息 + VERDICT
  const stepJobs = entry.jobs.filter((job) => job.kind === "step");
  const formatters = entry.jobs.filter((job) => job.kind !== "step");
  const messagesByJob = attributeMessages(entry, stepJobs);

  for (const job of stepJobs) {
    const attributed = messagesByJob.get(job.job_id) ?? { thinking: [], assistant: [] };
    const verdicts = (entry.transitions ?? [])
      .filter((record) => record.from_job_id === job.job_id)
      .map(verdictRender);
    const hasContent =
      attributed.thinking.length > 0 || attributed.assistant.length > 0 || verdicts.length > 0;
    // 没有任何归属内容且无 VERDICT 的已完成 step job 不渲染空卡
    //（真实数据里完成的 step 必有输出消息；设计稿 S2 只画有内容的卡）
    if (!hasContent && isJobTerminal(job.status)) {
      continue;
    }
    items.push({
      key: timeKey(job.started_at ?? job.created_at),
      order: order += 1,
      item: { kind: "job", job, ordinal: ordinals.get(job.job_id) ?? 0, messages: attributed, verdicts },
    });
  }

  for (const job of formatters) {
    items.push({
      key: timeKey(job.started_at ?? job.created_at),
      order: order += 1,
      item: { kind: "formatter", job, ordinal: ordinals.get(job.job_id) ?? 0 },
    });
  }

  for (const tool of entry.toolCalls) {
    items.push({
      key: timeKey(tool.started_at),
      order: order += 1,
      item: { kind: "tool", tool },
    });
  }

  for (const artifact of entry.artifacts ?? []) {
    // 尚无内容的产物（pending）不在时间线占行，只在右栏 ARTIFACTS 呈现
    //（S2 系列定稿图形态：时间线只画有内容的产物行）
    if (!artifact.content) {
      continue;
    }
    items.push({
      key: timeKey(artifact.created_at),
      order: order += 1,
      item: { kind: "artifact", artifact },
    });
  }

  items.sort((a, b) => (a.key === b.key ? a.order - b.order : a.key < b.key ? -1 : 1));

  const result = items.map((entryItem) => entryItem.item);
  if (entry.turn.status === "completed" && entry.turn.response) {
    result.push({
      kind: "final",
      turn: entry.turn,
      artifacts: (entry.artifacts ?? []).filter((artifact) => artifact.formatted),
    });
  }
  if (entry.turn.status === "failed" || entry.turn.status === "error") {
    result.push({ kind: "turnError", turn: entry.turn });
  }
  return result;
}

/** 消息 → step job 归属：消息 started_at 落在 job [started, finished] 内；否则归入开始前最近的 job。 */
function attributeMessages(entry: TurnTimeline, stepJobs: Job[]): Map<string, JobMessages> {
  const result = new Map<string, JobMessages>();
  if (stepJobs.length === 0) {
    return result;
  }
  const candidates = entry.messages.filter(
    (message) => message.role === "reasoning" || message.role === "assistant",
  );
  const liveList = Object.values(entry.live);

  interface Acc {
    /** thinking 按 message_id 分条（同 id 覆盖自己的条），最终按 started_at 排序输出 */
    thinking: Map<string, { startedAt: string; render: ThinkingRender }>;
    assistant: MsgRender[];
  }
  const accs = new Map<string, Acc>();
  const acc = (jobId: string): Acc => {
    if (!accs.has(jobId)) {
      accs.set(jobId, { thinking: new Map(), assistant: [] });
    }
    return accs.get(jobId) as Acc;
  };

  for (const message of candidates) {
    const job = findOwningJob(message.started_at, stepJobs);
    if (!job) {
      continue;
    }
    if (message.role === "reasoning") {
      // 闭合消息只写自己 message_id 对应的分条（Issue #53：不再覆盖别的分段）
      acc(job.job_id).thinking.set(message.message_id, {
        startedAt: message.started_at,
        render: {
          messageId: message.message_id,
          text: message.text,
          durationSec: durationSeconds(message.started_at, message.ended_at),
          live: message.ended_at === null,
        },
      });
    } else {
      acc(job.job_id).assistant.push({ text: message.text, live: message.ended_at === null });
    }
  }
  for (const live of liveList) {
    const job = findOwningJob(live.startedAt, stepJobs);
    if (!job) {
      continue;
    }
    if (live.role === "reasoning") {
      // 流式分段独占自己的 message_id 分条：有同 id 的条就更新自己，没有就追加新条
      acc(job.job_id).thinking.set(live.messageId, {
        startedAt: live.startedAt,
        render: { messageId: live.messageId, text: live.text, durationSec: null, live: true },
      });
    } else {
      acc(job.job_id).assistant.push({ text: live.text, live: true });
    }
  }
  for (const [jobId, item] of accs) {
    const thinking = [...item.thinking.values()]
      .sort((a, b) =>
        a.startedAt === b.startedAt
          ? a.render.messageId < b.render.messageId ? -1 : 1
          : a.startedAt < b.startedAt ? -1 : 1,
      )
      .map((slot) => slot.render);
    result.set(jobId, { thinking, assistant: item.assistant });
  }
  return result;
}

function findOwningJob(startedAt: string, stepJobs: Job[]): Job | null {
  let owner: Job | null = null;
  for (const job of stepJobs) {
    const start = job.started_at ?? job.created_at;
    const end = job.finished_at ?? "9999";
    if (start <= startedAt && startedAt <= end) {
      owner = job;
    } else if (start <= startedAt && !job.finished_at) {
      // 未闭合 job（等待中）：消息落在其开始之后即归属
      if (!owner || timeKey(start) > timeKey(owner.started_at ?? owner.created_at)) {
        owner = job;
      }
    }
  }
  if (owner) {
    return owner;
  }
  // 回落：开始前最近的一个
  for (const job of stepJobs) {
    const start = job.started_at ?? job.created_at;
    if (start <= startedAt && (!owner || timeKey(start) > timeKey(owner.started_at ?? owner.created_at))) {
      owner = job;
    }
  }
  return owner;
}

function durationSeconds(startedAt: string, endedAt: string | null): number | null {
  if (!endedAt) {
    return null;
  }
  const ms = new Date(endedAt).getTime() - new Date(startedAt).getTime();
  return ms >= 0 ? ms / 1000 : null;
}

function verdictRender(record: TransitionRecord): VerdictRender {
  const detail = record.detail as { rules?: { index: number; when?: unknown; to?: unknown }[] } | null;
  const rule =
    record.matched !== null && detail?.rules
      ? (detail.rules.find((item) => item.index === record.matched) ?? null)
      : null;
  return {
    matched: record.matched,
    rule: rule ? { when: formatRuleSide(rule.when), to: formatRuleSide(rule.to) } : null,
    nextStepId: record.next_step_id,
  };
}

/** 转移条件/去向的展示序列化：对象形态 {status: completed} → "status=completed"
    （多键 AND 用空格连接）；字符串/null 原样。 */
function formatRuleSide(value: unknown): string {
  if (value === null || value === undefined) {
    return "∅";
  }
  if (typeof value === "string") {
    return value;
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>)
      .map(([key, item]) => {
        if (item !== null && typeof item === "object") {
          const inner = Object.entries(item as Record<string, unknown>)
            .map(([k2, v2]) => `${k2}=${String(v2)}`)
            .join(" ");
          return `${key}{${inner}}`;
        }
        return `${key}=${String(item)}`;
      })
      .join(" ");
    return entries || "∅";
  }
  return String(value);
}

// ---------- 派生：折叠行 ----------

/** 折叠行（S2.5）：TURN #n · status · jobs 数 · duration · prompt_summary。 */
export interface FoldInfo {
  /** 序号（时间线内 1 起） */
  index: number;
  status: string;
  jobCount: number;
  /** duration_ms → "42.1s"；无数据为 null */
  durationText: string | null;
  promptSummary: string | null;
}

export function foldInfo(entry: TurnTimeline, index: number): FoldInfo {
  return {
    index,
    status: entry.turn.status,
    jobCount: entry.jobs.length,
    durationText: entry.turn.duration_ms != null ? `${(entry.turn.duration_ms / 1000).toFixed(1)}s` : null,
    promptSummary: entry.turn.prompt_summary,
  };
}

// ---------- 派生：FILES 行 ----------

/** FILES 页签一行：turn 内改动过的文件（tool_call targets）。 */
export interface FileRow {
  path: string;
  /** 归属 job 的序号（JOBS 面板 ordinal，1 起；无法归属为 null） */
  jobOrdinal: number | null;
  /** 增删行数（可从 tool content 推导时才有） */
  added: number | null;
  removed: number | null;
  /** 根外路径：置灰不可点（api.md §13.4） */
  outsideRoot: boolean;
}

/** file 类动作集合（FILES 行 / 文件查看入口共用同一口径） */
export const FILE_ACTIONS = new Set(["write_file", "edit_file", "delete_file", "move_file"]);

/**
 * FILES 行计算：取 turn 内 file 类 tool_call 的 targets（绝对路径），
 * 相对 turn.workdir 展示；根外置灰。增删行数从 content 文本尽力推导
 * （write = 行数/删 0；edit 含统一 diff 时数 +/- 行），推导不出为 null。
 */
/** 单 turn 的 FILES 行（右栏旧口径，保留给单元测试与单 turn 场景）。 */
export function fileRows(entry: TurnTimeline): FileRow[] {
  const rows: FileRow[] = [];
  const ordinals = new Map<string, number>();
  entry.jobs.forEach((job, index) => ordinals.set(job.job_id, index + 1));
  const workdir = entry.turn.workdir;
  const stepJobs = entry.jobs.filter((job) => job.kind === "step");

  for (const tool of entry.toolCalls) {
    if (!FILE_ACTIONS.has(tool.action)) {
      continue;
    }
    const targets = Array.isArray(tool.targets) ? tool.targets.filter((t): t is string => typeof t === "string") : [];
    // job 归属：工具调用时间落在哪个 step job 窗内（FILES 行的 #n 注记）
    const owner = tool.started_at ? findOwningJob(tool.started_at, stepJobs) : null;
    for (const target of targets) {
      // 工作目录本身不是改动文件（Issue #40：shell 工具会把当前目录报成路径），跳过
      if (target === workdir || target === workdir.replace(/\/+$/, "")) {
        continue;
      }
      const { display, outsideRoot } = relativizePath(target, workdir);
      const stats = diffStats(tool);
      rows.push({
        path: display,
        jobOrdinal: owner ? (ordinals.get(owner.job_id) ?? null) : null,
        added: stats.added,
        removed: stats.removed,
        outsideRoot,
      });
    }
  }
  return rows;
}

/**
 * 会话级 FILES 行（Files 页签定稿口径）：整个 chat session 的 files 变更汇总，
 * 不按 turn 归属。同一文件多次改动合并为一行（added / removed 累加，
 * 任一为 null 时回退为已知值），job 序号按 turn 顺序连续编号（会话级 #n）。
 */
export function sessionFileRows(timeline: SessionTimeline): FileRow[] {
  const merged = new Map<string, FileRow>();
  let ordinalOffset = 0;
  for (const turnId of timeline.order) {
    const entry = timeline.turns[turnId];
    if (!entry) {
      continue;
    }
    for (const row of fileRows(entry)) {
      const globalOrdinal = row.jobOrdinal !== null ? ordinalOffset + row.jobOrdinal : null;
      const existing = merged.get(row.path);
      if (!existing) {
        merged.set(row.path, { ...row, jobOrdinal: globalOrdinal });
        continue;
      }
      existing.added = existing.added !== null && row.added !== null ? existing.added + row.added : (existing.added ?? row.added);
      existing.removed = existing.removed !== null && row.removed !== null ? existing.removed + row.removed : (existing.removed ?? row.removed);
      existing.jobOrdinal = globalOrdinal ?? existing.jobOrdinal;
      existing.outsideRoot = existing.outsideRoot || row.outsideRoot;
    }
    ordinalOffset += entry.jobs.length;
  }
  return [...merged.values()];
}

/** 绝对路径 → 相对 workdir 展示；根外原样返回并标记。 */
export function relativizePath(
  absolutePath: string,
  workdir: string,
): { display: string; outsideRoot: boolean } {
  const normalized = workdir.replace(/\/+$/, "");
  if (normalized && (absolutePath === normalized || absolutePath.startsWith(`${normalized}/`))) {
    const relative = absolutePath === normalized ? "" : absolutePath.slice(normalized.length + 1);
    return { display: relative || absolutePath, outsideRoot: false };
  }
  return { display: absolutePath, outsideRoot: true };
}

/** 从 tool content / raw 尽力推导增删行数。 */
function diffStats(tool: ToolCall): { added: number | null; removed: number | null } {
  const contentText = extractContentText(tool.content);
  if (tool.action === "write_file") {
    if (!contentText) {
      return { added: null, removed: null };
    }
    const lines = contentText.split("\n").length;
    return { added: lines, removed: 0 };
  }
  if (tool.action === "edit_file" && contentText) {
    let added = 0;
    let removed = 0;
    for (const line of contentText.split("\n")) {
      if (line.startsWith("+") && !line.startsWith("+++")) {
        added += 1;
      } else if (line.startsWith("-") && !line.startsWith("---")) {
        removed += 1;
      }
    }
    if (added > 0 || removed > 0) {
      return { added, removed };
    }
  }
  return { added: null, removed: null };
}

/** tool content（MCP 块 / 字符串 / 块数组）→ 纯文本。 */
export function extractContentText(content: unknown): string {
  if (typeof content === "string") {
    return content;
  }
  if (Array.isArray(content)) {
    return content.map(extractChunkText).join("");
  }
  return extractChunkText(content);
}

// ---------- 派生：Export Transcript ----------

/**
 * Export Transcript（navigation.md「S2 会话头」：纯前端由已加载消息本地生成
 * markdown，服务端没有这个接口）。没有数据就不放这一栏。
 */
export function buildTranscript(title: string, timeline: SessionTimeline): string {
  const lines: string[] = [`# ${title || "(untitled)"}`, ""];
  timeline.order.forEach((turnId, index) => {
    const entry = timeline.turns[turnId];
    if (!entry) {
      return;
    }
    const info = foldInfo(entry, index + 1);
    const parts = [`TURN #${info.index}`, info.status];
    if (info.durationText) {
      parts.push(info.durationText);
    }
    lines.push(`## ${parts.join(" · ")}`);
    if (info.promptSummary) {
      lines.push(`> ${info.promptSummary}`);
    }
    lines.push("");
    for (const item of buildItems(entry)) {
      appendItem(lines, item);
    }
    lines.push("");
  });
  return lines.join("\n").trimEnd() + "\n";
}

function appendItem(lines: string[], item: TimelineItem): void {
  switch (item.kind) {
    case "user": {
      lines.push(item.message.text, "");
      break;
    }
    case "job": {
      const job = item.job;
      const status = job.status + (job.duration_ms != null ? ` · ${(job.duration_ms / 1000).toFixed(1)}s` : "");
      lines.push(`### job #${item.ordinal} ${job.step_id ?? job.job_id} (${job.kind}) — ${status}`, "");
      if (job.error_message) {
        lines.push(`> ${job.error_message}`);
        lines.push("");
      }
      for (const thinking of item.messages.thinking) {
        const suffix = thinking.durationSec != null ? ` (${thinking.durationSec.toFixed(1)}s)` : "";
        lines.push(`**thinking${suffix}**`, "");
        for (const text of thinking.text.split("\n")) {
          lines.push(`> ${text}`);
        }
        lines.push("");
      }
      for (const msg of item.messages.assistant) {
        lines.push(msg.text, "");
      }
      for (const verdict of item.verdicts) {
        const label =
          verdict.matched !== null && verdict.rule
            ? `${verdict.rule.when} ⇒ ${verdict.rule.to}`
            : "no rule matched";
        lines.push(`**VERDICT**: ${label}`, "");
      }
      break;
    }
    case "formatter": {
      const job = item.job;
      const status = job.status + (job.duration_ms != null ? ` · ${(job.duration_ms / 1000).toFixed(1)}s` : "");
      lines.push(`- formatter #${item.ordinal} ${job.step_id ?? job.job_id} — ${status}`);
      break;
    }
    case "tool": {
      const tool = item.tool;
      const target = Array.isArray(tool.targets) && tool.targets.length > 0 ? ` ${String(tool.targets[0])}` : "";
      const status = tool.status + (tool.ended_at && tool.started_at
        ? ` · ${((new Date(tool.ended_at).getTime() - new Date(tool.started_at).getTime()) / 1000).toFixed(1)}s`
        : "");
      lines.push(`- ${tool.action}${target} — ${status}`);
      break;
    }
    case "artifact": {
      lines.push(`- artifact ${item.artifact.name} (${item.artifact.update_mode})`);
      break;
    }
    case "final": {
      lines.push("**FINAL RESPONSE**", "", item.turn.response ?? "", "");
      break;
    }
    case "turnError": {
      const turn = item.turn;
      lines.push(`**TURN FAILED** · error_code = ${turn.error_code ?? "unknown"}`, "");
      if (turn.error_message) {
        lines.push(turn.error_message, "");
      }
      break;
    }
  }
}
