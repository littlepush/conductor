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

import { listJobs, listToolCalls, listArtifacts, listTransitions, listEvents } from "../../../lib/api/turns";
import type { QueueItem, ServerEntry } from "../../../lib/api/types";
import type { BatonEvent, ClientFrame } from "../../../lib/ws/frames";
import {
  applyFrame,
  emptyTimeline,
  humanRequestFromEvent,
  isJobTerminal,
  isTerminalStatus,
  seedTurn,
  setArtifacts,
  setHumanRequests,
  setJobs,
  setQueue,
  setToolCalls,
  setTransitions,
  toggleCollapsed,
  type HumanRequestRecord,
  type SessionTimeline,
  type TurnTimeline,
} from "./model";

interface TimelineStoreState {
  /** key = `${serverId}/${sessionId}` */
  sessions: Record<string, SessionTimeline>;
  /** 已补齐 REST 详情的 turn（`${serverId}/${sessionId}/${turnId}`，jobs/tool_calls） */
  hydrated: Record<string, true>;
  /** 已拉产物/转移的 turn */
  enriched: Record<string, true>;
  /** 补拉进行中的 turn（防并发重复拉取；true/false = 在拉/空闲） */
  inflight: Record<string, boolean>;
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
   * 发送方请求贴底跟随的一次性信号（key = `${serverId}/${sessionId}`，值 = 请求
   * 时刻毫秒）。空白草稿首发成功后跳转到新建会话页，新 Timeline 实例挂载时
   * 首帧填充（0→1 turn）属于「用户刚发送」场景，应贴底跟随而不是从顶部开始；
   * 历史会话打开没有这个信号，维持顶部开始（S2 定稿图形态）。请求 10 秒过期
   * （导航失败等异常路径下不会残留并影响之后同 key 的历史打开）。
   */
  followRequests: Record<string, number>;

