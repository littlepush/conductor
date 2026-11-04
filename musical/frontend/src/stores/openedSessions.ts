// 已打开会话清单（走查批 G3 侧栏数据源改版，用户确认口径）：
// 侧栏只列「已打开的会话」，清单持久化在浏览器 localStorage（刷新 / 重启不丢）；
// × = 从已打开列表移除（服务端会话保留，删除走会话头 ⋯ 菜单）；服务端全部
// 会话的浏览与打开入口 = S1 弹窗 OPEN HISTORY 页签。
//
// 顺序口径（2026-11-04 用户反馈定稿：按打开时间倒排，最新打开的在最上，
// 最老的在最下——推翻此前的「早打开在上」）：登记插到表头，清单即倒序；
// 点击切换已登记的会话不改变顺序（2026-11-03 用户反馈保留：切换不应引起
// 整个列表重排）。存量清单（旧版早打开在上的顺序）在 loadOpenedSessions
// 读入时归一为倒序。
//
// 登记入口唯一：路由同步（app/sessionRouteSync.ts——侧栏 / S1 弹窗 / 发送新建 /
// URL 直达四个入口最终都走路由，路由变化必然先经过订阅回调）。
// 移除入口：closeInstance（侧栏 × 与服务器删除联动）。
//
// 与挂载注册表（sessionInstances）的关系：挂载表是内存态的 LRU 渲染优化，
// 超上限淘汰只影响渲染挂载，不影响「已打开」语义（重新点侧栏条目会重新挂载）；
// 本清单才是侧栏列表的真相。

import { create } from "zustand";

import {
  loadOpenedSessions,
  saveOpenedSessions,
  type OpenedSession,
} from "../lib/storage/openedSessions";

export type OpenedSessionRef = OpenedSession;

interface OpenedSessionsState {
  /**
   * 已打开清单（顺序 = 打开时间倒序：最新打开在最上）。
   * 顺序只在登记（插表头）与移除时变化；点击切换已登记的会话不改变顺序
   * （2026-11-03 用户反馈：切换会话不应引起整个列表重排）。
   */
  items: OpenedSession[];
  /** 路由同步登记：已登记的保持原位不动，未登记的插到表头（最上） */
  register: (serverId: string, sid: string) => void;
  /** 从清单移除（侧栏 × / 服务器删除联动） */
  remove: (serverId: string, sid: string) => void;
  /** 删除服务器联动：该服务器全部条目移除 */
  removeServer: (serverId: string) => void;
}

/** 同一 (serverId, sid) 的键。 */
function itemKey(serverId: string, sid: string): string {
  return `${serverId}/${sid}`;
}

function persist(items: OpenedSession[]): void {
  saveOpenedSessions(items);
}

/** 初始清单从 localStorage 读一次（模块加载时，浏览器环境无 SSR 顾虑）。 */
const initialItems = loadOpenedSessions();

export const useOpenedSessionsStore = create<OpenedSessionsState>((set, get) => ({
  items: initialItems,

  register: (serverId, sid) => {
    const key = itemKey(serverId, sid);
    // 已登记的保持原位与原时间：路由切换（点侧栏条目 / 浏览器后退）都走这里，
    // 列表顺序只在新增（插表头）与移除时变化
    if (get().items.some((item) => itemKey(item.serverId, item.sid) === key)) {
      return;
    }
    const next = [{ serverId, sid, openedAt: new Date().toISOString() }, ...get().items];
    set({ items: next });
    persist(next);
  },

  remove: (serverId, sid) => {
    const key = itemKey(serverId, sid);
    const next = get().items.filter((item) => itemKey(item.serverId, item.sid) !== key);
    if (next.length === get().items.length) {
      return;
    }
    set({ items: next });
    persist(next);
  },

  removeServer: (serverId) => {
    const next = get().items.filter((item) => item.serverId !== serverId);
    if (next.length === get().items.length) {
      return;
    }
    set({ items: next });
    persist(next);
  },
}));
