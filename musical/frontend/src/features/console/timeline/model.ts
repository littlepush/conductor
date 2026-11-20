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

import { isTerminalTurnStatus } from "../../../lib/api/turns";
import type {
  Artifact,
  Job,
  MessageItem,
  QueueItem,
  ToolCall,
  TransitionRecord,
  Turn,
  WaitingRequest,
} from "../../../lib/api/types";
import type { BatonEvent, ClientFrame, QueueFrame } from "../../../lib/ws/frames";
import type { MessageChunkIdentity } from "../../../lib/api/turns";

/** turn 终态判定（podium 状态机口径）：唯一实现在 lib/api/turns.ts，这里转发
    导出保持既有 import 路径不变（Composer / store 都从 model 取）。 */
export function isTerminalStatus(status: string): boolean {
  return isTerminalTurnStatus(status);
}

/** 流式聚合中的消息（message_chunk 事件累积，闭合后被 message 帧取代）。 */
export interface LiveMessage {
  messageId: string;
  role: "assistant" | "reasoning";
  /** 归属子代理（取首块事件信封的 subagent；聚合键的一部分，见 liveKey） */
  subagent: string | null;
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

/** One retained output block used by the Visual mode animation and surface. */
export interface VisualChunk {
  eventId: string;
  messageId: string;
  jobId: string | null;
  role: "assistant" | "reasoning";
  subagent: string | null;
  blockIndex: number | null;
  text: string;
  ts: string;
  /** True only when the chunk arrived from the active connection, never from history replay. */
  live?: boolean;
}

/**
 * 流式聚合键（message_id, role, subagent）三元组，与服务端协议 §5.5 的聚合键
 * 逐字段一致（Issue #51-G2）：opencode 的子代理输出与主流程交错到达，只按
 * message_id 聚合会让交错的子代理文本串进主 agent 的流式条目。
 */
export function liveKey(messageId: string, role: string, subagent: string | null): string {
  return `${messageId}\u0000${role}\u0000${subagent ?? ""}`;
}

/** usage 事件的一个采样点（baton 协议 §5.2：used = 模型响应完成时的会话上下文
 * 累计 token，size = 上下文窗口大小，cost 按 provider 可缺）。zcode 同一次上报
 * 会连发两条（一条 size=0、一条带窗口大小，used 相同），消费方按 used 变化合并
 * （toolUsageFor）。数组保持到达序（REST 重放 seq 升序、实时流按上报序），
 * 配对函数内部按 ts 排序。 */
export interface TurnUsagePoint {
  eventId: string;
  ts: string;
  used: number;
  size: number | null;
  cost: { amount: number; currency: string } | null;
}

/** 代理提问记录（human_request 事件登记的完整原文，提问记录行的数据源）。 */
export interface HumanRequestRecord {
  requestId: string;
  kind: string;
  title: string;
  description: string;
  options: string[];
  /** 事件时间（提问记录行的排序键） */
  ts: string;
  /** 发起提问的子代理（null = 主 agent） */
  subagent: string | null;
  /** Job that issued the request; null only for history from an older server. */
  jobId: string | null;
  /** agent 自行结束该请求的时间（human_request_closed 事件登记；null = 未发生）。
   *  部分 agent 对提问有内置计时器（如旧版 zcode 300 秒自动作答并继续执行），
   *  此时的结局是「agent 已自行继续」而不是「已回答」——答案没有送达。 */
  closedAt: string | null;
}

/** 一个 turn 的时间线状态（按 turn_id upsert）。 */
export interface TurnTimeline {
  turn: Turn;
  /** seq 升序（seq 为空时按 created_at 稳定排序） */
  jobs: Job[];
  /** Latest live update order for each job. */
  liveJobUpdateOrders?: Record<string, number>;
  /** Latest live update order for a job that was or is waiting for a human. */
  liveWaitJobUpdateOrder?: number;
  /** Start order of the latest complete job snapshot request. */
  jobSnapshotStartedOrder?: number;
  /** id 升序 */
  messages: MessageItem[];
  /** tool_call 事件累积的全量快照（首见顺序） */
  toolCalls: ToolCall[];
  /** message_chunk 累积的未闭合消息（键 = liveKey 三元组） */
  live: Record<string, LiveMessage>;
  /** Retained message chunks in arrival order, capped for bounded rendering. */
  visualChunks?: VisualChunk[];
  /** Message identities that have received at least one real chunk, retained beyond the render cap. */
  visualChunkHistory?: Record<string, true>;
  /** Completed Visual records delivered by the active connection, keyed by record identifier. */
  liveRecordIds?: Record<string, true>;
  /** human_request 事件的 request_id（横幅头部展示；declared 等待为 null） */
  humanRequestId: string | null;
  /** 代理提问记录（human_request 事件登记；历史 turn 由 REST events 重放补齐） */
  humanRequests: HumanRequestRecord[];
  /** usage 事件采样点（到达序；工具行 tooltip 的 token 口径数据源，见 toolUsageFor） */
  usage: TurnUsagePoint[];
  /** REST 补齐：产物（null = 尚未拉取） */
  artifacts: Artifact[] | null;
  /** REST 补齐：转移评估（null = 尚未拉取） */
  transitions: TransitionRecord[] | null;
  /** 折叠态（S2.5 折叠行；全部 turn 默认展开，仅用户点行头手动折叠） */
  collapsed: boolean;
}

export function visualChunkHistoryKey(
  messageId: string,
  role: "assistant" | "reasoning",
  subagent: string | null,
  jobId: string | null,
): string {
  return JSON.stringify([messageId, role, subagent, jobId]);
}

/** 最新非终态 turn（时间线底部横幅与主输入区接管共用的入口口径；终态清单
 *  与 Timeline 横幅推导保持一致：incomplete 不算终态——重启恢复后的等待
 *  turn 行保持 running / waiting_human，恢复不出横幅）。 */
export function latestActiveTurn(
  timeline: SessionTimeline | undefined,
): TurnTimeline | null {
  if (!timeline) {
    return null;
  }
  for (let i = timeline.order.length - 1; i >= 0; i -= 1) {
    const entry = timeline.turns[timeline.order[i]];
    if (entry && !["completed", "failed", "cancelled"].includes(entry.turn.status)) {
      return entry;
    }
  }
  return null;
}

/** declared 等待（模板声明的人工步骤）的应答视图（Issue #204）：
 *  Timeline 横幅与 Composer 主输入区接管共用同一推导——最新非终态 turn 里
 *  第一个 status=waiting_human 的 job，wait_kind 非 agent_question（老数据
 *  NULL 按服务端口径视为 declared）。form 按请求原文的 options 有无分流：
 *  verdict（enum 步骤：横幅内点选项即提交 {verdict}，主输入区不接管）/
 *  input（默认步骤：主输入区接管多行输入、提交 {text}，横幅只读）。
 *  老服务端缺请求原文（request=null）按 input 形态处理。 */
export interface DeclaredWaitView {
  turnId: string;
  jobId: string;
  stepId: string | null;
  /** human_request 事件的 request_id（declared 等待无 baton 请求，为 null） */
  requestId: string | null;
  /** 等待请求原文（老服务端可能不填） */
  request: WaitingRequest | null;
  form: "verdict" | "input";
}

export function declaredWaitView(timeline: SessionTimeline | undefined): DeclaredWaitView | null {
  const entry = latestActiveTurn(timeline);
  if (!entry) {
    return null;
  }
  const job = entry.jobs.find((item) => item.status === "waiting_human") ?? null;
  if (!job) {
    return null;
  }
  const waitKind = job.wait_kind ?? entry.turn.wait_kind ?? null;
  if (waitKind === "agent_question") {
    return null;
  }
  const request = job.waiting_request ?? entry.turn.waiting_request ?? null;
  return {
    turnId: entry.turn.turn_id,
    jobId: job.job_id,
    stepId: job.step_id,
    requestId: entry.humanRequestId,
    request,
    form: request !== null && request.options.length > 0 ? "verdict" : "input",
  };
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

/** 工具调用终态集合（与 podium 旧结算口径一致：completed / failed / cancelled）。 */
const TOOL_TERMINAL = new Set(["completed", "failed", "cancelled"]);

export function isToolTerminal(status: string): boolean {
  return TOOL_TERMINAL.has(status);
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
export function applyFrame(
  state: SessionTimeline,
  frame: ClientFrame,
  options: { live?: boolean; waitObservationOrder?: number } = {},
): SessionTimeline {
  let next: SessionTimeline;
  switch (frame.frame) {
    case "turn":
      next = upsertTurn(state, frame.turn);
      break;
    case "job":
      next = upsertJob(state, frame.job, options.waitObservationOrder);
      break;
    case "message":
      next = upsertMessage(state, frame.message);
      break;
    case "event":
      next = applyEvent(state, frame.event, frame.turn_id, frame.job_id, options.live === true);
      break;
    case "chunk_history":
      next = applyChunkHistory(state, frame.turn_id, frame.identities);
      break;
    case "queue":
      next = applyQueueFrame(state, frame);
      break;
    case "session_title":
      // 会话元数据帧：不进时间线（标题缓存的即时补丁在页面层做）
      return state;
  }
  if (options.live !== true || next === state) {
    return next;
  }
  return markLiveCompletedRecords(next, frame);
}

function addLiveRecordIds(
  state: SessionTimeline,
  turnId: string,
  recordIds: string[],
): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry || recordIds.length === 0) return state;
  const liveRecordIds = { ...(entry.liveRecordIds ?? {}) };
  let changed = false;
  for (const recordId of recordIds) {
    if (!liveRecordIds[recordId]) {
      liveRecordIds[recordId] = true;
      changed = true;
    }
  }
  return changed
    ? { ...state, turns: { ...state.turns, [turnId]: { ...entry, liveRecordIds } } }
    : state;
}

function markLiveCompletedRecords(state: SessionTimeline, frame: ClientFrame): SessionTimeline {
  if (frame.frame === "message") {
    const recordIds = [`message-${frame.message.id}`];
    if (frame.message.request_id) {
      recordIds.push(`human-${frame.message.turn_id}-${frame.message.request_id}`);
    }
    return addLiveRecordIds(state, frame.message.turn_id, recordIds);
  }
  if (frame.frame === "event") {
    const tool = toolCallFromEvent(frame.event);
    if (tool && isToolTerminal(tool.status)) {
      return addLiveRecordIds(state, frame.turn_id, [`tool-${tool.tool_call_id}`]);
    }
    if (frame.event.event === "human_request_closed") {
      const requestId = frame.event.data?.request_id;
      if (typeof requestId === "string" && requestId) {
        return addLiveRecordIds(state, frame.turn_id, [`human-${frame.turn_id}-${requestId}`]);
      }
    }
    return state;
  }
  if (frame.frame === "turn" && isTerminalStatus(frame.turn.status)) {
    const entry = state.turns[frame.turn.turn_id];
    if (!entry) return state;
    return addLiveRecordIds(state, frame.turn.turn_id, [
      ...(frame.turn.response ? [`final-${frame.turn.turn_id}`] : []),
      ...entry.toolCalls
        .filter((tool) => isToolTerminal(tool.status))
        .map((tool) => `tool-${tool.tool_call_id}`),
      ...entry.humanRequests.map((request) => `human-${frame.turn.turn_id}-${request.requestId}`),
    ]);
  }
  return state;
}

function applyChunkHistory(
  state: SessionTimeline,
  turnId: string,
  identities: MessageChunkIdentity[],
): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry || identities.length === 0) return state;
  const visualChunkHistory = { ...(entry.visualChunkHistory ?? {}) };
  for (const identity of identities) {
    visualChunkHistory[
      visualChunkHistoryKey(
        identity.message_id,
        identity.role,
        identity.subagent,
        identity.job_id,
      )
    ] = true;
    visualChunkHistory[
      visualChunkHistoryKey(identity.message_id, identity.role, identity.subagent, null)
    ] = true;
  }
  return {
    ...state,
    turns: { ...state.turns, [turnId]: { ...entry, visualChunkHistory } },
  };
}

