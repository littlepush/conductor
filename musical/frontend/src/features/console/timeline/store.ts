// S2 时间线的 zustand store（方案 §4.4「时间线」：会话打开期间的活动数据以
// turn 为组按序平铺 + selector 细粒度订阅；流式高频更新只重渲染受影响行）。
//
// 职责：
// - 帧入口 ingestFrame：会话数据通道（lib/ws/client.ts 五帧）推给本 store；
// - REST 补齐：turn 帧到达时拉该 turn 的 jobs / tool_calls（历史会话没有
//   job 帧）；turn 或 step job 到终态时拉 artifacts / transitions；
// - 时钟：running / waiting 的 elapsed 每秒跳动，fixture 态可冻结（像素对比
//   的确定性状态，见 dev/fixtures）；
// - 会话切换 / 关闭时整组丢弃（内存结构，不持久化）。

import { create } from "zustand";

import { listJobs, listArtifacts, listTransitions } from "../../../lib/api/turns";
import type { Job, QueueItem, ServerEntry } from "../../../lib/api/types";
import type { ClientFrame } from "../../../lib/ws/frames";
import {
  applyFrame,
  emptyTimeline,
  expandCollapsed,
  isJobTerminal,
  isTerminalStatus,
  seedTurn,
  setArtifacts,
  setJobs,
  setQueue,
  setTransitions,
  toggleCollapsed,
  type SessionTimeline,
  type TurnTimeline,
} from "./model";

/** 右栏点击发出的一次性定位请求内容（turn 组 / job 分段头两种目标）。 */
export interface LocateRequest {
  kind: "turn" | "job";
  /** turn_id 或 job_id（按 kind 解释） */
  id: string;
  /** 请求时刻毫秒（消费方按 TTL 判定有效性） */
  at: number;
}

interface EnrichOptions {
  force: boolean;
  live: boolean;
  markEnriched: boolean;
  settleForJobIds?: string[];
}

interface TimelineStoreState {
  /** key = `${serverId}/${sessionId}` */
  sessions: Record<string, SessionTimeline>;
  /** 已补齐 REST 详情的 turn（`${serverId}/${sessionId}/${turnId}`，jobs/tool_calls） */
  hydrated: Record<string, true>;
  /** 已拉产物/转移的 turn */
  enriched: Record<string, true>;
  /** jobs 补拉进行中的 turn（防并发重复拉取；true/false = 在拉/空闲） */
  inflight: Record<string, boolean>;
  /**
   * 产物/转移补拉进行中的 turn（true/false = 在拉/空闲）。与 jobs 补拉的
   * inflight 分开：turn 终态帧会同时触发两条补拉（jobs 补齐 + 产物强制重拉），
   * 共用一个标记会把后触发的挡掉（#107）。
   */
  enrichInflight: Record<string, boolean>;
  /** The latest request received while an artifact and transition request is running. */
  enrichQueued: Record<string, EnrichOptions>;
  /** fixture 冻结时钟（毫秒时间戳）；null = 真实时钟（用 clock 字段） */
  nowOverride: number | null;
  /** 真实时钟的当前值：running / waiting 的 elapsed 每秒跳动由它驱动 */
  clock: number;
  /** UI 默认值提示（fixture 种子用；真实态恒空）：卡的折叠、工具行展开、菜单开等 */
  uiHints: UiHints;
  /**
   * 右栏 TURN / FILES 页签的选中 turn（key = `${serverId}/${sessionId}`）。
   * 缺省（未选或选中 turn 已不在列表）回退最新 turn；用户选过历史 turn 后
   * 新 turn 到达不打断（只有选中的是原最新 turn 或未选时才跟随新 turn）。
   */
  selection: Record<string, string>;
  /**
   * 一次性定位请求（右栏 turn / job 行点击 → 左侧时间线滚动定位；
   * key = `${serverId}/${sessionId}`，值 = 请求内容 + 请求时刻毫秒）。
   * 由该实例自己的 Timeline 消费：在自己的滚动视口内查询目标元素滚动，
   * 不碰其他（含隐藏）实例的 DOM（设计方案 §4.2，修复 document.querySelector
   * 全局查询在多实例下可能命中隐藏实例的问题）。
   */
  locateRequests: Record<string, LocateRequest>;
  /**
   * 请求贴底跟随的一次性信号（key = `${serverId}/${sessionId}`，值 = 请求
   * 时刻毫秒）。两个来源：
   * - 发送方（空白草稿首发成功后跳转到新建会话页，新 Timeline 实例挂载时
   *   首帧填充属于「用户刚发送」场景）；
   * - 历史会话首次装载（2026-11-03 用户反馈：打开会话应直接落在最新 turn，
   *   历史详情按滚动逐步补齐——turn 列表批量入栈时 0→N 填充即发此信号）。
   * 请求 10 秒过期（导航失败等异常路径下不会残留并影响之后同 key 的打开）。
   */
  followRequests: Record<string, number>;

