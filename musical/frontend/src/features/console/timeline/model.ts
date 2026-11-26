




//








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



export function isTerminalStatus(status: string): boolean {
  return isTerminalTurnStatus(status);
}


export interface LiveMessage {
  messageId: string;
  role: "assistant" | "reasoning";

  subagent: string | null;
  text: string;

  startedAt: string;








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






export function liveKey(messageId: string, role: string, subagent: string | null): string {
  return `${messageId}\u0000${role}\u0000${subagent ?? ""}`;
}






export interface TurnUsagePoint {
  eventId: string;
  ts: string;
  used: number;
  size: number | null;
  cost: { amount: number; currency: string } | null;
}


export interface HumanRequestRecord {
  requestId: string;
  kind: string;
  title: string;
  description: string;
  options: string[];

  ts: string;

  subagent: string | null;
  /** Job that issued the request; null only for history from an older server. */
  jobId: string | null;



  closedAt: string | null;
}


export interface TurnTimeline {
  turn: Turn;

  jobs: Job[];
  /** Latest live update order for each job. */
  liveJobUpdateOrders?: Record<string, number>;
  /** Latest live update order for a job that was or is waiting for a human. */
  liveWaitJobUpdateOrder?: number;
  /** Start order of the latest complete job snapshot request. */
  jobSnapshotStartedOrder?: number;

  messages: MessageItem[];

  toolCalls: ToolCall[];

  live: Record<string, LiveMessage>;
  /** Retained message chunks in arrival order, capped for bounded rendering. */
  visualChunks?: VisualChunk[];
  /** Message identities that have received at least one real chunk, retained beyond the render cap. */
  visualChunkHistory?: Record<string, true>;
  /** Completed Visual records delivered by the active connection, keyed by record identifier. */
  liveRecordIds?: Record<string, true>;

  humanRequestId: string | null;

  humanRequests: HumanRequestRecord[];

  usage: TurnUsagePoint[];

  artifacts: Artifact[] | null;

  transitions: TransitionRecord[] | null;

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








export interface DeclaredWaitView {
  turnId: string;
  jobId: string;
  stepId: string | null;

  requestId: string | null;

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


export interface SessionTimeline {
  turns: Record<string, TurnTimeline>;

  order: string[];

  queue: QueueItem[];
}


export function emptyTimeline(): SessionTimeline {
  return { turns: {}, order: [], queue: [] };
}


const TOOL_TERMINAL = new Set(["completed", "failed", "cancelled"]);

export function isToolTerminal(status: string): boolean {
  return TOOL_TERMINAL.has(status);
}


const JOB_TERMINAL = new Set(["completed", "failed", "cancelled"]);

export function isJobTerminal(status: string): boolean {
  return JOB_TERMINAL.has(status);
}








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



  if (isTerminalStatus(turn.status) && entry.toolCalls.some((item) => !isToolTerminal(item.status))) {
    const endedAt = turn.finished_at ?? null;
    entry.toolCalls = entry.toolCalls.map((item) =>
      isToolTerminal(item.status)
        ? item
        : { ...item, status: "cancelled", ended_at: item.ended_at ?? endedAt },
    );
  }
  const turns = { ...state.turns, [turn.turn_id]: entry };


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


  const live = { ...turnEntry.live };
  delete live[liveKey(message.message_id, message.role, message.subagent)];
  return { ...state, turns: { ...state.turns, [message.turn_id]: { ...turnEntry, messages, live } } };
}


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



    started_at: (data.started_at as string | null) ?? null,
    ended_at: (data.ended_at as string | null) ?? null,


    raw: data.raw ?? null,
  };
}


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



    const target =
      typeof frameTurnId === "string" && state.turns[frameTurnId]
        ? frameTurnId
        : latestOpenTurn(state);
    if (!target) {
      return state;
    }
    const entry = state.turns[target];

    const humanRequests = entry.humanRequests.some((item) => item.requestId === record.requestId)
      ? entry.humanRequests
      : [...entry.humanRequests, record];
    return {
      ...state,
      turns: { ...state.turns, [target]: { ...entry, humanRequestId: record.requestId, humanRequests } },
    };
  }
  if (event.event === "human_request_closed") {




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











export function toolUsageFor(
  usage: TurnUsagePoint[],
  tool: Pick<ToolCall, "started_at">,
): { used: number; stepDelta: number | null; cost: TurnUsagePoint["cost"] } | null {
  if (!tool.started_at || usage.length === 0) {
    return null;
  }
  const sorted = [...usage].sort((a, b) => a.ts.localeCompare(b.ts));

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




function subagentLabelOfParent(tool: ToolCall): string | null {
  const raw = tool.raw as { rawInput?: { description?: unknown } } | null | undefined;
  const description = raw?.rawInput?.description;
  return typeof description === "string" && description.trim() !== "" ? description : null;
}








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

  const settledToolCalls = settleSubagentCallsOfFinishedParent(toolCalls, withTime);
  return { ...state, turns: { ...state.turns, [turnId]: { ...entry, toolCalls: settledToolCalls } } };
}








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


export function setToolCalls(state: SessionTimeline, turnId: string, toolCalls: ToolCall[]): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry) {
    return state;
  }
  return { ...state, turns: { ...state.turns, [turnId]: { ...entry, toolCalls } } };
}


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