function upsertTurn(state: SessionTimeline, raw: Turn): SessionTimeline {
  const existing = state.turns[raw.turn_id];
  // Turn list rows and WS turn frames are serialized straight from the turns
  // table, which has no wait_kind / waiting_request columns: the payload
  // omits both keys and they read as undefined at runtime (only the turn
  // detail endpoint fills them, and the timeline never calls it). Fold
  // undefined to null here so render logic never reads a property on
  // undefined (Issue #233: waiting_request.request_id crashed the page).
  const turn: Turn = {
    ...raw,
    wait_kind: raw.wait_kind ?? null,
    waiting_request: raw.waiting_request ?? null,
  };
  const entry: TurnTimeline = existing
    ? { ...existing, turn }
    : {
        turn,
        jobs: [],
        messages: [],
        toolCalls: [],
        live: {},
        visualChunks: [],
        humanRequestId: null,
        humanRequests: [],
        usage: [],
        artifacts: null,
        transitions: null,
        collapsed: false,
      };
  // 工具调用收尾结算（2026-11-03 事件模型定稿：服务端 tool_calls 表已随聚合
  // 端点删除，未达终态的快照由客户端在 turn 终态帧到达时结算，避免渲染出
  // 永远的"进行中"标记——进程被杀 / 服务重启时没有 tool_call 终态事件可依）
  if (isTerminalStatus(turn.status) && entry.toolCalls.some((item) => !isToolTerminal(item.status))) {
    const endedAt = turn.finished_at ?? null;
    entry.toolCalls = entry.toolCalls.map((item) =>
      isToolTerminal(item.status)
        ? item
        : { ...item, status: "cancelled", ended_at: item.ended_at ?? endedAt },
    );
  }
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

function upsertJob(
  state: SessionTimeline,
  job: Job,
  waitObservationOrder?: number,
): SessionTimeline {
  const turnEntry = state.turns[job.turn_id];
  if (!turnEntry) {
    return state;
  }
  const index = turnEntry.jobs.findIndex((item) => item.job_id === job.job_id);
  const previous = index >= 0 ? turnEntry.jobs[index] : null;
  const jobs = index >= 0 ? turnEntry.jobs.map((item) => (item.job_id === job.job_id ? job : item)) : [...turnEntry.jobs, job];
  jobs.sort(compareJobs);
  const liveJobUpdateOrders = waitObservationOrder === undefined
    ? turnEntry.liveJobUpdateOrders
    : { ...turnEntry.liveJobUpdateOrders, [job.job_id]: waitObservationOrder };
  const updatesWaitJob = previous?.status === "waiting_human" || job.status === "waiting_human";
  const liveWaitJobUpdateOrder = updatesWaitJob && waitObservationOrder !== undefined
    ? waitObservationOrder
    : turnEntry.liveWaitJobUpdateOrder;
  return syncTurnWaitMirror({
    ...state,
    turns: {
      ...state.turns,
      [job.turn_id]: {
        ...turnEntry,
        jobs,
        liveJobUpdateOrders,
        liveWaitJobUpdateOrder,
      },
    },
  }, job.turn_id);
}

/** turn 级 wait_kind / waiting_request 是「当前等待 job」的镜像（服务端
    get_turn 同口径：读 waiting_human 状态的 job 合成）。job 帧到达后按
    jobs 重推一次——否则人工应答后 turn 上留着旧镜像，横幅的显隐第二
    数据源不消失（2026-11-04 用户反馈）。 */
function syncTurnWaitMirror(state: SessionTimeline, turnId: string): SessionTimeline {
  const turnEntry = state.turns[turnId];
  if (!turnEntry) {
    return state;
  }
  const waiting = turnEntry.jobs.find((item) => item.status === "waiting_human") ?? null;
  const turn = {
    ...turnEntry.turn,
    wait_kind: waiting?.wait_kind ?? null,
    waiting_request: waiting?.waiting_request ?? null,
  };
  return { ...state, turns: { ...state.turns, [turnId]: { ...turnEntry, turn } } };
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
  // 闭合消息取代同（message_id, role, subagent）的流式聚合（三元组键，
  // 闭合帧只删自己的 live 项，不动别的角色 / 子代理的聚合）
  const live = { ...turnEntry.live };
  delete live[liveKey(message.message_id, message.role, message.subagent)];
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
    // 信封自带 turn_id（podium 落库的事件按 turn 归档）：精确归属的排序键
    turn_id: (event.turn_id as string | null) ?? "",
    tool_call_id: toolCallId,
    session_id: event.session_id,
    job_id: typeof data.job_id === "string" ? data.job_id : null,
    subagent: typeof event.subagent === "string" ? event.subagent : null,
    title: (data.title as string | null) ?? null,
    name: typeof data.name === "string" ? data.name : null,
    kind: typeof data.kind === "string" ? data.kind : null,
    action: typeof data.action === "string" ? data.action : "other",
    targets: (data.targets as ToolCall["targets"]) ?? null,
    status: typeof data.status === "string" ? data.status : "pending",
    background: Boolean(data.background),
    content: (data.content as ToolCall["content"]) ?? null,
    locations: (data.locations as ToolCall["locations"]) ?? null,
    // 快照缺 started_at / ended_at 是常态（2026-11-04 实测 193 个调用全部缺）：
    // 不在事件层拿 event.ts 兜底（每次补丁都会覆盖成补丁自己的 ts），时间合成
    // 统一在 upsertToolCall 按补丁时序做
    started_at: (data.started_at as string | null) ?? null,
    ended_at: (data.ended_at as string | null) ?? null,
    // raw（原始入参 / 出参）随事件帧自带（2026-11-03 事件模型定稿：tool_calls
    // 聚合端点已删，展开行直接读快照，不再按 turn 全量拉取）
    raw: data.raw ?? null,
  };
}

