// conductor.panels 键位的读写：S2 侧栏 / 右栏 inspector 的折叠状态（服务器级记忆）。
// 设计稿 S3.5 Storage 页 BROWSER 区有「Panel states」一行（CLEAR 单独清这个键）。
// 写入方在 U5（S2 骨架）落地，这里先提供键位定稿与清理能力；存形如
// {"version": 1, "items": [...]} 的版本信封（与 §3.3-③ 列表键位同口径）。

import { readJson, unwrapItems, wrapItems, writeJson } from "./json";
import { PANELS_KEY } from "./keys";

export interface PanelState {
  serverId: string;
  sidebarCollapsed: boolean;
  inspectorCollapsed: boolean;
}

function isPanelState(value: unknown): value is PanelState {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const item = value as Partial<PanelState>;
  return (
    typeof item.serverId === "string" &&
    typeof item.sidebarCollapsed === "boolean" &&
    typeof item.inspectorCollapsed === "boolean"
  );
}

/** 读面板折叠状态列表：坏数据返回空数组。 */
export function loadPanelStates(): PanelState[] {
  return unwrapItems(readJson<unknown>(PANELS_KEY, null), isPanelState) ?? [];
}

/** 整体写入（U5 的折叠开关调用）。 */
export function savePanelStates(items: PanelState[]): void {
  writeJson(PANELS_KEY, wrapItems(items));
}

/** 清理面板折叠状态（S3.5 Storage 页 Panel states 行的 CLEAR）。 */
export function clearPanelStates(): void {
  localStorage.removeItem(PANELS_KEY);
}
