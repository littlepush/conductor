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
import { subscribeSession, kickChannel } from "../lib/ws/client";

export interface ConductorDevHandle {
  stores: {
    servers: typeof useServersStore;
    draft: typeof useDraftStore;
  };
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
    stores: { servers: useServersStore, draft: useDraftStore },
    actions: { initServers, selectActiveServer },
    api: { fetchHealth, sessions: sessionsApi },
    ws: { subscribeSession, kickChannel },
    storage: { loadServers, loadActiveServerId, loadRecentWorkdirs },
  };
}