/** 从 human_request 事件提取提问记录（WS 与 REST 重放共用）。 */
export function humanRequestFromEvent(
  event: BatonEvent,
  jobId: string | null = null,
): HumanRequestRecord | null {
  if (event.event !== "human_request") {
    return null;
  }
  const data = event.data ?? {};
  const requestId = data.request_id;
  if (typeof requestId !== "string" || !requestId) {
    return null;
  }
  return {
    requestId,
    kind: typeof data.kind === "string" ? data.kind : "",
    title: typeof data.title === "string" ? data.title : "",
    description: typeof data.description === "string" ? data.description : "",
    options: Array.isArray(data.options) ? data.options.filter((o): o is string => typeof o === "string") : [],
    ts: event.ts,
    subagent: typeof event.subagent === "string" ? event.subagent : null,
    jobId,
    closedAt: null,
  };
}

function applyEvent(
  state: SessionTimeline,
  event: BatonEvent,
  frameTurnId?: string,
  frameJobId?: string | null,
  liveArrival = false,
): SessionTimeline {
  if (event.event === "message_chunk") {
    return applyChunk(state, event, frameTurnId, frameJobId, liveArrival);
  }
  if (event.event === "tool_call") {
    const snapshot = toolCallFromEvent(event);
    if (!snapshot) {
      return state;
    }
    // 事件信封带 turn_id：优先按它精确归属（2026-11-03 用户反馈：此前忽略
    // turn_id、一律挂到"最新 turn"，事件重放时其他 turn 的工具调用会全部
    // 堆进最新 turn，用户输入被挤到一堆陌生工具调用后面）
    return upsertToolCall(
      state,
      { ...snapshot, job_id: frameJobId ?? snapshot.job_id ?? null },
      frameTurnId,
      event.ts,
    );
  }
  if (event.event === "human_request") {
    const record = humanRequestFromEvent(event, frameJobId ?? null);
    if (!record) {
      return state;
    }
    // 归属用帧携带的 turn_id（补拉重放回到原 turn，不挂在最新的未完结
    // turn 上——阶段 E 真机复现：历史提问行串到新 turn）；帧缺 turn_id
    // 时退回「等待中的 turn 至多一个：挂到最新的非终态 turn」的既有口径
    const target =
      typeof frameTurnId === "string" && state.turns[frameTurnId]
        ? frameTurnId
        : latestOpenTurn(state);
    if (!target) {
      return state;
    }
    const entry = state.turns[target];
    // 同 request_id 幂等（补洞重放不重复登记）
    const humanRequests = entry.humanRequests.some((item) => item.requestId === record.requestId)
      ? entry.humanRequests
      : [...entry.humanRequests, record];
    return {
      ...state,
      turns: { ...state.turns, [target]: { ...entry, humanRequestId: record.requestId, humanRequests } },
    };
  }
  if (event.event === "human_request_closed") {
    // agent 自行结束提问（如旧版 zcode 提问的内置计时器到点自动作答）：
    // 在对应记录上登记结束时间，结局推导据此显示「agent 已自行继续」。
    // 归属口径与 human_request 相同（帧 turn_id 优先）；记录缺失时安静
    // 忽略（正常重放里 human_request 事件先于 closed 事件到达）。
    const data = event.data ?? {};
    const requestId = typeof data.request_id === "string" ? data.request_id : "";
    if (!requestId) {
      return state;
    }
    const target =
      typeof frameTurnId === "string" && state.turns[frameTurnId]
        ? frameTurnId
        : latestOpenTurn(state);
    if (!target) {
      return state;
    }
    const entry = state.turns[target];
    let changed = false;
    const humanRequests = entry.humanRequests.map((item) => {
      if (item.requestId !== requestId || item.closedAt) {
        return item;
      }
      changed = true;
      return { ...item, closedAt: event.ts };
    });
    if (!changed) {
      return state;
    }
    return { ...state, turns: { ...state.turns, [target]: { ...entry, humanRequests } } };
  }
  if (event.event === "usage") {
    return applyUsage(state, event, frameTurnId);
  }
  return state;
}

/** usage 事件采样：登记进归属 turn 的 usage 数组（event_id 幂等——连接层的
 * 去重游标有 FIFO 上限，被挤出后重发的同一事件要靠这里挡住不重复累计）。
 * 归属口径与 human_request 相同：帧 turn_id 优先，缺省退最新非终态 turn
 * （usage 只在模型响应进行中产生，终态 turn 不会再有新的采样）。 */
function applyUsage(state: SessionTimeline, event: BatonEvent, frameTurnId?: string): SessionTimeline {
  const data = event.data ?? {};
  const used = data.used;
  if (typeof used !== "number" || !Number.isFinite(used)) {
    return state;
  }
  const target =
    typeof frameTurnId === "string" && state.turns[frameTurnId]
      ? frameTurnId
      : latestOpenTurn(state);
  if (!target) {
    return state;
  }
  const entry = state.turns[target];
  if (entry.usage.some((item) => item.eventId === event.event_id)) {
    return state;
  }
  const size = data.size;
  const cost = data.cost;
  const point: TurnUsagePoint = {
    eventId: event.event_id,
    ts: event.ts,
    used,
    size: typeof size === "number" ? size : null,
    cost:
      cost !== null && typeof cost === "object" && typeof (cost as { amount?: unknown }).amount === "number"
        ? {
            amount: (cost as { amount: number }).amount,
            currency: typeof (cost as { currency?: unknown }).currency === "string" ? (cost as { currency: string }).currency : "",
          }
        : null,
  };
  return {
    ...state,
    turns: { ...state.turns, [target]: { ...entry, usage: [...entry.usage, point] } },
  };
}

/** 工具行的 token 口径（2026-11-04 用户反馈：tooltip 加 token 消耗）。
 *
 * usage 是「模型响应完成时的上下文累计 token」采样，与工具事件交错在事件流里，
 * 与单个工具调用没有严格归属（并行调用共享一次模型响应）。配对规则：按 ts 排序
 * 后，取工具首见上报（started_at = 首次上报的合成时间）之前最近的一条采样——
 * used 即产生这个工具调用的模型响应完成时的上下文规模；stepDelta 相对上一条
 * **值有变化**的采样（zcode 同一次上报双发一条 size=0、一条带窗口大小，used
 * 相同，按值变化合并后相邻差才是这一步的上下文增量；并行调用会显示同一个值）。
 * 无采样 / 工具早于首个采样 / 缺 started_at 返回 null（tooltip 不显示该行）。
 */
export function toolUsageFor(
  usage: TurnUsagePoint[],
  tool: Pick<ToolCall, "started_at">,
): { used: number; stepDelta: number | null; cost: TurnUsagePoint["cost"] } | null {
  if (!tool.started_at || usage.length === 0) {
    return null;
  }
  const sorted = [...usage].sort((a, b) => a.ts.localeCompare(b.ts));
  // 按 used 变化合并连续双发：同值的连续采样只留 ts 最晚的一条
  const steps: TurnUsagePoint[] = [];
  for (const point of sorted) {
    if (steps.length > 0 && steps[steps.length - 1].used === point.used) {
      steps[steps.length - 1] = point;
      continue;
    }
    steps.push(point);
  }
  const start = new Date(tool.started_at).getTime();
  let index = -1;
  for (let i = 0; i < steps.length; i += 1) {
    if (new Date(steps[i].ts).getTime() <= start) {
      index = i;
    } else {
      break;
    }
  }
  if (index < 0) {
    return null;
  }
  const point = steps[index];
  const previous = index > 0 ? steps[index - 1] : null;
  return {
    used: point.used,
    stepDelta: previous !== null ? point.used - previous.used : null,
    cost: point.cost,
  };
}

/** 主会话调用 raw.rawInput.description → 子代理组名（父子之间唯一的既有联接）。
 *  zcode 的子代理标签就是父 Agent 调用的 description 入参；取不到（缺 raw /
 *  description 为空）返回 null，后续结算不执行（宁可少改，不误伤别的组）。 */
function subagentLabelOfParent(tool: ToolCall): string | null {
  const raw = tool.raw as { rawInput?: { description?: unknown } } | null | undefined;
  const description = raw?.rawInput?.description;
  return typeof description === "string" && description.trim() !== "" ? description : null;
}

