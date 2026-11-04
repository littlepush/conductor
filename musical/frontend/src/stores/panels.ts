// S2 面板折叠状态 store（方案 §3.3-③）：只持久化侧栏折叠
// （conductor.panels 键位，按服务器记忆）。折叠只扩留白，不改内容列宽度
// （design-spec §二）。
//
// 右栏 inspector 折叠已改为全局唯一偏好（ui store，conductor.inspectorCollapsed
// 持久化，2026-11-04 用户反馈）；本 store 过去承载的旧右栏偏好字段
// inspectorCollapsed（旧版本写入、只读初值来源）随之移除，读取时忽略。
//
// >_ 终端开关（terminalOpen）已废弃（阶段 3，terminalSessions store 落地）：
// 终端开合是内存态、刷新默认收起，conductor.panels 只存侧栏折叠；
// 旧版本写入的 terminalOpen 字段读取时忽略（lib/storage/panels.ts）。

import { create } from "zustand";

import { loadPanelStates, savePanelStates } from "../lib/storage/panels";

/** 单台服务器的面板状态（内存形态）。 */
export interface ServerPanels {
  sidebarCollapsed: boolean;
}

/** 单台服务器的缺省面板状态（侧栏展开）。 */
const DEFAULT_PANEL_STATE: ServerPanels = {
  sidebarCollapsed: false,
};

interface PanelsState {
  /** 按服务器 id 存放；没有条目的服务器取缺省值 */
  byServer: Record<string, ServerPanels>;
  /** 侧栏收起 / 展开（S2 侧栏头 « 与窄栏 »） */
  toggleSidebar: (serverId: string) => void;
}

/** 启动时调用（渲染前）：把 conductor.panels 读进内存。 */
export function initPanels(): void {
  const items = loadPanelStates();
  const byServer: Record<string, ServerPanels> = {};
  for (const item of items) {
    byServer[item.serverId] = {
      sidebarCollapsed: item.sidebarCollapsed,
    };
  }
  usePanelsStore.setState({ byServer });
}

/** 取某服务器的面板状态（无副作用，缺省返回默认）。 */
export function selectPanels(state: PanelsState, serverId: string | null): ServerPanels {
  return (serverId ? state.byServer[serverId] : undefined) ?? DEFAULT_PANEL_STATE;
}

function persist(byServer: Record<string, ServerPanels>): void {
  // 整表写回；旧版本字段（inspectorCollapsed / terminalOpen）读取时已忽略，
  // 这里自然不再携带（右栏折叠记忆已由 ui store 的 conductor.inspectorCollapsed 承载）
  const items = Object.entries(byServer).map(([serverId, value]) => ({
    serverId,
    sidebarCollapsed: value.sidebarCollapsed,
  }));
  savePanelStates(items);
}

export const usePanelsStore = create<PanelsState>((set, get) => ({
  byServer: {},

  toggleSidebar: (serverId) => {
    const current = selectPanels(get(), serverId);
    const byServer = { ...get().byServer, [serverId]: { ...current, sidebarCollapsed: !current.sidebarCollapsed } };
    persist(byServer);
    set({ byServer });
  },
}));
