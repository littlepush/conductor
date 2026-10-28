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

import { listJobs, listToolCalls, listArtifacts, listTransitions } from "../../../lib/api/turns";
import type { QueueItem, ServerEntry } from "../../../lib/api/types";
import type { ClientFrame } from "../../../lib/ws/frames";
import {
  applyFrame,
  emptyTimeline,
  isJobTerminal,
  isTerminalStatus,
  seedTurn,
  setArtifacts,
  setJobs,
  setQueue,
  setToolCalls,
  setTransitions,
  toggleCollapsed,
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

  ingestFrame: (server: ServerEntry, sessionId: string, frame: ClientFrame) => void;
  hydrateTurn: (server: ServerEntry, sessionId: string, turnId: string) => void;
  toggleTurn: (serverId: string, sessionId: string, turnId: string) => void;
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
  /** 收起的 thinking 行（job_id） */
  collapsedThinking: string[];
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
  collapsedThinking: [],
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

export const useTimelineStore = create<TimelineStoreState>((set, get) => ({
  sessions: {},
  hydrated: {},
  enriched: {},
  inflight: {},
  nowOverride: null,
  clock: Date.now(),
  uiHints: EMPTY_HINTS,

  ingestFrame: (server, sessionId, frame) => {
    const key = sessionKey(server.id, sessionId);
    const current = get().sessions[key] ?? emptyTimeline();
    const next = applyFrame(current, frame);
    if (next === current) {
      return;
    }
    set({ sessions: { ...get().sessions, [key]: next } });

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
        const [jobs, toolCalls] = await Promise.all([
          listJobs(server, sessionId, turnId),
          listToolCalls(server, sessionId, turnId),
        ]);
        const sessionKeyFull = sessionKey(server.id, sessionId);
        const current = get().sessions[sessionKeyFull] ?? emptyTimeline();
        let next = setJobs(current, turnId, jobs.items);
        next = setToolCalls(next, turnId, toolCalls.items);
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

  resetSession: (serverId, sessionId) => {
    const key = sessionKey(serverId, sessionId);
    const sessions = { ...get().sessions };
    delete sessions[key];
    set({ sessions });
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
    set({
      sessions: { ...get().sessions, [sessionKey(serverId, sessionId)]: timeline },
      hydrated: {},
      enriched: {},
      uiHints: hints ? { ...EMPTY_HINTS, ...hints } : EMPTY_HINTS,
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