  ingestFrame: (server: ServerEntry, sessionId: string, frame: ClientFrame) => void;
  /**
   * 批量入栈（历史装载通道用）：整批帧折完全部提交一次 store——此前逐帧
   * 提交，一次历史装载几千帧就是几千次全量订阅者重渲染，装载慢的大头。
   * 侧效果收敛为批末一次：新 turn 只对批内最新 turn 触发 jobs 补拉（历史
   * turn 的详情由视口懒加载驱动，见 client.ensureTurnHistory）。
   */
  ingestFrames: (server: ServerEntry, sessionId: string, frames: ClientFrame[]) => void;
  hydrateTurn: (server: ServerEntry, sessionId: string, turnId: string) => void;
  toggleTurn: (serverId: string, sessionId: string, turnId: string) => void;
  /** 展开指定 turn（幂等，不反转折叠态）：右栏点击定位前确保目标内容可见 */
  expandTurn: (serverId: string, sessionId: string, turnId: string) => void;
  /** 点击时间线 turn 组头选中该 turn（右栏随之切换） */
  selectTurn: (serverId: string, sessionId: string, turnId: string) => void;
  /** 发送方请求目标会话贴底跟随（见 followRequests 注释） */
  requestFollow: (serverId: string, sessionId: string) => void;
  /** 消费贴底跟随请求（一次性，命中即清除）；过期 / 不存在返回 false */
  consumeFollowRequest: (serverId: string, sessionId: string) => boolean;
  /** 右栏点击发出一次性定位请求（见 locateRequests 注释） */
  requestLocate: (serverId: string, sessionId: string, kind: LocateRequest["kind"], id: string) => void;
  /** 消费定位请求（一次性，命中即清除）；过期 / 不存在返回 null */
  consumeLocateRequest: (serverId: string, sessionId: string) => LocateRequest | null;
  resetSession: (serverId: string, sessionId: string) => void;
  setNowOverride: (ts: number | null) => void;
  /** fixture 种子：整组写入一个会话时间线 + UI 默认值 */
  seedSession: (
    serverId: string,
    sessionId: string,
    turns: TurnTimeline[],
    queue: QueueItem[],
    hints?: Partial<UiHints>,
  ) => void;
}

/** UI 默认值提示（仅 fixture 种子写入；真实会话恒为空值）。 */
export interface UiHints {
  /** 收起的 job 卡（job_id） */
  collapsedJobs: string[];
  /** 展开的 tool_call 行（tool_call_id） */
  expandedTools: string[];
  /**
   * 默认展开的 thinking 行（时间线节点键，`m<消息id>` / `live<message_id>`，
   * 与 assemble 的节点键同口径）。thinking 正文真实态默认收起（2026-11-03
   * 用户反馈：推理正文太长，默认整段展开影响阅读）；测试数据（?fixture=
   * 参数激活的固定数据态）按定稿图逐块固定展开状态（S2 基准 / S2.2 的
   * clara thinking 为展开演示）。
   */
  expandedThinking: string[];
  /** 会话头 ⋯ 菜单默认展开 */
  menuOpen: boolean;
  /** 右栏默认页签 */
  inspectorTab: "turn" | "files";
  /** 时间线产物行用下载图标的产物名（其余用预览 👁） */
  downloadArtifacts: string[];
}

