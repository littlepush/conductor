// DEV 专用的浏览器控制台句柄：数据层（U2）还没有正式页面（U3 起才有），
// 手动冒烟（对真实 podium 增删服务器条目、验 localStorage 落盘）经
// window.__conductor 在浏览器控制台里驱动 store 完成。
// 仅 DEV 构建注册（import.meta.env.DEV 常量在产物里是 false，整段被裁掉）。

import { fetchHealth } from "../lib/api/health";
import * as sessionsApi from "../lib/api/sessions";
import { loadServers, loadActiveServerId } from "../lib/storage/servers";
import { loadRecentWorkdirs } from "../lib/storage/recentWorkdirs";
import { useServersStore, selectActiveServer, initServers } from "../stores/servers";
import { useDraftStore } from "../stores/draft";
import { useInstanceUiStore } from "../stores/instanceUi";
import { useTerminalSessionsStore } from "../stores/terminalSessions";
import { useTimelineStore } from "../features/console/timeline/store";
import { queryClient } from "../lib/query";
import { subscribeSession, kickChannel } from "../lib/ws/client";

export interface ConductorDevHandle {
  stores: {
    servers: typeof useServersStore;
    draft: typeof useDraftStore;
    /** 时间线 store（U9 长会话性能复核：seedSession / ingestFrame 注入合成帧） */
    timeline: typeof useTimelineStore;
    /** 实例级界面状态（多实例走查：滚动 / 页签 / 折叠 / 焦点的分键断言） */
    instanceUi: typeof useInstanceUiStore;
    /** 终端保活表（多实例阶段 3 走查：按服务器保活 / 上限淘汰 / 挂断断言） */
    terminalSessions: typeof useTerminalSessionsStore;
  };
  /** QueryClient（U9 离线走查：翻转服务器条目后按产品路径失效探活缓存） */
  queryClient: typeof queryClient;
  actions: {
    initServers: typeof initServers;
    selectActiveServer: typeof selectActiveServer;
  };
  api: {
    fetchHealth: typeof fetchHealth;
    sessions: typeof sessionsApi;
  };
  ws: {
    subscribeSession: typeof subscribeSession;
    kickChannel: typeof kickChannel;
  };
  storage: {
    loadServers: typeof loadServers;
    loadActiveServerId: typeof loadActiveServerId;
    loadRecentWorkdirs: typeof loadRecentWorkdirs;
  };
}

/** 注册 DEV 控制台句柄；重复调用是幂等的。 */
export function installDevConsole(): void {
  const target = window as unknown as { __conductor?: ConductorDevHandle };
  if (target.__conductor) {
    return;
  }
  target.__conductor = {
    stores: {
      servers: useServersStore,
      draft: useDraftStore,
      timeline: useTimelineStore,
      instanceUi: useInstanceUiStore,
      terminalSessions: useTerminalSessionsStore,
    },
    queryClient,
    actions: { initServers, selectActiveServer },
    api: { fetchHealth, sessions: sessionsApi },
    ws: { subscribeSession, kickChannel },
    storage: { loadServers, loadActiveServerId, loadRecentWorkdirs },
  };
}