/** 父调用收尾结算：主会话调用到终态时，同名子代理组内未终态的调用一并结算
 *  为 cancelled（2026-11-06 用户反馈：子代理里停在 pending 的调用可能永远
 *  没有终态事件——zcode 并行调用只执行一部分、宣布后未执行的调用不再有
 *  后续帧——组行按"组内有未终态调用"判定，会永远显示"进行中"；父 Agent
 *  调用完成即子代理结束，组内残余状态不可能再有后续事件可等）。与
 *  applyTurn 的 turn 终态结算同一手法，触发点提前到父调用终态这一帧。
 */
function settleSubagentCallsOfFinishedParent(toolCalls: ToolCall[], latest: ToolCall): ToolCall[] {
  if (latest.subagent !== null || !isToolTerminal(latest.status)) {
    return toolCalls;
  }
  const label = subagentLabelOfParent(latest);
  if (label === null) {
    return toolCalls;
  }
  let changed = false;
  const settled = toolCalls.map((item) => {
    if (item.subagent === label && !isToolTerminal(item.status)) {
      changed = true;
      return { ...item, status: "cancelled", ended_at: item.ended_at ?? latest.ended_at };
    }
    return item;
  });
  return changed ? settled : toolCalls;
}

function upsertToolCall(
  state: SessionTimeline,
  snapshot: ToolCall,
  frameTurnId?: string,
  eventTs?: string,
): SessionTimeline {
  // 归属优先级：事件信封 turn_id（权威）> 帧 turn_id > 已有 tool_call_id 就近
  // 归并 > 最新 turn（旧事件无归属时的最后手段）
  let turnId: string | null = null;
  if (snapshot.turn_id && state.turns[snapshot.turn_id]) {
    turnId = snapshot.turn_id;
  } else if (frameTurnId && state.turns[frameTurnId]) {
    turnId = frameTurnId;
  } else {
    for (const id of state.order) {
      if (state.turns[id].toolCalls.some((item) => item.tool_call_id === snapshot.tool_call_id)) {
        turnId = id;
        break;
      }
    }
    turnId = turnId ?? state.order[state.order.length - 1] ?? null;
  }
  if (!turnId) {
    return state;
  }
  const entry = state.turns[turnId];
  const withTurn = { ...snapshot, turn_id: turnId };
  const index = entry.toolCalls.findIndex((item) => item.tool_call_id === withTurn.tool_call_id);
  const existing = index >= 0 ? entry.toolCalls[index] : null;
  // 时间合成（2026-11-04 用户反馈：tooltip 的 duration 恒空——真实快照不带
  // started_at / ended_at，zcode 全部 193 个调用都缺）：同一个 tool_call 会按
  // 状态补丁上报多次（pending → in_progress → completed，实测最多 12 次），
  // 首次上报的 ts 记开始；终态补丁（快照又不带 ended_at）的 ts 记结束。
  // 重复投递按键幂等：已有值不被后到补丁清掉；快照自带时间（有的 provider 给）
  // 时以快照为准。
  const withTime: ToolCall = {
    ...withTurn,
    started_at: withTurn.started_at ?? existing?.started_at ?? eventTs ?? null,
    ended_at:
      withTurn.ended_at ?? existing?.ended_at ?? (isToolTerminal(withTurn.status) ? eventTs ?? null : null),
  };
  const toolCalls =
    index >= 0
      ? entry.toolCalls.map((item) => (item.tool_call_id === withTime.tool_call_id ? withTime : item))
      : [...entry.toolCalls, withTime];
  // 父调用（子代理的宿主）刚到终态：同名子代理组内未终态的调用一并结算
  const settledToolCalls = settleSubagentCallsOfFinishedParent(toolCalls, withTime);
  return { ...state, turns: { ...state.turns, [turnId]: { ...entry, toolCalls: settledToolCalls } } };
}

/** 从 message_chunk 事件累积流式文本（按 message_id 追加 text 块）。
 *
 * 归属用帧携带的 turn_id：断线补拉会重放历史 turn 的 chunk 事件，按
 * 「最新非终态 turn」归属会把历史流式文本串进当前 turn（阶段 E 真机复现）；
 * 实时流式时帧的 turn_id 就是正在跑的 turn，两种场景同一条规则。
 * 帧不带 turn_id（异常形态）才退回最新非终态 turn。
 */
function applyChunk(
  state: SessionTimeline,
  event: BatonEvent,
  frameTurnId?: string,
  frameJobId?: string | null,
  liveArrival = false,
): SessionTimeline {
  const data = event.data ?? {};
  const messageId = data.message_id;
  if (typeof messageId !== "string" || !messageId) {
    return state;
  }
  const role = data.role === "reasoning" ? "reasoning" : "assistant";
  const subagent = typeof event.subagent === "string" ? event.subagent : null;
  const block = data.content;
  const text = extractChunkText(block);
  const turnId =
    typeof frameTurnId === "string" && state.turns[frameTurnId]
      ? frameTurnId
      : latestOpenTurn(state);
  if (!turnId) {
    return state;
  }
  const entry = state.turns[turnId];
  const visualAlreadyApplied = (entry.visualChunks ?? []).some((item) => item.eventId === event.event_id);
  const historyKey = visualChunkHistoryKey(messageId, role, subagent, frameJobId ?? null);
  const genericHistoryKey = visualChunkHistoryKey(messageId, role, subagent, null);
  const visualChunkHistory = visualAlreadyApplied
    ? (entry.visualChunkHistory ?? {})
    : {
        ...(entry.visualChunkHistory ?? {}),
        [historyKey]: true as const,
        [genericHistoryKey]: true as const,
      };
  const visualChunk: VisualChunk = {
    eventId: event.event_id,
    messageId,
    jobId: frameJobId ?? null,
    role,
    subagent,
    blockIndex: typeof data.block_index === "number" ? data.block_index : null,
    text,
    ts: event.ts,
    live: liveArrival,
  };
  // 同三元组的闭合消息已在（补拉消息先到、chunk 重放后到的乱序形态）：
  // 已终态的 turn 不再建流式聚合——闭合与 live 互斥；进行中的 turn 保留
  // 「闭合后同 message_id 重新起流」的既有行为
  const closed = entry.messages.some(
    (item) => item.message_id === messageId && item.role === role && (item.subagent ?? null) === subagent,
  );
  if (closed && isTerminalStatus(entry.turn.status)) {
    if (visualAlreadyApplied) {
      return state;
    }
    return {
      ...state,
      turns: {
        ...state.turns,
        [turnId]: {
          ...entry,
          visualChunks: [...(entry.visualChunks ?? []), visualChunk].slice(-512),
          visualChunkHistory,
        },
      },
    };
  }
  const key = liveKey(messageId, role, subagent);
  const existing = entry.live[key];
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
    live = { messageId, role, subagent, text, startedAt: event.ts, appliedEventIds: { [event.event_id]: true } };
  }
  const visualChunks = visualAlreadyApplied
    ? (entry.visualChunks ?? [])
    : [...(entry.visualChunks ?? []), visualChunk].slice(-512);
  return {
    ...state,
    turns: {
      ...state.turns,
      [turnId]: {
        ...entry,
        live: { ...entry.live, [key]: live },
        visualChunks,
        visualChunkHistory,
      },
    },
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
    case "snapshot":
      // 客户端内部动作（订阅期重建 / 切回对账）：整体替换，顺序以服务端快照
      // 为准——逐条 enqueue 追加在本地丢过部分条目后会把顺序排错
      // （2026-11-03 用户反馈：自愈补回后最后输入的排到了第一条）
      return { ...state, queue: [...(frame.items ?? [])] };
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

/**
 * 整批替换某 turn 的 jobs（历史拉取 / 重连恢复的 REST 快照）。
 * 修订保护（api.md §4.2：前端不得用旧 REST 响应覆盖更高 revision）：按
 * job_id 对齐合并，存量 job 的 execution_revision 高于快照同名 job（WS 帧
 * 先把新记录送到了）时保留存量对象——摘要与记录读取不被旧快照回退；旧
 * 服务端不发 execution_revision（两侧 undefined）时维持整批替换。
 * snapshotStartedOrder records when the request began, so a late older response
 * cannot be treated as newer than a session wait that arrived after it started.
 */
export function setJobs(
  state: SessionTimeline,
  turnId: string,
  jobs: Job[],
  snapshotStartedOrder?: number,
  options: { acceptWaitingSnapshot?: boolean } = {},
): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry) {
    return state;
  }
  const merged = [...jobs].sort(compareJobs).map((incoming) => {
    const existing = entry.jobs.find((item) => item.job_id === incoming.job_id);
    if (!existing) {
      return incoming;
    }
    const liveJobUpdateOrder = entry.liveJobUpdateOrders?.[incoming.job_id] ?? 0;
    if (snapshotStartedOrder !== undefined && liveJobUpdateOrder > snapshotStartedOrder) {
      return existing;
    }
    const existingRevision = existing.execution_revision;
    const incomingRevision = incoming.execution_revision;
    if (existingRevision != null && incomingRevision != null && existingRevision > incomingRevision) {
      return existing;
    }
    // Keep a terminal live job when an older snapshot reports a non-terminal
    // state. A complete snapshot may restore waiting_human because it can be
    // the first response that contains the current human request.
    if (
      isJobTerminal(existing.status)
      && !isJobTerminal(incoming.status)
      && !(options.acceptWaitingSnapshot && incoming.status === "waiting_human")
    ) {
      return existing;
    }
    return incoming;
  });
  // 请求期间 WS 新增的作业（快照里没有）保留在时间线上，不被旧快照删除
  const snapshotIds = new Set(merged.map((item) => item.job_id));
  const added = entry.jobs.filter((item) => !snapshotIds.has(item.job_id));
  const all = [...merged, ...added].sort(compareJobs);
  const jobSnapshotStartedOrder = snapshotStartedOrder === undefined
    ? entry.jobSnapshotStartedOrder
    : Math.max(entry.jobSnapshotStartedOrder ?? 0, snapshotStartedOrder);
  // Recompute the turn-level wait mirror from the loaded jobs, same as the
  // live job-frame path (upsertJob): turn frames from the list endpoint
  // never carry waiting_request, so without this the mirror kept its raw
  // list value until some live job frame happened to arrive (Issue #233).
  return syncTurnWaitMirror({
    ...state,
    turns: {
      ...state.turns,
      [turnId]: { ...entry, jobs: all, jobSnapshotStartedOrder },
    },
  }, turnId);
}