const EMPTY_HINTS: UiHints = {
  collapsedJobs: [],
  expandedTools: [],
  expandedThinking: [],
  menuOpen: false,
  inspectorTab: "turn",
  downloadArtifacts: [],
};

function sessionKey(serverId: string, sessionId: string): string {
  return `${serverId}/${sessionId}`;
}

function turnKey(serverId: string, sessionId: string, turnId: string): string {
  return `${serverId}/${sessionId}/${turnId}`;
}

type TimelineSet = (partial: Partial<TimelineStoreState>) => void;
type TimelineGet = () => TimelineStoreState;

/**
 * 帧入栈的公共内核（ingestFrame / ingestFrames 共用）：整批折完一次提交。
 * live=true（WS 实时帧，逐帧调用）保持既有侧效果口径——每个新 turn 到达
 * 即补拉 jobs；live=false（历史装载批量帧）把补拉收敛到批内最新 turn——
 * 历史 turn 的详情由视口懒加载驱动（Timeline 的 IntersectionObserver →
 * client.ensureTurnHistory），打开会话不再全量拉二十二个 turn 的详情。
 */
function ingestFramesInternal(
  get: TimelineGet,
  set: TimelineSet,
  server: ServerEntry,
  sessionId: string,
  frames: ClientFrame[],
  { live }: { live: boolean },
): void {
  if (frames.length === 0) {
    return;
  }
  const key = sessionKey(server.id, sessionId);
  const current = get().sessions[key] ?? emptyTimeline();
  const previousLast = current.order[current.order.length - 1] ?? null;
  const firstFill = current.order.length === 0;
  let next = current;
  // turn 从非终态翻到终态的时刻（折帧过程中逐帧看前一状态）：实时路径的
  // 产物拉取被第一个 step 终态锁定过一次，后续步骤 / formatter 的产物那时
  // 还没写入，终态必须强制重拉一次，否则实时渲染的产物数据永远陈旧（#107）
  const reachedTerminal: string[] = [];
  for (const frame of frames) {
    if (frame.frame === "turn") {
      const before = next.turns[frame.turn.turn_id]?.turn.status;
      if (before !== undefined && !isTerminalStatus(before) && isTerminalStatus(frame.turn.status)) {
        reachedTerminal.push(frame.turn.turn_id);
      }
    }
    next = applyFrame(next, frame, { live });
  }
  if (next === current) {
    return;
  }
  set({ sessions: { ...get().sessions, [key]: next } });

  const newLast = next.order[next.order.length - 1] ?? null;
  if (newLast && newLast !== previousLast) {
    const selected = get().selection[key];
    if (!selected || selected === previousLast) {
      set({ selection: { ...get().selection, [key]: newLast } });
    }
    // 首次填充（打开会话，turn 列表整批到达）：请求贴底——用户要落在最新
    // turn，历史详情随后按滚动逐步补齐（2026-11-03 用户反馈的装载形态）
    if (firstFill) {
      set({ followRequests: { ...get().followRequests, [key]: Date.now() } });
    }
  }

  // REST 补齐触发：live 模式逐帧（新 turn 到达 → jobs）；批量模式收敛到
  // 批内出现过的最新 turn（其余 turn 的 jobs 由懒加载补）
  const turnFrames = frames.filter((frame) => frame.frame === "turn");
  if (live) {
    for (const frame of turnFrames) {
      get().hydrateTurn(server, sessionId, (frame as { turn: { turn_id: string } }).turn.turn_id);
    }
  } else if (turnFrames.length > 0 && newLast) {
    get().hydrateTurn(server, sessionId, newLast);
  }
  for (const frame of frames) {
    if (frame.frame === "job") {
      maybeEnrich(set, get, server, sessionId, frame.job.turn_id, frame.job, live);
    }
  }
  for (const turnId of reachedTerminal) {
    enrichTurn(set, get, server, sessionId, turnId, {
      force: true,
      live,
      markEnriched: true,
    });
  }
}

