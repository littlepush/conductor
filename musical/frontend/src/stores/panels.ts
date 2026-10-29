// S2 面板折叠状态 store（方案 §3.3-③ / §4.6）：现在只持久化侧栏折叠
// （conductor.panels 键位，按服务器记忆）。折叠只扩留白，不改内容列宽度
// （design-spec §二）。
//
// 右栏 inspector 折叠已改为按会话实例记忆（instanceUi store，三级取值：
// 实例值 → 本 store 里的服务器持久化旧偏好（只读）→ 默认展开），本 store
// 读到的 inspectorCollapsed 只是旧版本写入的初值来源，不再更新、写回时丢弃。
//
// >_ 终端开关（terminalOpen）已废弃（阶段 3，terminalSessions store 落地）：
// 终端开合是内存态、刷新默认收起，conductor.panels 只存侧栏折叠；
// 旧版本写入的 terminalOpen 字段读取时忽略（lib/storage/panels.ts）。

import { create } from "zustand";

import { loadPanelStates, savePanelStates } from "../lib/storage/panels";

/** 单台服务器的面板状态（内存形态；inspectorCollapsed 为旧持久化偏好，只读）。 */
export interface ServerPanels {
  sidebarCollapsed: boolean;
  /** 旧版本写入的右栏折叠偏好：新会话实例的折叠初值（方案 §4.6），不再更新 */
  inspectorCollapsed: boolean;
}

/** 单台服务器的缺省面板状态（侧栏展开；无旧右栏偏好）。 */
const DEFAULT_PANEL_STATE: ServerPanels = {
  sidebarCollapsed: false,
  inspectorCollapsed: false,
};

interface PanelsState {
  /** 按服务器 id 存放；没有条目的服务器取缺省值 */
  byServer: Record<string, ServerPanels>;
  /** 侧栏收起 / 展开（S2 侧栏头 « 与窄栏 »） */
  toggleSidebar: (serverId: string) => void;
}

/** 启动时调用（渲染前）：把 conductor.panels 读进内存（含旧右栏折叠偏好）。 */
export function initPanels(): void {
  const items = loadPanelStates();
  const byServer: Record<string, ServerPanels> = {};
  for (const item of items) {
    byServer[item.serverId] = {
      sidebarCollapsed: item.sidebarCollapsed,
      inspectorCollapsed: item.inspectorCollapsed ?? false,
    };
  }
  usePanelsStore.setState({ byServer });
}

/** 取某服务器的面板状态（无副作用，缺省返回默认）。 */
export function selectPanels(state: PanelsState, serverId: string | null): ServerPanels {
  return (serverId ? state.byServer[serverId] : undefined) ?? DEFAULT_PANEL_STATE;
}

function persist(byServer: Record<string, ServerPanels>): void {
  // 只写仍在维护的侧栏折叠字段：右栏折叠已是实例级（instanceUi）、终端开关
  // 已是内存态（terminalSessions），旧持久化值随下次整表写入自然消失
  //（方案 §4.6「旧数据里的多余字段忽略」）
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
