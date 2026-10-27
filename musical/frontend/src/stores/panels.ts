// S2 面板折叠状态 store（方案 §3.3-③ / §4.4）：侧栏 / 右栏 inspector / >_ 终端开关，
// 按服务器记忆，存 localStorage 键 conductor.panels（写入方 U5 落地，见 lib/storage/panels）。
// 折叠只扩留白，不改内容列宽度（design-spec §二）。

import { create } from "zustand";

import { loadPanelStates, savePanelStates, type PanelState } from "../lib/storage/panels";

/** 单台服务器的面板状态（缺省全展开、终端关）。 */
const DEFAULT_PANEL_STATE: Omit<PanelState, "serverId"> = {
  sidebarCollapsed: false,
  inspectorCollapsed: false,
  terminalOpen: false,
};

interface PanelsState {
  /** 按服务器 id 存放；没有条目的服务器取缺省值 */
  byServer: Record<string, Omit<PanelState, "serverId">>;
  /** 侧栏收起 / 展开（S2 侧栏头 « 与窄栏 »） */
  toggleSidebar: (serverId: string) => void;
  /** 右栏收起 / 展开（面板页签行 » 与边条 «） */
  toggleInspector: (serverId: string) => void;
  /** >_ 终端面板开关（U5 只记忆状态，终端本体 U7 接入） */
  toggleTerminal: (serverId: string) => void;
}

/** 启动时调用（渲染前）：把 conductor.panels 读进内存。 */
export function initPanels(): void {
  const items = loadPanelStates();
  const byServer: Record<string, Omit<PanelState, "serverId">> = {};
  for (const item of items) {
    byServer[item.serverId] = {
      sidebarCollapsed: item.sidebarCollapsed,
      inspectorCollapsed: item.inspectorCollapsed,
      terminalOpen: item.terminalOpen,
    };
  }
  usePanelsStore.setState({ byServer });
}

/** 取某服务器的面板状态（无副作用，缺省返回默认）。 */
export function selectPanels(state: PanelsState, serverId: string | null): Omit<PanelState, "serverId"> {
  return (serverId ? state.byServer[serverId] : undefined) ?? DEFAULT_PANEL_STATE;
}

function persist(byServer: Record<string, Omit<PanelState, "serverId">>): void {
  const items: PanelState[] = Object.entries(byServer).map(([serverId, value]) => ({ serverId, ...value }));
  savePanelStates(items);
}

export const usePanelsStore = create<PanelsState>((set, get) => {
  /** 改一台并整体持久化（列表很小，整存整取最简单） */
  const patch = (serverId: string, key: keyof Omit<PanelState, "serverId">) => {
    const current = selectPanels(get(), serverId);
    const byServer = { ...get().byServer, [serverId]: { ...current, [key]: !current[key] } };
    persist(byServer);
    set({ byServer });
  };

  return {
    byServer: {},
    toggleSidebar: (serverId) => patch(serverId, "sidebarCollapsed"),
    toggleInspector: (serverId) => patch(serverId, "inspectorCollapsed"),
    toggleTerminal: (serverId) => patch(serverId, "terminalOpen"),
  };
});