/** 当前时钟：fixture 冻结时钟优先，否则用 store 里每秒跳动的真实时钟。 */
export function timelineNow(state: { nowOverride: number | null; clock: number }): number {
  return state.nowOverride ?? state.clock;
}

/** 一次性请求（贴底跟随 / 右栏定位共用）的有效期：写入后在该时限内被实例消费才生效。 */
const FOLLOW_REQUEST_TTL_MS = 10_000;

export const useTimelineStore = create<TimelineStoreState>((set, get) => ({
  sessions: {},
  hydrated: {},
  enriched: {},
  inflight: {},
  enrichInflight: {},
  enrichQueued: {},
  nowOverride: null,
  clock: Date.now(),
  uiHints: EMPTY_HINTS,
  selection: {},
  followRequests: {},
  locateRequests: {},

  ingestFrame: (server, sessionId, frame) => {
    ingestFramesInternal(get, set, server, sessionId, [frame], { live: true });
  },

  ingestFrames: (server, sessionId, frames) => {
    ingestFramesInternal(get, set, server, sessionId, frames, { live: false });
  },

  hydrateTurn: (server, sessionId, turnId) => {
    const key = turnKey(server.id, sessionId, turnId);
    if (get().hydrated[key] || get().inflight[key]) {
      return;
    }
    set({ inflight: { ...get().inflight, [key]: true } });
    void (async () => {
      try {
        // 只拉 jobs：tool_calls 与 human_request 已由事件帧重放交付
        // （client.syncTurn 逐页交付同样的 baton 事件），2026-11-03 去除重复拉取
        const jobs = await listJobs(server, sessionId, turnId);
        const sessionKeyFull = sessionKey(server.id, sessionId);
        const current = get().sessions[sessionKeyFull] ?? emptyTimeline();
        const next = setJobs(current, turnId, jobs.items);
        set({
          sessions: { ...get().sessions, [sessionKeyFull]: next },
          hydrated: { ...get().hydrated, [key]: true },
          inflight: { ...get().inflight, [key]: false },
        });
        // 整个 turn 仍在运行或等待时，已完成步骤也可能保存了产物。
        // 历史加载不会重放 job 帧，因此这里与实时步骤完成共用加载逻辑。
        for (const job of next.turns[turnId].jobs) {
          maybeEnrich(set, get, server, sessionId, turnId, job, false);
        }
      } catch {
        set({ inflight: { ...get().inflight, [key]: false } });
      }
    })();
  },

  toggleTurn: (serverId, sessionId, turnId) => {
    const key = sessionKey(serverId, sessionId);
    const current = get().sessions[key];
    if (!current) {
      return;
    }
    set({ sessions: { ...get().sessions, [key]: toggleCollapsed(current, turnId) } });
  },

  expandTurn: (serverId, sessionId, turnId) => {
    const key = sessionKey(serverId, sessionId);
    const current = get().sessions[key];
    if (!current) {
      return;
    }
    set({ sessions: { ...get().sessions, [key]: expandCollapsed(current, turnId) } });
  },

  selectTurn: (serverId, sessionId, turnId) => {
    const key = sessionKey(serverId, sessionId);
    set({ selection: { ...get().selection, [key]: turnId } });
  },

  requestFollow: (serverId, sessionId) => {
    const key = sessionKey(serverId, sessionId);
    set({ followRequests: { ...get().followRequests, [key]: Date.now() } });
  },

  consumeFollowRequest: (serverId, sessionId) => {
    const key = sessionKey(serverId, sessionId);
    const requestedAt = get().followRequests[key];
    const next = { ...get().followRequests };
    delete next[key];
    set({ followRequests: next });
    return requestedAt !== undefined && Date.now() - requestedAt <= FOLLOW_REQUEST_TTL_MS;
  },

  requestLocate: (serverId, sessionId, kind, id) => {
    const key = sessionKey(serverId, sessionId);
    set({ locateRequests: { ...get().locateRequests, [key]: { kind, id, at: Date.now() } } });
  },

  consumeLocateRequest: (serverId, sessionId) => {
    const key = sessionKey(serverId, sessionId);
    const request = get().locateRequests[key];
    const next = { ...get().locateRequests };
    delete next[key];
    set({ locateRequests: next });
    if (!request || Date.now() - request.at > FOLLOW_REQUEST_TTL_MS) {
      return null;
    }
    return request;
  },

  resetSession: (serverId, sessionId) => {
    const key = sessionKey(serverId, sessionId);
    const sessions = { ...get().sessions };
    delete sessions[key];
    const selection = { ...get().selection };
    delete selection[key];
    // 贴底跟随请求一并清（实例关闭后请求无消费方，残留会影响同 key 的后续打开）
    const followRequests = { ...get().followRequests };
    delete followRequests[key];
    // 定位请求同理：实例卸载后无消费方，随实例一起清
    const locateRequests = { ...get().locateRequests };
    delete locateRequests[key];
    // 同会话的补拉缓存（hydrated / enriched / inflight / enrichInflight，
    // 键 = server/session/turn 前缀）一并清掉：页面内关闭再打开同一会话时，
    // hydrateTurn 会因缓存已置位跳过 jobs / tool_calls 补拉，时间线 job 卡与
    // 右栏 JOBS 为空（hugo 走查复现）
    const prefix = `${key}/`;
    const hydrated: Record<string, true> = {};
    for (const [cacheKey, flag] of Object.entries(get().hydrated)) {
      if (!cacheKey.startsWith(prefix)) hydrated[cacheKey] = flag;
    }
    const enriched: Record<string, true> = {};
    for (const [cacheKey, flag] of Object.entries(get().enriched)) {
      if (!cacheKey.startsWith(prefix)) enriched[cacheKey] = flag;
    }
    const inflight: Record<string, boolean> = {};
    for (const [cacheKey, flag] of Object.entries(get().inflight)) {
      if (!cacheKey.startsWith(prefix)) inflight[cacheKey] = flag;
    }
    const enrichInflight: Record<string, boolean> = {};
    for (const [cacheKey, flag] of Object.entries(get().enrichInflight)) {
      if (!cacheKey.startsWith(prefix)) enrichInflight[cacheKey] = flag;
    }
    const enrichQueued: Record<string, EnrichOptions> = {};
    for (const [cacheKey, request] of Object.entries(get().enrichQueued)) {
      if (!cacheKey.startsWith(prefix)) enrichQueued[cacheKey] = request;
    }
    set({
      sessions,
      selection,
      followRequests,
      locateRequests,
      hydrated,
      enriched,
      inflight,
      enrichInflight,
      enrichQueued,
    });
  },

  setNowOverride: (ts) => {
    if (get().nowOverride !== ts) {
      set({ nowOverride: ts });
    }
  },

  seedSession: (serverId, sessionId, turns, queue, hints) => {
    let timeline = emptyTimeline();
    for (const turn of turns) {
      timeline = seedTurn(timeline, turn);
    }
    timeline = setQueue(timeline, queue);
    const seedKey = sessionKey(serverId, sessionId);
    set({
      sessions: { ...get().sessions, [seedKey]: timeline },
      hydrated: {},
      enriched: {},
      enrichInflight: {},
      enrichQueued: {},
      uiHints: hints ? { ...EMPTY_HINTS, ...hints } : EMPTY_HINTS,
      // 选中回退最新 turn：显式置最新，避免同 key 旧选中残留（fixture 确定性）
      selection: { ...get().selection, [seedKey]: timeline.order[timeline.order.length - 1] ?? "" },
    });
  },
}));

