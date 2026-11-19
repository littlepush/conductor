// 服务器清单 store（方案 §3.3-① / §4.4）：清单 + 当前服务器 + 删除回退。
// 这是纯客户端状态（zustand 的本分）；服务器上的业务数据一律走 TanStack Query，
// 不复制进本 store（防两份真相）。
//
// 回退规则（§4.4）：
// - 当前服务器被删除 → 自动切换到清单剩余首条；
// - 清单删空 → 重建同源 LOCAL 条目（location.origin，鉴权 NONE）并设为当前；
// - 首次打开（清单为空）→ 同上登记同源 LOCAL，否则首屏没有任何可用入口。

import { create } from "zustand";

import type { AuthConfig, ServerEntry } from "../lib/api/types";
import { loadActiveServerId, loadServers, saveActiveServerId, saveServers } from "../lib/storage/servers";

/** The local server entry id (first registration and rebuild-on-empty use it). */
export const LOCAL_SERVER_ID = "srv_local";

/** 生成服务器条目 id：srv_ + 12 位十六进制。 */
function newServerId(): string {
  const hex = crypto.randomUUID().replace(/-/g, "").slice(0, 12);
  return `srv_${hex}`;
}

/** 同源 LOCAL 条目工厂（首次登记与删空重建共用）。 */
export function makeLocalServer(origin: string): ServerEntry {
  return {
    id: LOCAL_SERVER_ID,
    name: "LOCAL",
    baseUrl: origin,
    auth: { type: "none" },
    createdAt: new Date().toISOString(),
  };
}

export interface AddServerInput {
  name: string;
  baseUrl: string;
  auth: AuthConfig;
}

interface ServersState {
  servers: ServerEntry[];
  /** 当前服务器 id；清单非空时恒指向清单内条目 */
  activeServerId: string | null;
  /** 添加服务器（S3.1 ADD），返回新条目 */
  addServer: (input: AddServerInput) => ServerEntry;
  /** 编辑服务器（S3.1 EDIT）：只改给定字段 */
  updateServer: (id: string, patch: Partial<Omit<ServerEntry, "id">>) => void;
  /**
   * 删除服务器（S3.1 行内确认）：
   * 删的是当前 → 回退清单剩余首条；删空 → 重建同源 LOCAL 并设为当前。
   */
  removeServer: (id: string) => void;
  /** CONNECT 切换当前服务器（S3.1） */
  setActiveServer: (id: string) => void;
}

function persist(servers: ServerEntry[], activeServerId: string | null): void {
  saveServers(servers);
  if (activeServerId !== null) {
    saveActiveServerId(activeServerId);
  }
}

/** 启动时调用（渲染前）：登记同源 LOCAL（清单为空时）并校正当前服务器指针。 */
export function initServers(origin: string): void {
  let servers = loadServers();
  if (servers.length === 0) {
    servers = [makeLocalServer(origin)];
  }
  const storedActive = loadActiveServerId();
  const activeServerId = storedActive !== null && servers.some((server) => server.id === storedActive)
    ? storedActive
    : servers[0].id;
  saveServers(servers);
  saveActiveServerId(activeServerId);
  useServersStore.setState({ servers, activeServerId });
}

export const useServersStore = create<ServersState>((set, get) => ({
  servers: [],
  activeServerId: null,

  addServer: (input) => {
    const entry: ServerEntry = {
      id: newServerId(),
      name: input.name,
      baseUrl: input.baseUrl,
      auth: input.auth,
      createdAt: new Date().toISOString(),
    };
    const servers = [...get().servers, entry];
    const activeServerId = get().activeServerId ?? entry.id;
    persist(servers, activeServerId);
    set({ servers, activeServerId });
    return entry;
  },

  updateServer: (id, patch) => {
    const servers = get().servers.map((server) => (server.id === id ? { ...server, ...patch, id } : server));
    persist(servers, get().activeServerId);
    set({ servers });
  },

  removeServer: (id) => {
    const remaining = get().servers.filter((server) => server.id !== id);
    let servers = remaining;
    if (servers.length === 0) {
      // 删空 → 重建同源 LOCAL（与 initServers 同一口径）
      servers = [makeLocalServer(window.location.origin)];
    }
    const wasActive = get().activeServerId === id;
    const activeServerId = wasActive ? servers[0].id : (get().activeServerId ?? servers[0].id);
    persist(servers, activeServerId);
    set({ servers, activeServerId });
  },

  setActiveServer: (id) => {
    if (!get().servers.some((server) => server.id === id)) {
      return;
    }
    // 相等短路（阶段 1 审阅顺手项）：路由同步在每次切会话时都会跟随调用本方法，
    // 同服务器的会话互切时避免反复整表持久化保存
    if (get().activeServerId === id) {
      return;
    }
    persist(get().servers, id);
    set({ activeServerId: id });
  },
}));

/** 选择器：当前服务器条目（无则 null）。 */
export function selectActiveServer(state: ServersState): ServerEntry | null {
  return state.servers.find((server) => server.id === state.activeServerId) ?? null;
}

/** 选择器：按 id 取服务器条目。 */
export function selectServerById(state: ServersState, id: string | null): ServerEntry | null {
  return state.servers.find((server) => server.id === id) ?? null;
}
