// 已打开会话清单（2026-11-04 起跟服务端走，api.md §4.6）：侧栏只列「已打开
// 的会话」，清单存在每台 podium 的 opened_sessions 表里——任何浏览器连到同
// 一台服务器看到同一份清单，多台电脑来回切换不用重新找会话。浏览器本地
// 不再持久化（localStorage 旧版废弃，覆盖安装后不再读取）。
//
// 顺序口径：本 store 按「登记顺序」存清单——openedAt（首次打开时间）倒排，
// 最新登记的插表头；点击切换已登记的会话不改变顺序（2026-11-03 用户反馈保
// 留）；重复登记不刷新 openedAt（服务端 INSERT OR IGNORE 同口径）。注意
// 2026-11-06 用户反馈定稿起，侧栏「展示顺序」不再直接等于本 store 顺序：
// Sidebar 的 itemsOf 按最后输入时间倒排（sidebarOrder.ts，排序键
// last_turn_created_at），本 store 只负责「哪些会话在清单里 + 登记顺序」。
//
// 登记入口唯一：路由同步（app/sessionRouteSync.ts——侧栏 / S1 弹窗 / 发送新建 /
// URL 直达四个入口最终都走路由，路由变化必然先经过订阅回调）。
// 移除入口：closeInstance（侧栏 × 与服务器删除联动）。
//
// 与挂载注册表（sessionInstances）的关系：挂载表是内存态的 LRU 渲染优化，
// 超上限淘汰只影响渲染挂载，不影响「已打开」语义（重新点侧栏条目会重新挂载）；
// 本清单才是侧栏列表的权威数据。
//
// 同步模型：register / remove 先改本地（界面即时反馈），随后调对应服务器的
// API 写入；请求失败（服务器离线等）不阻断界面，下次启动全量拉取时与服务端
// 对齐。refreshOpenedSessions 在启动时对每台服务器拉一次全量并以成功响应
// 重建清单（拉取失败的服务器不出条目）。启动竞态收敛：全量刷新可能先于登记
// 响应返回而把刚登记的条目重建掉，登记成功后再补一次本地核对，最终一致。

import { create } from "zustand";

import {
  listOpenedSessions,
  registerOpenedSession,
  removeOpenedSession,
} from "../lib/api/openedSessions";
import { useServersStore } from "./servers";

/** 一条已打开会话的登记（元数据标题等仍以服务端会话查询为准，这里只存定位信息）。 */
export interface OpenedSession {
  serverId: string;
  sid: string;
  /** 首次打开时间（排序用：打开时间倒序、晚打开在上；切换已登记的会话不刷新此时间） */
  openedAt: string;
}

interface OpenedSessionsState {
  /**
   * 已打开清单（整体按 openedAt 倒序：最新打开在最上）。
   * 顺序只在登记（插表头）与移除时变化；点击切换已登记的会话不改变顺序
   * （2026-11-03 用户反馈：切换会话不应引起整个列表重排）。
   */
  items: OpenedSession[];
  /** 路由同步登记：已登记的保持原位不动，未登记的先插本地表头再异步登记到服务端 */
  register: (serverId: string, sid: string) => void;
  /** 从清单移除（侧栏 × / 服务器删除联动）：先移本地再异步通知服务端 */
  remove: (serverId: string, sid: string) => void;
  /**
   * 仅移除本地条目，不调服务端 API（2026-11-08 多端实时同步）：另一端删除
   * 会话时本端立即从侧栏移除（服务器作用域通知帧驱动，api.md §7），避免
   * 残留条目被点击后 404。清单最终以服务端为准（refreshOpenedSessionsFor /
   * 启动全量拉取对齐）。
   */
  dropLocal: (serverId: string, sid: string) => void;
  /** 删除服务器联动：该服务器全部条目移除（纯本地动作，清单本身留在服务端） */
  removeServer: (serverId: string) => void;
}

/** 同一 (serverId, sid) 的键。 */
function itemKey(serverId: string, sid: string): string {
  return `${serverId}/${sid}`;
}

/** 按 openedAt 倒序（晚打开在上）。同毫秒并列时保持原相对顺序（排序稳定）。 */
function sortByOpenedAtDesc(items: OpenedSession[]): OpenedSession[] {
  return [...items].sort((a, b) => (a.openedAt < b.openedAt ? 1 : a.openedAt > b.openedAt ? -1 : 0));
}