/** 整批替换某 turn 的工具调用快照（历史拉取，含首见顺序）。 */
export function setToolCalls(state: SessionTimeline, turnId: string, toolCalls: ToolCall[]): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry) {
    return state;
  }
  return { ...state, turns: { ...state.turns, [turnId]: { ...entry, toolCalls } } };
}

/** 整批合并某 turn 的提问记录（历史重放补齐；同 request_id 不重复）。 */
export function setHumanRequests(state: SessionTimeline, turnId: string, records: HumanRequestRecord[]): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry) {
    return state;
  }
  const merged = [...entry.humanRequests];
  for (const record of records) {
    if (!merged.some((item) => item.requestId === record.requestId)) {
      merged.push(record);
    }
  }
  return { ...state, turns: { ...state.turns, [turnId]: { ...entry, humanRequests: merged } } };
}

/** 写入产物（终态后拉取）。 */
export function setArtifacts(
  state: SessionTimeline,
  turnId: string,
  artifacts: Artifact[],
  live = false,
): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry) {
    return state;
  }
  const next = { ...state, turns: { ...state.turns, [turnId]: { ...entry, artifacts } } };
  return live
    ? addLiveRecordIds(next, turnId, artifacts.map((artifact) => `artifact-${turnId}-${artifact.name}`))
    : next;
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

/** 展开指定 turn（幂等）：已展开时原样返回。右栏点击定位前调用——折叠的
 *  turn 滚过去只剩一行行头，先展开再定位才有内容可看（设计方案 §4.2）。 */
export function expandCollapsed(state: SessionTimeline, turnId: string): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry || !entry.collapsed) {
    return state;
  }
  return { ...state, turns: { ...state.turns, [turnId]: { ...entry, collapsed: false } } };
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
 * m = turn.steps_total; n counts distinct root step IDs.
 * Child jobs and formatters are excluded; repeated iterations count once.
 */
export function stepProgress(turn: Turn, jobs: Job[]): { n: number; m: number } {
  const seen = new Set<string>();
  for (const job of jobs) {
    // Child step IDs use the engine's reserved '#' namespace separator.
    // Only root steps belong to the template snapshot counted by steps_total.
    if (job.kind === "step" && job.step_id && !job.step_id.includes("#")) {
      seen.add(job.step_id);
    }
  }
  return { n: seen.size, m: Math.max(turn.steps_total, 1) };
}

// ---------- 派生：模板步骤执行摘要行（C/Job Execution Summary 定稿） ----------

/** 摘要行的一行文字（tone 决定颜色：primary = 主文字、dim = 次要、accent = 记录标记）。 */
export interface SummaryLine {
  text: string;
  tone: "primary" | "dim" | "accent";
}

/** 一个模板步骤 job 的摘要行组（执行摘要行组件的数据；null = 无摘要可画）。
 *  文案口径与 podium execution_summary（api.md §4.2）一致：
 *  - agent / formatter：`◆ Prompt ready · N inputs` / `◆ Historical prompt` /
 *    `◆ Prompt unavailable`，formatter 前缀 `{n} repair ·`；
 *  - human：`HUMAN REQUEST` 小节标签 + 提问预览 + 结局行
 *    （Answered / Auto-answered / Waiting / Cancelled / Failed）；
 *  - loop_count_detector：`{count} / {limit} · reached|watching`；
 *  - for_each：`{index} / {total} · {source_name}`。
 *  - auto_reply: `{replied_count_after} / {max_reply_count} · replied|limit reached`
 *    (record missing: a single `Auto reply · no completed record` placeholder line).
 *  - unknown / 缺摘要：null（时间线不画摘要行，job 保持既有形态）。
 *  每个有摘要的类型都给打开详情抽屉的操作，文案随类型（prompt / 问答 /
 *  输入与结果），human 不误标 View prompt。 */
export interface ExecutionRow {
  lines: SummaryLine[];
  /** 打开详情抽屉的操作文案（null = 无操作） */
  detailAction: string | null;
}

/** 人工步骤结局行文案（outcome 的直白说法）。 */
const HUMAN_OUTCOME_LABELS: Record<string, string> = {
  answered: "Answered",
  selected_automatically: "Auto-answered",
  waiting_choice: "Waiting · choice",
  waiting_input: "Waiting · input",
  cancelled: "Cancelled",
  terminated: "Terminated",
  unavailable: "Outcome unavailable",
};

export function executionRow(job: Job): ExecutionRow | null {
  const summary = job.execution_summary;
  if (!summary) {
    return null;
  }
  if (summary.type === "agent" || summary.type === "formatter") {
    const label =
      summary.prompt_state === "dispatch_attempted" || summary.prompt_state === "prepared"
        ? "Prompt ready"
        : summary.prompt_state === "legacy"
          ? "Historical prompt"
          : "Prompt unavailable";
    const lines: SummaryLine[] = [];
    const repair =
      summary.type === "formatter" && summary.repair_count != null
        ? `${summary.repair_count} repair · `
        : "";
    lines.push({ text: `${repair}◆ ${label}`, tone: "accent" });
    if (summary.type === "agent" && summary.input_count != null) {
      lines.push({ text: `· ${summary.input_count} inputs`, tone: "dim" });
    }
    return { lines, detailAction: "View prompt" };
  }
  if (summary.type === "human") {
    const lines: SummaryLine[] = [];
    lines.push({ text: "HUMAN REQUEST", tone: "accent" });
    if (summary.request_preview) {
      lines.push({ text: summary.request_preview, tone: "primary" });
    }
    const outcome = summary.outcome;
    if (outcome) {
      lines.push({ text: HUMAN_OUTCOME_LABELS[outcome] ?? outcome, tone: "dim" });
      if (outcome === "answered" && summary.answer_preview) {
        lines.push({ text: summary.answer_preview, tone: "primary" });
      }
    }
    return { lines, detailAction: "View request and response" };
  }
  if (summary.type === "loop_count_detector") {
    const verdict = summary.reached ? "reached" : "watching";
    return {
      lines: [
        { text: `${summary.count ?? "?"} / ${summary.limit ?? "?"} · ${verdict}`, tone: "primary" },
      ],
      detailAction: "View inputs and result",
    };
  }
  if (summary.type === "for_each") {
    const source = summary.source_name ?? "items";
    // 展示规则（api.md §4.2）：has_item=true 显示 index+1 / total（第几条，
    // 从 1 起数）；false 列表耗尽，明确给出耗尽状态与总数
    if (summary.has_item === false) {
      return {
        lines: [
          { text: `List exhausted · ${summary.total ?? "?"} items`, tone: "primary" },
        ],
        detailAction: "View inputs and result",
      };
    }
    const index = summary.index != null ? summary.index + 1 : "?";
    return {
      lines: [
        { text: `${index} / ${summary.total ?? "?"} · ${source}`, tone: "primary" },
      ],
      detailAction: "View inputs and result",
    };
  }
  if (summary.type === "auto_reply") {
    // Display rules (api.md §4.2c-1): fact fields come only from the saved
    // builtin_completed record; when the record is missing, auto_reply is null
    // (render a placeholder line instead of counts). Reaching the limit
    // (auto_reply=false) is also a complete result — the count was reset to 0,
    // so the line ends with limit reached.
    if (summary.auto_reply === null) {
      return {
        lines: [{ text: "Auto reply · no completed record", tone: "dim" }],
        detailAction: "View inputs and result",
      };
    }
    const verdict = summary.auto_reply ? "replied" : "limit reached";
    return {
      lines: [
        { text: `${summary.replied_count_after ?? "?"} / ${summary.max_reply_count ?? "?"} · ${verdict}`, tone: "primary" },
      ],
      detailAction: "View inputs and result",
    };
  }
  return null;
}