  ingestFrame: (server: ServerEntry, sessionId: string, frame: ClientFrame) => void;
  hydrateTurn: (server: ServerEntry, sessionId: string, turnId: string) => void;
  toggleTurn: (serverId: string, sessionId: string, turnId: string) => void;
  /** 点击时间线 turn 组头选中该 turn（右栏随之切换） */
  selectTurn: (serverId: string, sessionId: string, turnId: string) => void;
  /** 发送方请求目标会话贴底跟随（见 followRequests 注释） */
  requestFollow: (serverId: string, sessionId: string) => void;
  /** 消费贴底跟随请求（一次性，命中即清除）；过期 / 不存在返回 false */
  consumeFollowRequest: (serverId: string, sessionId: string) => boolean;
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

/** 当前时钟：fixture 冻结时钟优先，否则用 store 里每秒跳动的真实时钟。 */
export function timelineNow(state: { nowOverride: number | null; clock: number }): number {
  return state.nowOverride ?? state.clock;
}

/** 贴底跟随请求的有效期：请求写入后在该时限内被新实例挂载消费才生效。 */
const FOLLOW_REQUEST_TTL_MS = 10_000;

export const useTimelineStore = create<TimelineStoreState>((set, get) => ({
  sessions: {},
  hydrated: {},
  enriched: {},
  inflight: {},
  nowOverride: null,
  clock: Date.now(),
  uiHints: EMPTY_HINTS,
  selection: {},
  followRequests: {},

  ingestFrame: (server, sessionId, frame) => {
    const key = sessionKey(server.id, sessionId);
    const current = get().sessions[key] ?? emptyTimeline();
    const previousLast = current.order[current.order.length - 1] ?? null;
    const next = applyFrame(current, frame);
    if (next === current) {
      return;
    }
    set({ sessions: { ...get().sessions, [key]: next } });

    // 新 turn 到达：选中的是原最新 turn（或未选）→ 跟随切到新 turn；
    // 用户特意回看历史 turn 时不打断
    const newLast = next.order[next.order.length - 1] ?? null;
    if (newLast && newLast !== previousLast) {
      const selected = get().selection[key];
      if (!selected || selected === previousLast) {
        set({ selection: { ...get().selection, [key]: newLast } });
      }
    }

    // REST 补齐触发：新 turn 到达 → jobs/tool_calls；终态 → artifacts/transitions
    if (frame.frame === "turn") {
      get().hydrateTurn(server, sessionId, frame.turn.turn_id);
    }
    if (frame.frame === "job") {
      maybeEnrich(set, get, server, sessionId, frame.job.turn_id, frame.job);
    }
  },

  hydrateTurn: (server, sessionId, turnId) => {
    const key = turnKey(server.id, sessionId, turnId);
    if (get().hydrated[key] || get().inflight[key]) {
      return;
    }
    set({ inflight: { ...get().inflight, [key]: true } });
    void (async () => {
      try {
        const [jobs, toolCalls, events] = await Promise.all([
          listJobs(server, sessionId, turnId),
          listToolCalls(server, sessionId, turnId),
          // 提问记录历史重放（events 的 payload = baton 信封原样）：
          // 只取 human_request 事件登记提问原文，提问行在历史 turn 也能回看
          listEvents(server, sessionId, turnId, 0).catch(() => ({ items: [] })),
        ]);
        const humanRequests = events.items
          .map((stored) => {
            // events 接口的 payload = baton 信封原样（api.md §5）；字段缺时从外层条目补
            const envelope = { ...(stored.payload as Record<string, unknown>), event: stored.event, event_id: stored.event_id, ts: stored.ts };
            return humanRequestFromEvent(envelope as BatonEvent);
          })
          .filter((record): record is HumanRequestRecord => record !== null);
        const sessionKeyFull = sessionKey(server.id, sessionId);
        const current = get().sessions[sessionKeyFull] ?? emptyTimeline();
        let next = setJobs(current, turnId, jobs.items);
        next = setToolCalls(next, turnId, toolCalls.items);
        next = setHumanRequests(next, turnId, humanRequests);
        set({
          sessions: { ...get().sessions, [sessionKeyFull]: next },
          hydrated: { ...get().hydrated, [key]: true },
          inflight: { ...get().inflight, [key]: false },
        });
        // 已终态的 turn（历史）立即补产物/转移
        const entry = next.turns[turnId];
        if (entry && isTerminalStatus(entry.turn.status)) {
          for (const job of entry.jobs) {
            maybeEnrich(set, get, server, sessionId, turnId, job);
          }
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

  resetSession: (serverId, sessionId) => {
    const key = sessionKey(serverId, sessionId);
    const sessions = { ...get().sessions };
    delete sessions[key];
    const selection = { ...get().selection };
    delete selection[key];
    // 贴底跟随请求一并清（实例关闭后请求无消费方，残留会影响同 key 的后续打开）
    const followRequests = { ...get().followRequests };
    delete followRequests[key];
    // 同会话的补拉缓存（hydrated / enriched / inflight，键 = server/session/turn 前缀）
    // 一并清掉：页面内关闭再打开同一会话时，hydrateTurn 会因缓存已置位跳过
    // jobs / tool_calls 补拉，时间线 job 卡与右栏 JOBS 为空（hugo 走查复现）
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
    set({ sessions, selection, followRequests, hydrated, enriched, inflight });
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
      uiHints: hints ? { ...EMPTY_HINTS, ...hints } : EMPTY_HINTS,
      // 选中回退最新 turn：显式置最新，避免同 key 旧选中残留（fixture 确定性）
      selection: { ...get().selection, [seedKey]: timeline.order[timeline.order.length - 1] ?? "" },
    });
  },
}));

type Set = (partial: Partial<TimelineStoreState>) => void;
type Get = () => TimelineStoreState;

/** step job 到终态 → 拉该 turn 的产物与转移评估（幂等）。 */
function maybeEnrich(set: Set, get: Get, server: ServerEntry, sessionId: string, turnId: string, job: {
  kind: string;
  status: string;
}): void {
  if (job.kind !== "step" || !isJobTerminal(job.status)) {
    return;
  }
  const key = turnKey(server.id, sessionId, turnId);
  if (get().enriched[key] || get().inflight[key]) {
    return;
  }
  set({ inflight: { ...get().inflight, [key]: true } });
  void (async () => {
    try {
      const [artifacts, transitions] = await Promise.all([
        listArtifacts(server, sessionId, turnId),
        listTransitions(server, sessionId, turnId),
      ]);
      const sessionKeyFull = sessionKey(server.id, sessionId);
      const current = get().sessions[sessionKeyFull] ?? emptyTimeline();
      let next = setArtifacts(current, turnId, artifacts.items);
      next = setTransitions(next, turnId, transitions.items);
      set({
        sessions: { ...get().sessions, [sessionKeyFull]: next },
        enriched: { ...get().enriched, [key]: true },
        inflight: { ...get().inflight, [key]: false },
      });
    } catch {
      set({ inflight: { ...get().inflight, [key]: false } });
    }
  })();
}
