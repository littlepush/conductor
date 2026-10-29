// conductor.panels 键位的读写：S2 侧栏折叠状态（服务器级记忆）。
// 设计稿 S3.5 Storage 页 BROWSER 区有「Panel states」一行（CLEAR 单独清这个键）。
// 存形如 {"version": 1, "items": [...]} 的外层结构（与 §3.3-③ 列表键位同口径）。
//
// 多实例正式方案 §4.6 后本键位只承载侧栏折叠（+ 终端开关至阶段 3）：
// 右栏 inspector 折叠改为按会话实例记忆（instanceUi store），旧版本写入的
// inspectorCollapsed 字段读取时保留（作该服务器新实例的折叠初值，只读），
// 写回时自然丢弃；S3.5 Storage 页「Panel states」行的清除行为不变。

import { readJson, unwrapItems, wrapItems, writeJson } from "./json";
import { PANELS_KEY } from "./keys";

export interface PanelState {
  serverId: string;
  sidebarCollapsed: boolean;
  /**
   * 旧版本写入的右栏折叠记忆（现已被 instanceUi 取代）：只读兼容——
   * 作为该服务器新会话实例的折叠初值（方案 §4.6 三级取值），写回时丢弃。
   */
  inspectorCollapsed?: boolean;
  /** >_ 终端面板开关（阶段 3 terminalSessions 落地后移除；旧数据缺该字段按 false 处理） */
  terminalOpen: boolean;
}

function isPanelState(value: unknown): value is PanelState {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const item = value as Partial<PanelState>;
  return typeof item.serverId === "string" && typeof item.sidebarCollapsed === "boolean";
}

/**
 * 读面板状态列表：坏数据返回空数组；旧条目缺 terminalOpen 补 false；
 * inspectorCollapsed 缺省 undefined（调用方按「无旧偏好」处理）。
 */
export function loadPanelStates(): PanelState[] {
  const items = unwrapItems(readJson<unknown>(PANELS_KEY, null), isPanelState) ?? [];
  return items.map((item) => ({
    ...item,
    // 旧版本数据没有 terminalOpen 字段（U5 才加入），运行时缺省按 false 处理
    terminalOpen: typeof item.terminalOpen === "boolean" ? item.terminalOpen : false,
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