/** 抽屉 header 标题（`步骤类型 · 步骤名 · 标识`）：formatter 标识 = job_id
 *  （区分同一步骤的多次格式修复 job），其余步骤 = `a{尝试序号}`（单次尝试
 *  也标 a1，与定稿图一致）。 */
export const STEP_TYPE_LABELS: Record<string, string> = {
  agent: "Agent",
  human: "Human",
  for_each: "For each",
  loop_count_detector: "Loop count detector",
  auto_reply: "Auto reply",
};

export function drawerTitle(job: Job): string {
  if (job.kind === "formatter") {
    return `Formatter · ${job.step_id ?? job.job_id} · ${job.job_id}`;
  }
  const type = (job.step_type != null ? STEP_TYPE_LABELS[job.step_type] : null) ?? "Step";
  return `${type} · ${job.step_id ?? job.job_id} · a${job.attempt_no ?? 1}`;
}

// ---------- 派生：时间线事件流装配（有序事件实例列表模型） ----------
//
// 渲染模型（Issue #51 方案 v2 §4.1）：时间线是一个按时间排序的事件实例列表，
// 每条事件自带 type（决定行组件）、sortTime（决定位置）、subagent（决定嵌套
// 归属）。没有槽位、没有时间窗口归属计算：
//   1. 实例化：把 messages / live / toolCalls / humanRequests / jobs /
//      artifacts / transitions 各自实例化为事件；
//   2. 排序：按 (sortTime, tieBreak, key) 全局排序；
//   3. 嵌套：subagent 非空的事件按子代理名收拢（一个子代理一组，位置 = 首见
//      事件时间，决策 D6）；
//   4. 分段：job_header 按时间插入，分段归属 = 排序后的相邻关系；单 job 的
//      直接对话轮次不渲染分段头（决策 D5）。

/** 时间线事件实例（渲染最小单位；type 决定第一层的行组件）。 */
export type TimelineEvent =
  | { type: "user_input"; key: string; sortTime: string; subagent: null; message: MessageItem }
  | { type: "thinking"; key: string; sortTime: string; subagent: string | null; messageId: string; text: string; durationSec: number | null; live: boolean }
  | { type: "message"; key: string; sortTime: string; subagent: string | null; text: string; live: boolean }
  | { type: "tool_call"; key: string; sortTime: string; subagent: string | null; tool: ToolCall }
  | { type: "human_request"; key: string; sortTime: string; subagent: string | null; request: HumanRequestRecord; answers: string[] }
  | { type: "formatter"; key: string; sortTime: string; subagent: null; job: Job; ordinal: number }
  | { type: "artifact"; key: string; sortTime: string; subagent: string | null; artifact: Artifact }
  | { type: "verdict"; key: string; sortTime: string; subagent: null; verdict: VerdictRender }
  | { type: "job_header"; key: string; sortTime: string; subagent: null; job: Job; ordinal: number };

/** 顶层渲染节点：平级事件或一个子代理分组（嵌套层）。 */
export type TimelineNode =
  | TimelineEvent
  | { type: "subagent_group"; key: string; sortTime: string; name: string; children: TimelineEvent[] };

export interface VerdictRender {
  /** 命中规则下标（无命中为 null） */
  matched: number | null;
  /** 命中规则的 when / to（detail.rules[matched]）；无 detail 时为 null */
  rule: { when: string; to: string } | null;
  nextStepId: string | null;
}

/** 同刻事件的固定序（装配确定性；排序稳定性是测试断言对象）。 */
const TIE_ORDER: Record<string, number> = {
  job_header: 0,
  user_input: 1,
  thinking: 2,
  tool_call: 3,
  message: 4,
  human_request: 5,
  formatter: 6,
  artifact: 7,
  verdict: 8,
  subagent_group: 9,
};

function nodeSortKey(node: TimelineNode): { time: string; tie: number; key: string } {
  const tie = TIE_ORDER[node.type] ?? 99;
  return { time: node.sortTime ?? "9999", tie, key: node.key };
}

function compareNodes(a: TimelineNode, b: TimelineNode): number {
  const ka = nodeSortKey(a);
  const kb = nodeSortKey(b);
  if (ka.time !== kb.time) {
    return ka.time < kb.time ? -1 : 1;
  }
  if (ka.tie !== kb.tie) {
    return ka.tie - kb.tie;
  }
  return ka.key < kb.key ? -1 : 1;
}

/**
 * 装配一个 turn 的事件流（纯函数）：实例化 → 全局排序 → 子代理收拢。
 * job 分段头也在序列里（type = job_header）；单 job 轮次的分段头剥离在
 * assembleSegments（决策 D5 在那里落）。
 */
export function assemble(entry: TurnTimeline): TimelineNode[] {
  const events: TimelineEvent[] = [];

  for (const message of entry.messages) {
    if (message.role === "system" && message.origin === "auto_choose") {
      events.push({
        type: "message",
        key: `ac${message.id}`,
        sortTime: message.started_at,
        subagent: null,
        text: `AUTO CHOOSE · ${message.text}`,
        live: false,
      });
      continue;
    }
    // 用户消息行渲染两种 origin：podium（发布时记录的 user prompt）与
    // human（人工写的字经事件流送达——declared 路径物化的人工输入、
    // 自由回答的接续原文，Issue #69）。origin=agent 的 user 消息（个别
    // agent 的 prompt 回显）不渲染——与 prompt 行重复（api.md origin 契约）
    if (message.role === "user" && (message.origin === "podium" || message.origin === "human")) {
      events.push({ type: "user_input", key: `u${message.id}`, sortTime: message.started_at, subagent: null, message });
      continue;
    }
    if (message.role === "reasoning" || message.role === "assistant") {
      const common = { key: `m${message.id}`, sortTime: message.started_at, subagent: message.subagent };
      if (message.role === "reasoning") {
        // 空 reasoning 消息不渲染（kimi 2.4.1 在正文间大量插入空 think 块，
        // 归一化层修复前已落库的历史数据里没有可展示的内容；THINKING 行只
        // 承载推理正文，空行是纯噪音），非空才进事件流。
        // text 可能缺省（真实帧重放里的 reasoning 行），判空要安全。
        if ((message.text ?? "").trim() !== "") {
          events.push({
            type: "thinking",
            ...common,
            // messageId（协议消息 id）跨流式闭合不变：闭合前后节点键会换
            //（live<消息id> → m<数据库id>），渲染层用它记忆用户的展开/收起选择
            messageId: message.message_id,
            text: message.text,
            durationSec: durationSeconds(message.started_at, message.ended_at),
            live: message.ended_at === null,
          });
        }
      } else {
        events.push({ type: "message", ...common, text: message.text, live: message.ended_at === null });
      }
    }
  }

  for (const liveMsg of Object.values(entry.live)) {
    const common = {
      key: `live${liveMsg.messageId}`,
      sortTime: liveMsg.startedAt,
      subagent: liveMsg.subagent,
    };
    if (liveMsg.role === "reasoning") {
      // 空 reasoning 不渲染（与闭合消息同一口径，见上方 messages 循环）
      if ((liveMsg.text ?? "").trim() !== "") {
        events.push({ type: "thinking", ...common, messageId: liveMsg.messageId, text: liveMsg.text, durationSec: null, live: true });
      }
    } else {
      events.push({ type: "message", ...common, text: liveMsg.text, live: true });
    }
  }

  for (const tool of entry.toolCalls) {
    events.push({ type: "tool_call", key: `t${tool.tool_call_id}`, sortTime: tool.started_at ?? "9999", subagent: tool.subagent, tool });
  }

  // Agent-request answers carry request_id on new message rows. Old rows
  // without it are shown only when the job has one request.
  const humanAnswers = (request: HumanRequestRecord): string[] => {
    return humanResponseMessages(entry, request)
      .filter((message) => (message.text ?? "").trim() !== "")
      .map((message) => message.text);
  };
  for (const request of entry.humanRequests) {
    events.push({
      type: "human_request",
      key: `hr${request.requestId}`,
      sortTime: request.ts,
      subagent: request.subagent,
      request,
      answers: humanAnswers(request),
    });
  }

  const ordinals = new Map<string, number>();
  entry.jobs.forEach((job, index) => ordinals.set(job.job_id, index + 1));

  for (const job of entry.jobs) {
    const sortTime = job.started_at ?? job.created_at;
    if (job.kind === "step") {
      events.push({ type: "job_header", key: `j${job.job_id}`, sortTime, subagent: null, job, ordinal: ordinals.get(job.job_id) ?? 0 });
    } else {
      events.push({ type: "formatter", key: `f${job.job_id}`, sortTime, subagent: null, job, ordinal: ordinals.get(job.job_id) ?? 0 });
    }
  }

  for (const artifact of entry.artifacts ?? []) {
    // 尚无内容的产物（pending）不在时间线占行，只在右栏 ARTIFACTS 呈现
    //（S2 系列定稿图形态：时间线只画有内容的产物行）
    if (!artifact.content) {
      continue;
    }
    events.push({ type: "artifact", key: `a${artifact.name}`, sortTime: artifact.created_at, subagent: null, artifact });
  }

  for (const record of (entry.transitions ?? [])) {
    events.push({ type: "verdict", key: `v${record.id}`, sortTime: record.created_at, subagent: null, verdict: verdictRender(record) });
  }

  events.sort(compareNodes);

  // 第二层：subagent 非空的事件按子代理名收拢（决策 D6：一个子代理一组，
  // 位置 = 首见事件时间；组内保持时间序；live 态事件照常进组）
  const top: TimelineNode[] = [];
  const groups = new Map<string, TimelineEvent[]>();
  for (const event of events) {
    if (event.subagent) {
      const bucket = groups.get(event.subagent);
      if (bucket) {
        bucket.push(event);
      } else {
        groups.set(event.subagent, [event]);
      }
    } else {
      top.push(event);
    }
  }
  for (const [name, children] of groups) {
    top.push({ type: "subagent_group", key: `sub${name}`, sortTime: children[0].sortTime, name, children });
  }
  top.sort(compareNodes);
  return top;
}

