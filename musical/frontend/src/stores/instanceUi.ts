// S2 实例级界面状态 store（会话页多实例正式方案 §4.5）：
// 时间线滚动位置、右栏页签 / 内容滚动、输入框焦点，按实例分键
// （"blank" 或 `${serverId}/${sessionId}`，与实例注册表同口径）；
// 右栏折叠不在此（全局唯一偏好，见 ui store 与下方取值口径）。
//
// 为什么外置到 store：内容区实例保持挂载（keep-mounted）只能保住组件内状态；
// 右栏是跨实例共享的单一 DOM，且「切回零损失」要求显式保存 / 恢复，不能依赖
// 浏览器对 display:none 滚动容器的隐式保留（方案 G1：Chromium 保留，
// Firefox / Safari 不保证；阶段 1 走查已实测会话互切丢失）。
//
// 取值口径（方案 §4.6）：
// - inspectorCollapsed 已移出本 store（2026-11-04 用户反馈：按实例记忆时收起
//   后会被切换 / 新建会话、实例清理、刷新等各种情况自动展开）——现为全局唯一
//   偏好，持久化在 ui store（conductor.inspectorCollapsed），仅手动切换改变。
// - inspectorTab 为 null（用户没点过）时回退时间线 store 的 uiHints（fixture
//   种子用），再缺省 "turn"。
// - 滚动保存走 saveScrollThrottled：节流 200 毫秒（trailing，最后一次触发也
//   写入一次）；实例隐藏 / 路由切走时 flushScroll 立即冲刷。为什么不直接读 DOM
//   补存：display:none 应用的同一帧里 scrollTop 可能被清零，隐藏瞬间 DOM
//   值不可信，只能信滚动事件流里记下的最后一个值。
// - 生命周期：实例卸载（× 关闭 / LRU 淘汰 / 服务器删除 / 进设置中心）时
//   clear，随组件卸载层清理执行（pages/SessionConsolePage.tsx 卸载副作用）。

import { create } from "zustand";

/** 空白草稿实例的固定键（与草稿 store DRAFT_KEY_BLANK 同一口径）。 */
export const BLANK_INSTANCE_KEY = "blank";

/** 实例键：空白草稿页 "blank"；会话实例 `${serverId}/${sessionId}`。 */
export function instanceUiKey(serverId: string | null, sessionId: string | null): string {
  return serverId && sessionId ? `${serverId}/${sessionId}` : BLANK_INSTANCE_KEY;
}

/** 单个实例的界面状态。 */
export interface InstanceUi {
  /** Per-session console presentation. */
  viewMode: "message" | "visual";
  /** 时间线滚动位置 */
  timelineScroll: number;
  /** 右栏页签；null = 用户没点过 → 回退 uiHints / 默认 "turn" */
  inspectorTab: "turn" | "files" | null;
  /** 右栏内容滚动位置 */
  inspectorScroll: number;
  /** 实例隐藏前焦点是否在输入区（切回时恢复焦点，方案 §4.5 / G13） */
  composerFocused: boolean;
  /** Visual record list reading state, retained across Message / Visual switches. */
  visualRecordScroll: number;
  visualFollowingRecords: boolean;
  visualUnreadRecords: number;
  visualNewestRecordAt: string | null;
  visualCamera: { zoom: number; yaw: number; pitch: number; panX: number; panY: number };
  visualFollowLive: boolean;
  visualSelectedObjectId: string | null;
}

const DEFAULT_INSTANCE_UI: InstanceUi = {
  viewMode: "message",
  timelineScroll: 0,
  inspectorTab: null,
  inspectorScroll: 0,
  composerFocused: false,
  visualRecordScroll: 0,
  visualFollowingRecords: true,
  visualUnreadRecords: 0,
  visualNewestRecordAt: null,
  visualCamera: { zoom: 0.9, yaw: 0, pitch: 54, panX: 0, panY: 35 },
  visualFollowLive: true,
  visualSelectedObjectId: null,
};

interface InstanceUiState {
  /** 按实例键存放；没有条目的实例取缺省值 */
  byKey: Record<string, InstanceUi>;
  /** 合并写入一份界面状态（没写过的键先补缺省值） */
  save: (key: string, patch: Partial<InstanceUi>) => void;
  /** 实例卸载清理：删条目并丢弃该键挂起中的滚动写入 */
  clear: (key: string) => void;
}

/** 取某实例的界面状态（无副作用，缺省返回默认值）。 */
export function selectInstanceUi(state: InstanceUiState, key: string): InstanceUi {
  return state.byKey[key] ?? DEFAULT_INSTANCE_UI;
}

export const useInstanceUiStore = create<InstanceUiState>((set, get) => ({
  byKey: {},

  save: (key, patch) => {
    const current = get().byKey[key] ?? DEFAULT_INSTANCE_UI;
    set({ byKey: { ...get().byKey, [key]: { ...current, ...patch } } });
  },

  clear: (key) => {
    dropPendingScroll(key);
    const next = { ...get().byKey };
    delete next[key];
    set({ byKey: next });
  },
}));

// ---------- 滚动节流的挂起值与计时器（模块级，按「通道:实例键」分键） ----------

/** 滚动保存节流间隔（方案 §4.5：200 毫秒，trailing）。 */
export const SCROLL_SAVE_THROTTLE_MS = 200;

/** 可节流的滚动通道。 */
export type ScrollChannel = "timelineScroll" | "inspectorScroll" | "visualRecordScroll";

const scrollTimers = new Map<string, number>();
const pendingScroll = new Map<string, number>();

function timerKey(channel: ScrollChannel, key: string): string {
  return `${channel}:${key}`;
}

/** 丢弃某实例键两个通道全部挂起中的滚动写入（clear 时调用）。 */
function dropPendingScroll(key: string): void {
  for (const channel of ["timelineScroll", "inspectorScroll", "visualRecordScroll"] as const) {
    const tKey = timerKey(channel, key);
    const timer = scrollTimers.get(tKey);
    if (timer !== undefined) {
      window.clearTimeout(timer);
      scrollTimers.delete(tKey);
    }
    pendingScroll.delete(tKey);
  }
}

/**
 * 节流写入滚动位置：每次滚动事件先同步记下最新值，最多每 200 毫秒写入一次
 * （trailing）——连续滚动不会每事件都写 store，最后停下的位置一定会写入。
 */
export function saveScrollThrottled(key: string, channel: ScrollChannel, top: number): void {
  const tKey = timerKey(channel, key);
  pendingScroll.set(tKey, top);
  if (scrollTimers.has(tKey)) {
    return;
  }
  scrollTimers.set(
    tKey,
    window.setTimeout(() => {
      scrollTimers.delete(tKey);
      const latest = pendingScroll.get(tKey);
      pendingScroll.delete(tKey);
      if (latest !== undefined) {
        useInstanceUiStore.getState().save(key, { [channel]: latest });
      }
    }, SCROLL_SAVE_THROTTLE_MS),
  );
}

/** 立即把挂起中的滚动值写入 store（实例隐藏 / 路由切走时用；无挂起值则不动）。 */
export function flushScroll(key: string, channel: ScrollChannel): void {
  const tKey = timerKey(channel, key);
  const timer = scrollTimers.get(tKey);
  if (timer !== undefined) {
    window.clearTimeout(timer);
    scrollTimers.delete(tKey);
  }
  const latest = pendingScroll.get(tKey);
  pendingScroll.delete(tKey);
  if (latest !== undefined) {
    useInstanceUiStore.getState().save(key, { [channel]: latest });
  }
}
