


//



//




import { create } from "zustand";

import { loadPanelStates, savePanelStates } from "../lib/storage/panels";


export interface ServerPanels {
  sidebarCollapsed: boolean;
}


const DEFAULT_PANEL_STATE: ServerPanels = {
  sidebarCollapsed: false,
};

interface PanelsState {

  byServer: Record<string, ServerPanels>;

  toggleSidebar: (serverId: string) => void;
}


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


export function selectPanels(state: PanelsState, serverId: string | null): ServerPanels {
  return (serverId ? state.byServer[serverId] : undefined) ?? DEFAULT_PANEL_STATE;
}

function persist(byServer: Record<string, ServerPanels>): void {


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