export function setTransitions(state: SessionTimeline, turnId: string, transitions: TransitionRecord[]): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry) {
    return state;
  }
  return { ...state, turns: { ...state.turns, [turnId]: { ...entry, transitions } } };
}


export function setQueue(state: SessionTimeline, items: QueueItem[]): SessionTimeline {
  return { ...state, queue: [...items] };
}


export function toggleCollapsed(state: SessionTimeline, turnId: string): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry) {
    return state;
  }
  return { ...state, turns: { ...state.turns, [turnId]: { ...entry, collapsed: !entry.collapsed } } };
}



export function expandCollapsed(state: SessionTimeline, turnId: string): SessionTimeline {
  const entry = state.turns[turnId];
  if (!entry || !entry.collapsed) {
    return state;
  }
  return { ...state, turns: { ...state.turns, [turnId]: { ...entry, collapsed: false } } };
}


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




export interface SummaryLine {
  text: string;
  tone: "primary" | "dim" | "accent";
}














export interface ExecutionRow {
  lines: SummaryLine[];

  detailAction: string | null;
}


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


//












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


export type TimelineNode =
  | TimelineEvent
  | { type: "subagent_group"; key: string; sortTime: string; name: string; children: TimelineEvent[] };

export interface VerdictRender {

  matched: number | null;

  rule: { when: string; to: string } | null;
  nextStepId: string | null;
}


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




    if (message.role === "user" && (message.origin === "podium" || message.origin === "human")) {
      events.push({ type: "user_input", key: `u${message.id}`, sortTime: message.started_at, subagent: null, message });
      continue;
    }
    if (message.role === "reasoning" || message.role === "assistant") {
      const common = { key: `m${message.id}`, sortTime: message.started_at, subagent: message.subagent };
      if (message.role === "reasoning") {




        if ((message.text ?? "").trim() !== "") {
          events.push({
            type: "thinking",
            ...common,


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


    if (!artifact.content) {
      continue;
    }
    events.push({ type: "artifact", key: `a${artifact.name}`, sortTime: artifact.created_at, subagent: null, artifact });
  }

  for (const record of (entry.transitions ?? [])) {
    events.push({ type: "verdict", key: `v${record.id}`, sortTime: record.created_at, subagent: null, verdict: verdictRender(record) });
  }

  events.sort(compareNodes);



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


export interface TimelineSegment {

  header: Extract<TimelineEvent, { type: "job_header" }> | null;
  nodes: TimelineNode[];
}










export function assembleSegments(entry: TurnTimeline): TimelineSegment[] {
  const nodes = assemble(entry);
  const templateTurn = entry.turn.template_name != null;
  const stepJobs = entry.jobs.filter((job) => job.kind === "step");
  if (!templateTurn && stepJobs.length <= 1) {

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




  if (record.closedAt) {
    return "closed";
  }
  if (!isTerminalStatus(entry.turn.status)) {
    // A restarted job can only count as answered when its own human response was stored.
    if (entry.turn.error_code === "server_restarted") {
      return humanResponseAt(entry, record) ? "answered" : "cancelled";
    }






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



function fileOwningJob(startedAt: string, stepJobs: Job[]): Job | null {
  let owner: Job | null = null;
  for (const job of stepJobs) {
    const start = job.started_at ?? job.created_at;
    const end = job.finished_at ?? "9999";
    if (start <= startedAt && startedAt <= end) {
      owner = job;
    } else if (start <= startedAt && !job.finished_at) {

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




export interface FoldInfo {

  index: number;
  status: string;
  jobCount: number;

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




export interface FileRow {
  path: string;

  jobOrdinal: number | null;

  added: number | null;
  removed: number | null;

  outsideRoot: boolean;
}


export const FILE_ACTIONS = new Set(["write_file", "edit_file", "delete_file", "move_file"]);









import { isPlausibleFilePath } from "../../../lib/filePaths";

export { isPlausibleFilePath };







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


    const owner = tool.started_at ? fileOwningJob(tool.started_at, stepJobs) : null;
    for (const target of targets) {

      if (target === workdir || target === workdir.replace(/\/+$/, "")) {
        continue;
      }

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


export function extractContentText(content: unknown): string {
  if (typeof content === "string") {
    return content;
  }
  if (Array.isArray(content)) {
    return content.map(extractChunkText).join("");
  }
  return extractChunkText(content);
}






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