/** 一个 job 分段：分段头 + 落在该分段内的条目（相邻关系即归属）。 */
export interface TimelineSegment {
  /** 分段头；null = 头部之前的公共区（或单 job 轮次无分段头） */
  header: Extract<TimelineEvent, { type: "job_header" }> | null;
  nodes: TimelineNode[];
}

/**
 * 装配 + 分段：多 job 的编排轮次按 job_header 切段（决策 D5：单 job 的直接
 * 对话轮次不渲染分段头，全部条目落在一个无头分段里）。终态且分段内没有任何
 * 条目、也没有失败信息的分段头不渲染（对应旧模型"空卡不渲染"口径）——
 * 例外：模板轮次（template_name 非空）的步骤分段一律渲染（模板执行可见性，
 * 2026-11-15 定稿）：每个模板步骤 job 都保持可见，分段头下有执行摘要行
 * （executionSummaryRow），分段不再因为引擎侧步骤没有工具调用 / 消息而整体
 * 消失。单 job 的模板轮次同样保留分段头（旧口径只对非模板轮次生效）。
 */
export function assembleSegments(entry: TurnTimeline): TimelineSegment[] {
  const nodes = assemble(entry);
  const templateTurn = entry.turn.template_name != null;
  const stepJobs = entry.jobs.filter((job) => job.kind === "step");
  if (!templateTurn && stepJobs.length <= 1) {
    // 决策 D5：非模板轮次的单 job 不渲染分段头（job_header 事件剥离）
    return [{ header: null, nodes: nodes.filter((node) => node.type !== "job_header") }];
  }
  const segments: TimelineSegment[] = [{ header: null, nodes: [] }];
  for (const node of nodes) {
    if (node.type === "job_header") {
      segments.push({ header: node, nodes: [] });
    } else {
      segments[segments.length - 1].nodes.push(node);
    }
  }
  return segments.filter((segment) => {
    if (!segment.header) {
      return segment.nodes.length > 0;
    }
    const job = segment.header.job;
    if (templateTurn && job.kind === "step") {
      return true;
    }
    return segment.nodes.length > 0 || !isJobTerminal(job.status) || Boolean(job.error_message);
  });
}

function humanResponseMessages(entry: TurnTimeline, record: HumanRequestRecord): MessageItem[] {
  const candidates = entry.messages.filter((message) =>
    ((message.role === "user" && message.origin === "human") ||
      (message.role === "system" && message.origin === "auto_choose")) &&
    (message.job_id ?? null) === record.jobId);
  const exact = candidates
    .filter((message) => message.request_id === record.requestId)
    .sort((left, right) => left.started_at.localeCompare(right.started_at) || left.id - right.id);
  if (exact.length > 0) return exact;

  // Older message rows have no request_id. A time-based association is safe
  // only when this job has one request; otherwise the response remains
  // unassociated instead of being attached to the wrong request.
  const requestIdsForJob = new Set(
    entry.humanRequests
      .filter((request) => request.jobId === record.jobId)
      .map((request) => request.requestId),
  );
  requestIdsForJob.add(record.requestId);
  if (requestIdsForJob.size !== 1) return [];
  return candidates
    .filter((message) => message.request_id == null && message.started_at >= record.ts)
    .sort((left, right) => left.started_at.localeCompare(right.started_at) || left.id - right.id);
}

function humanResponseAt(entry: TurnTimeline, record: HumanRequestRecord): string | null {
  return humanResponseMessages(entry, record)[0]?.started_at ?? null;
}

/** Resolve a request from its wait mirror and the human response for the same job.
 * A response from another parallel job never changes this request. Terminal
 * requests without a matching response use the turn result. */
export type HumanRequestOutcome =
  | "waiting"
  | "terminated"
  | "cancelled"
  | "closed"
  | "answered";

export function humanRequestOutcome(entry: TurnTimeline, record: HumanRequestRecord): HumanRequestOutcome {
  // agent 自行结束（human_request_closed 事件登记，如旧版 zcode 提问的内置
  // 计时器到点自动作答）：结局是「agent 已自行继续」——流程确实继续了，但
  // 答案没有送达，绝不能显示成「已回答」。该标记是事件的直接结论，优先级
  // 高于 turn 状态的一切推导。
  if (record.closedAt) {
    return "closed";
  }
  if (!isTerminalStatus(entry.turn.status)) {
    // A restarted job can only count as answered when its own human response was stored.
    if (entry.turn.error_code === "server_restarted") {
      return humanResponseAt(entry, record) ? "answered" : "cancelled";
    }
    // 按请求编号绑定，而不是「最后一条提问事件」：等待挂起于这条记录，仅当
    // 当前等待镜像携带的就是它的 request_id（Issue #226——旧判据拿
    // humanRequestId 与镜像配对，一条已失效的旧提问记录会顶掉 declared 等待
    // 的真实表单）。declared 等待没有 baton 侧编号（request_id 恒为空串），
    // 与任何记录编号都不一致，永远不会把 agent_question 记录判成等待中；
    // 旧版 podium 的镜像不带 request_id 字段（undefined），退回旧判据。
    // `?? null` folds the list-endpoint shape (key absent → undefined) into
    // the null branch, so the guard below cannot read .request_id on
    // undefined (Issue #233 page crash; upsertTurn already normalizes, this
    // keeps the reader safe on its own).
    const mirror = entry.turn.waiting_request ?? null;
    const pendingId =
      mirror !== null
        ? mirror.request_id !== undefined
          ? mirror.request_id || null
          : entry.humanRequestId
        : null;
    if (pendingId !== null && pendingId === record.requestId) {
      return "waiting";
    }
    return humanResponseAt(entry, record) ? "answered" : "waiting";
  }
  if (!humanResponseAt(entry, record)) {
    if (entry.turn.stop_reason === "human_request") {
      return "terminated";
    }
    return "cancelled";
  }
  return "answered";
}

export function humanRequestResolvedAt(entry: TurnTimeline, record: HumanRequestRecord): string | null {
  const outcome = humanRequestOutcome(entry, record);
  if (outcome === "waiting") return null;
  if (outcome === "closed") return record.closedAt;
  if (outcome === "answered") {
    return humanResponseAt(entry, record);
  }
  return entry.turn.finished_at ?? record.closedAt ?? record.ts;
}

/** FILES 行 #n 注记专用的 job 归属（时间窗内 / 开始前最近）：只服务右栏
 *  FILES 行的序号注记，与时间线装配无关。 */