type Set = (partial: Partial<TimelineStoreState>) => void;
type Get = () => TimelineStoreState;

async function listAllTransitions(
  server: ServerEntry,
  sessionId: string,
  turnId: string,
): ReturnType<typeof listTransitions> {
  const first = await listTransitions(server, sessionId, turnId);
  const items = [...first.items];
  let total = typeof first.total === "number" ? first.total : items.length;
  while (items.length < total) {
    const page = await listTransitions(server, sessionId, turnId, {
      limit: 1_000,
      offset: items.length,
    });
    if (page.items.length === 0) {
      break;
    }
    items.push(...page.items);
    total = Math.max(total, page.total);
  }
  return { items, total };
}

/**
 * Fetch artifacts and transitions for a turn. A standard terminal step marks
 * the result as enriched, while formatter and turn completion force a newer
 * read. Requests received during an active read are combined into one later
 * read so sub-template identity and final records are not dropped.
 */
function enrichTurn(
  set: Set,
  get: Get,
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  options: EnrichOptions,
): void {
  const { force, live, markEnriched, settleForJobIds = [] } = options;
  const key = turnKey(server.id, sessionId, turnId);
  if (!force && get().enriched[key]) {
    return;
  }
  if (get().enrichInflight[key]) {
    const current = get().enrichQueued[key];
    const mergedSettleForJobIds = [
      ...new Set([
        ...(current?.settleForJobIds ?? []),
        ...settleForJobIds,
      ]),
    ];
    const queued = current
      ? {
          force: current.force || force,
          live: current.live || live,
          markEnriched: current.markEnriched || markEnriched,
          ...(mergedSettleForJobIds.length > 0
            ? { settleForJobIds: mergedSettleForJobIds }
            : {}),
        }
      : options;
    set({ enrichQueued: { ...get().enrichQueued, [key]: queued } });
    return;
  }
  set({ enrichInflight: { ...get().enrichInflight, [key]: true } });
  void (async () => {
    try {
      // The terminal job frame can arrive before its artifacts and transition
      // are saved. The server saves artifacts before the completed transition,
      // so read every transition page first and fetch artifacts only after the
      // target transition exists. Keep checking while the turn remains live;
      // the interval grows to limit requests during long post-processing.
      let retryDelay = 50;
      for (;;) {
        if (settleForJobIds.length === 0) {
          const [artifacts, transitions] = await Promise.all([
            listArtifacts(server, sessionId, turnId),
            listAllTransitions(server, sessionId, turnId),
          ]);
          const sessionKeyFull = sessionKey(server.id, sessionId);
          const current = get().sessions[sessionKeyFull] ?? emptyTimeline();
          let next = setArtifacts(current, turnId, artifacts.items, live);
          next = setTransitions(next, turnId, transitions.items);
          set({
            sessions: { ...get().sessions, [sessionKeyFull]: next },
            ...(markEnriched
              ? { enriched: { ...get().enriched, [key]: true as const } }
              : {}),
          });
          break;
        }

        const transitions = await listAllTransitions(server, sessionId, turnId);
        const sessionKeyFull = sessionKey(server.id, sessionId);
        const current = get().sessions[sessionKeyFull];
        const entry = current?.turns[turnId];
        if (!current || !entry) {
          break;
        }
        set({
          sessions: {
            ...get().sessions,
            [sessionKeyFull]: setTransitions(current, turnId, transitions.items),
          },
        });
        const settledJobIds = new Set(
          transitions.items.flatMap((record) => {
            const detail = record.detail && typeof record.detail === "object"
              ? record.detail as Record<string, unknown>
              : null;
            return detail?.job_status === "completed" ? [record.from_job_id] : [];
          }),
        );
        const settled = settleForJobIds.every((jobId) => settledJobIds.has(jobId));
        if (!settled && !isTerminalStatus(entry.turn.status)) {
          await new Promise((resolve) => setTimeout(resolve, retryDelay));
          retryDelay = Math.min(retryDelay * 2, 5_000);
          continue;
        }

        const artifacts = await listArtifacts(server, sessionId, turnId);
        const latest = get().sessions[sessionKeyFull];
        if (!latest?.turns[turnId]) {
          break;
        }
        let next = setArtifacts(latest, turnId, artifacts.items, live);
        next = setTransitions(next, turnId, transitions.items);
        set({
          sessions: { ...get().sessions, [sessionKeyFull]: next },
          ...(markEnriched
            ? { enriched: { ...get().enriched, [key]: true as const } }
            : {}),
        });
        break;
      }
    } catch {
      // A queued request still runs after a failed request, so a later state change can recover.
    } finally {
      const queued = get().enrichQueued[key];
      const enrichQueued = { ...get().enrichQueued };
      delete enrichQueued[key];
      set({
        enrichInflight: { ...get().enrichInflight, [key]: false },
        enrichQueued,
      });
      if (queued) {
        enrichTurn(set, get, server, sessionId, turnId, queued);
      }
    }
  })();
}

