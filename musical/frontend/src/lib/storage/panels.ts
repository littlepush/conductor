


//








import { readJson, unwrapItems, wrapItems, writeJson } from "./json";
import { PANELS_KEY } from "./keys";

export interface PanelState {
  serverId: string;
  sidebarCollapsed: boolean;
}

function isPanelState(value: unknown): value is PanelState {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const item = value as Partial<PanelState>;
  return typeof item.serverId === "string" && typeof item.sidebarCollapsed === "boolean";
}





export function loadPanelStates(): PanelState[] {
  const items = unwrapItems(readJson<unknown>(PANELS_KEY, null), isPanelState) ?? [];
  return items.map((item) => ({
    serverId: item.serverId,
    sidebarCollapsed: item.sidebarCollapsed,
  }));
}


export function savePanelStates(items: PanelState[]): void {
  writeJson(PANELS_KEY, wrapItems(items));
}


export function clearPanelStates(): void {
  localStorage.removeItem(PANELS_KEY);
}
