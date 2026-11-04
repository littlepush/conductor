// conductor.panels 键位的读写：S2 侧栏折叠状态（服务器级记忆）。
// 设计稿 S3.5 Storage 页 BROWSER 区有「Panel states」一行（CLEAR 单独清这个键）。
// 存形如 {"version": 1, "items": [...]} 的外层结构（与 §3.3-③ 列表键位同口径）。
//
// 本键位只承载侧栏折叠（阶段 3 起）：
// - 右栏 inspector 折叠现为全局唯一偏好（ui store 的 conductor.inspectorCollapsed
//   持久化，2026-11-04 用户反馈）；旧版本写入的 inspectorCollapsed 字段
//   读取时忽略，写回时不再携带；
// - >_ 终端开关（terminalOpen）已废弃（terminalSessions store 内存态，
//   刷新默认收起）：旧版本写入的该字段读取时忽略，写回时不再携带；
// - S3.5 Storage 页「Panel states」行的清除行为不变。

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

/**
 * 读面板状态列表：坏数据返回空数组；旧版本写入的多余字段
 * （inspectorCollapsed / terminalOpen 等）读取时忽略。
 */
export function loadPanelStates(): PanelState[] {
  const items = unwrapItems(readJson<unknown>(PANELS_KEY, null), isPanelState) ?? [];
  return items.map((item) => ({
    serverId: item.serverId,
    sidebarCollapsed: item.sidebarCollapsed,
  }));
}

/** 整体写入（折叠开关调用）。整存整取：列表很小，最简单且能自然丢弃旧字段。 */
export function savePanelStates(items: PanelState[]): void {
  writeJson(PANELS_KEY, wrapItems(items));
}

/** 清理面板状态（S3.5 Storage 页 Panel states 行的 CLEAR）。 */
export function clearPanelStates(): void {
  localStorage.removeItem(PANELS_KEY);
}