/**
 * Read sub-template identity when an internal job starts, and read artifacts
 * and transitions when a step or formatter reaches a terminal state.
 */
function maybeEnrich(
  set: Set,
  get: Get,
  server: ServerEntry,
  sessionId: string,
  turnId: string,
  job: Job,
  live: boolean,
): void {
  const entry = get().sessions[sessionKey(server.id, sessionId)]?.turns[turnId];
  const isSubTemplateParent = job.step_type === "sub_template"
    || job.kind === "sub_template"
    || job.provider === "sub_template";
  const unresolvedRunningCall = entry?.jobs.some((candidate) => {
    const candidateIsParent = candidate.step_type === "sub_template"
      || candidate.kind === "sub_template"
      || candidate.provider === "sub_template";
    if (!candidateIsParent || candidate.status !== "running") return false;
    return !(entry.transitions ?? []).some((record) => {
      if (record.from_job_id !== candidate.job_id) return false;
      const detail = record.detail && typeof record.detail === "object"
        ? record.detail as Record<string, unknown>
        : null;
      return typeof detail?.sub_call === "string";
    });
  }) ?? false;
  if (!isSubTemplateParent && unresolvedRunningCall) {
    enrichTurn(set, get, server, sessionId, turnId, {
      force: true,
      live,
      markEnriched: false,
    });
  }
  if (!isJobTerminal(job.status)) {
    return;
  }
  if (job.kind === "formatter" || isSubTemplateParent) {
    const formatterParent = job.kind === "formatter"
      ? [...(entry?.jobs ?? [])].reverse().find((candidate) => (
          candidate.kind === "step"
          && candidate.step_id === job.step_id
          && candidate.iteration === job.iteration
          && (candidate.seq ?? -1) < (job.seq ?? Number.MAX_SAFE_INTEGER)
        ))
      : null;
    const settleForJobId = job.status === "completed"
      ? isSubTemplateParent ? job.job_id : formatterParent?.job_id
      : null;
    enrichTurn(set, get, server, sessionId, turnId, {
      force: true,
      live,
      markEnriched: true,
      ...(live && settleForJobId ? { settleForJobIds: [settleForJobId] } : {}),
    });
    return;
  }
  if (job.kind === "step") {
    enrichTurn(set, get, server, sessionId, turnId, {
      force: false,
      live,
      markEnriched: true,
    });
  }
}