function fileOwningJob(startedAt: string, stepJobs: Job[]): Job | null {
  let owner: Job | null = null;
  for (const job of stepJobs) {
    const start = job.started_at ?? job.created_at;
    const end = job.finished_at ?? "9999";
    if (start <= startedAt && startedAt <= end) {
      owner = job;
    } else if (start <= startedAt && !job.finished_at) {
      // 未闭合 job（等待中）：工具落在其开始之后即归属
      if (!owner || start > (owner.started_at ?? owner.created_at)) {
        owner = job;
      }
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

// ---------- 派生：FINAL RESPONSE 卡去重 ----------

/** turn 终态回复是否已由时间线消息本身呈现（无需再渲染 FINAL RESPONSE 卡）。
 *  只对简单轮次（无模板）生效：服务端的默认回复就是该轮最后一条 assistant
 *  消息全文（podium 终态写入的默认取值），事件流已渲染同一文本，卡片再渲染
 *  一遍是纯重复。模板轮次一律不算重复（终态卡必画，Issue #107）：未显式
 *  声明 final_response 的模板默认回复同样取最后一个 step 的最后一条 assistant
 *  消息全文，文本判等拦不住它；且判定不能依赖已加载的产物（实时路径的产物
 *  快照可能还不完整，见 store 的终态重拉）。人工提问终止（回复 = 提问原文）
 *  文本本就不同，不受影响。时间线终态卡与 Export Transcript 的 FINAL
 *  RESPONSE 输出共用本判定。 */
export function finalResponseRedundant(entry: TurnTimeline): boolean {
  if (entry.turn.status !== "completed" || !entry.turn.response) {
    return false;
  }
  if (entry.turn.template_name != null) {
    return false;
  }
  if ((entry.artifacts ?? []).some((artifact) => artifact.formatted)) {
    return false;
  }
  const lastAssistant = [...entry.messages].reverse().find((item) => item.role === "assistant");
  return lastAssistant?.text === entry.turn.response;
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
  /** 根外路径（api.md §13.4）：以所在目录为浏览根打开（Issue #232），行上显示绝对路径 */
  outsideRoot: boolean;
}

/** file 类动作集合（FILES 行 / 文件查看入口共用同一口径） */
export const FILE_ACTIONS = new Set(["write_file", "edit_file", "delete_file", "move_file"]);

// 展示时的路径过滤（黑名单式，不限制字符集——中文等非 ASCII 文件名不误伤）：
// 含 shell 元字符 / 空白的 token（`2>/dev/null;`、`$(ls …`、`getByRole('…`）、
// URL（`http:` / `host:port` 分段）、glob、纯数字 basename（`0.5`）、/dev/null
// 都不可能是真实文件路径。baton 的语义分析（fix/shell-targets-sniffing）已彻底
// 解决新事件的误报，这里挡的是历史事件（已写入数据库）里存在的垃圾 targets
// ——数据不可重写，展示时必须自行过滤。
// 实现已抽到 lib/filePaths（Issue #232：与消息区 Markdown 文件链接共用同一
// 份实现），此处 re-export 维持时间线内部既有 import 路径不变。
import { isPlausibleFilePath } from "../../../lib/filePaths";

export { isPlausibleFilePath };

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
    // job 归属：工具调用时间落在哪个 step job 窗内（FILES 行的 #n 注记；
    // 仅右栏 FILES 行注记使用，时间线装配不再有任何时间窗口归属计算）
    const owner = tool.started_at ? fileOwningJob(tool.started_at, stepJobs) : null;
    for (const target of targets) {
      // 工作目录本身不是改动文件（Issue #40：shell 工具会把当前目录报成路径），跳过
      if (target === workdir || target === workdir.replace(/\/+$/, "")) {
        continue;
      }
      // 历史垃圾 targets 的展示过滤（见 isPlausibleFilePath 注释）
      if (!isPlausibleFilePath(target)) {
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

/** 从 tool 快照的 raw.rawInput 提取 shell 命令串（command/cmd/script/shell 键）。
 *  Bash 类工具行的摘要来源：行头展示命令本身而不是工具 title——title 对
 *  shell 类工具只是 "Bash"，看不出做了什么；raw 随 tool_call 事件快照自带
 *  （WS 实时与补洞翻页的 payload 同构），历史 turn 同样可用
 *  （2026-11-04 用户反馈：bash 应该展示具体命令）。 */
export function toolCommandText(tool: ToolCall): string | null {
  const raw = tool.raw;
  if (!raw || typeof raw !== "object") {
    return null;
  }
  const input = (raw as { rawInput?: unknown }).rawInput;
  if (!input || typeof input !== "object") {
    return null;
  }
  const record = input as Record<string, unknown>;
  for (const key of ["command", "cmd", "script", "shell"]) {
    const value = record[key];
    if (typeof value === "string" && value.trim()) {
      return value.trim();
    }
  }
  return null;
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
    for (const segment of assembleSegments(entry)) {
      appendSegment(lines, segment);
    }
    appendTail(lines, entry);
    lines.push("");
  });
  return lines.join("\n").trimEnd() + "\n";
}

/** 一个分段（含分段头）→ markdown。 */
function appendSegment(lines: string[], segment: TimelineSegment): void {
  if (segment.header) {
    const job = segment.header.job;
    const status = job.status + (job.duration_ms != null ? ` · ${(job.duration_ms / 1000).toFixed(1)}s` : "");
    lines.push(`### job #${segment.header.ordinal} ${job.step_id ?? job.job_id} (${job.kind}) — ${status}`, "");
    if (job.error_message) {
      lines.push(`> ${job.error_message}`);
      lines.push("");
    }
  }
  for (const node of segment.nodes) {
    appendNode(lines, node, "");
  }
}

/** turn 结尾输出：FINAL RESPONSE / TURN FAILED（与时间线渲染一致；
 *  回复与时间线已渲染的最后一条 assistant 消息重复时省略 FINAL RESPONSE，
 *  见 finalResponseRedundant）。 */
function appendTail(lines: string[], entry: TurnTimeline): void {
  if (entry.turn.status === "completed" && entry.turn.response && !finalResponseRedundant(entry)) {
    lines.push("**FINAL RESPONSE**", "", entry.turn.response ?? "", "");
  }
  if (entry.turn.status === "failed" || entry.turn.status === "error") {
    lines.push(`**TURN FAILED** · error_code = ${entry.turn.error_code ?? "unknown"}`, "");
    if (entry.turn.error_message) {
      lines.push(entry.turn.error_message, "");
    }
  }
}

function appendNode(lines: string[], node: TimelineNode, indent: string): void {
  switch (node.type) {
    case "user_input": {
      lines.push(node.message.text, "");
      break;
    }
    case "thinking": {
      const suffix = node.durationSec != null ? ` (${node.durationSec.toFixed(1)}s)` : "";
      lines.push(`${indent}**thinking${suffix}**`, "");
      for (const text of node.text.split("\n")) {
        lines.push(`${indent}> ${text}`);
      }
      lines.push("");
      break;
    }
    case "message": {
      lines.push(node.text, "");
      break;
    }
    case "tool_call": {
      const tool = node.tool;
      const target = Array.isArray(tool.targets) && tool.targets.length > 0 ? ` ${String(tool.targets[0])}` : "";
      const status = tool.status + (tool.ended_at && tool.started_at
        ? ` · ${((new Date(tool.ended_at).getTime() - new Date(tool.started_at).getTime()) / 1000).toFixed(1)}s`
        : "");
      lines.push(`${indent}- ${tool.action}${target} — ${status}`);
      break;
    }
    case "human_request": {
      lines.push(`${indent}- human request ${node.request.requestId} (${node.request.kind}) — ${node.request.title}`);
      break;
    }
    case "formatter": {
      const job = node.job;
      const status = job.status + (job.duration_ms != null ? ` · ${(job.duration_ms / 1000).toFixed(1)}s` : "");
      lines.push(`${indent}- formatter #${node.ordinal} ${job.step_id ?? job.job_id} — ${status}`);
      break;
    }
    case "artifact": {
      lines.push(`${indent}- artifact ${node.artifact.name} (${node.artifact.update_mode})`);
      break;
    }
    case "verdict": {
      const label =
        node.verdict.matched !== null && node.verdict.rule
          ? `${node.verdict.rule.when} ⇒ ${node.verdict.rule.to}`
          : "no rule matched";
      lines.push(`${indent}**VERDICT**: ${label}`, "");
      break;
    }
    case "job_header": {
      // assembleSegments 已把分段头消费掉，正常不会走到
      break;
    }
    case "subagent_group": {
      lines.push(`${indent}**subagent: ${node.name}**`, "");
      for (const child of node.children) {
        appendNode(lines, child, `${indent}  `);
      }
      break;
    }
  }
}