/** 在服务器清单里按 id 找条目；找不到（已删除等）返回 null，调用方跳过服务端同步。 */
function findServer(serverId: string) {
  return useServersStore.getState().servers.find((server) => server.id === serverId) ?? null;
}

export const useOpenedSessionsStore = create<OpenedSessionsState>((set, get) => ({
  items: [],

  register: (serverId, sid) => {
    const key = itemKey(serverId, sid);
    // 已登记的保持原位与原时间：路由切换（点侧栏条目 / 浏览器后退）都走这里，
    // 列表顺序只在新增（插表头）与移除时变化
    if (get().items.some((item) => itemKey(item.serverId, item.sid) === key)) {
      return;
    }
    const openedAt = new Date().toISOString();
    set({ items: sortByOpenedAtDesc([{ serverId, sid, openedAt }, ...get().items]) });
    const server = findServer(serverId);
    if (!server) {
      return;
    }
    void registerOpenedSession(server, sid)
      .then(() => {
        // 启动竞态收敛：全量刷新（refreshOpenedSessions）可能先于本登记返回，
        // 重建清单时把这条丢了——登记成功后再补一次本地核对
        if (!get().items.some((item) => itemKey(item.serverId, item.sid) === key)) {
          set({
            items: sortByOpenedAtDesc(
              [{ serverId, sid, openedAt: new Date().toISOString() }, ...get().items],
            ),
          });
        }
      })
      .catch(() => undefined);
  },

  remove: (serverId, sid) => {
    const key = itemKey(serverId, sid);
    const next = get().items.filter((item) => itemKey(item.serverId, item.sid) !== key);
    if (next.length === get().items.length) {
      return;
    }
    set({ items: next });
    const server = findServer(serverId);
    if (!server) {
      return;
    }
    void removeOpenedSession(server, sid).catch(() => undefined);
  },

  removeServer: (serverId) => {
    const next = get().items.filter((item) => item.serverId !== serverId);
    if (next.length === get().items.length) {
      return;
    }
    set({ items: next });
  },

  dropLocal: (serverId, sid) => {
    const key = itemKey(serverId, sid);
    const next = get().items.filter((item) => itemKey(item.serverId, item.sid) !== key);
    if (next.length === get().items.length) {
      return;
    }
    set({ items: next });
  },
}));

/**
 * 启动时对每台服务器拉取已打开清单并以成功响应重建本地视图（api.md §4.6）。
 * 拉取失败的服务器（离线 / 旧版服务端）不出条目——清单展示以服务端为权威，
 * 本地登记条目会随下一次成功拉取对齐。
 */
export async function refreshOpenedSessions(): Promise<void> {
  const servers = useServersStore.getState().servers;
  const results = await Promise.all(
    servers.map(async (server) => {
      try {
        const data = await listOpenedSessions(server);
        return data.items.map((item) => ({
          serverId: server.id,
          sid: item.session_id,
          openedAt: item.opened_at,
        }));
      } catch {
        return null;
      }
    }),
  );
  useOpenedSessionsStore.setState({
    items: sortByOpenedAtDesc(results.flatMap((items) => items ?? [])),
  });
}

/**
 * 按服务器拉取已打开清单并只重建该服务器的条目（api.md §4.6 / §7，2026-11-08
 * 多端实时同步）：服务器作用域通知帧驱动，多服务器场景下一台服务器来一帧
 * 不应整体重建其他服务器的清单。拉取失败保持现状，下一次成功拉取再对齐；
 * 服务器已从清单删除时连带清掉它的全部条目（与 removeServer 同语义）。
 */
export async function refreshOpenedSessionsFor(serverId: string): Promise<void> {
  const server = findServer(serverId);
  if (!server) {
    useOpenedSessionsStore.getState().removeServer(serverId);
    return;
  }
  try {
    const data = await listOpenedSessions(server);
    const items = data.items.map((item) => ({
      serverId: server.id,
      sid: item.session_id,
      openedAt: item.opened_at,
    }));
    useOpenedSessionsStore.setState({
      items: sortByOpenedAtDesc([
        ...useOpenedSessionsStore.getState().items.filter((item) => item.serverId !== serverId),
        ...items,
      ]),
    });
  } catch {
    // 拉取失败（离线等）：保持现状
  }
}
