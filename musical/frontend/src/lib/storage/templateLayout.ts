// conductor.templateLayout 键位的读写：编排画布的节点位置记忆（服务器 × 模板名）。
// DSL 本身没有坐标（服务端不存布局），位置是浏览器本地的编辑体验记忆：
// 首次打开走 model.autoLayout() 的确定性布局，拖过的节点记在这里，下次打开复原。
// 存形如 {"version": 1, "items": [{serverId, template, positions}]} 的版本信封
// （与 §3.3-③ 列表键位同口径）；伪节点（$end / $failed）的位置一并记忆。

import { readJson, writeJson } from "./json";
import { STORAGE_SCHEMA_VERSION, TEMPLATE_LAYOUT_KEY } from "./keys";
import type { NodeLayout } from "../../features/settings/templates/model";

/** 视口位置（React Flow viewport：平移 + 缩放）。 */
export interface CanvasViewport {
  x: number;
  y: number;
  zoom: number;
}

export interface TemplateLayoutEntry {
  serverId: string;
  template: string;
  positions: NodeLayout;
  /** 画布视口（拖动画布后的缩放/平移位置）；旧数据没有时按缺省处理。 */
  viewport?: CanvasViewport;
}

function isLayoutEntry(value: unknown): value is TemplateLayoutEntry {
  if (typeof value !== "object" || value === null) return false;
  const item = value as Partial<TemplateLayoutEntry>;
  if (typeof item.serverId !== "string" || typeof item.template !== "string") return false;
  if (typeof item.positions !== "object" || item.positions === null) return false;
  for (const point of Object.values(item.positions as Record<string, unknown>)) {
    if (typeof point !== "object" || point === null) return false;
    const p = point as { x?: unknown; y?: unknown };
    if (typeof p.x !== "number" || typeof p.y !== "number") return false;
  }
  return true;
}

interface LayoutEnvelope {
  version: number;
  items: unknown[];
}

/** 读全部布局记忆；坏数据（解析失败 / 版本不符 / 条目形态不符）返回空列表。 */
export function loadTemplateLayouts(): TemplateLayoutEntry[] {
  const envelope = readJson<LayoutEnvelope | null>(TEMPLATE_LAYOUT_KEY, null);
  if (envelope === null || typeof envelope !== "object" || envelope.version !== STORAGE_SCHEMA_VERSION) {
    return [];
  }
  if (!Array.isArray(envelope.items)) return [];
  return envelope.items.filter(isLayoutEntry);
}

function persist(items: TemplateLayoutEntry[]): void {
  writeJson(TEMPLATE_LAYOUT_KEY, { version: STORAGE_SCHEMA_VERSION, items });
}

/** 取某服务器某模板的记忆位置；没有记忆返回 null（调用方走 autoLayout）。 */
export function loadTemplateLayout(serverId: string, template: string): TemplateLayoutEntry | null {
  return loadTemplateLayouts().find((item) => item.serverId === serverId && item.template === template) ?? null;
}

/** 写入（覆盖）某模板的记忆位置与视口。 */
export function saveTemplateLayout(
  serverId: string,
  template: string,
  positions: NodeLayout,
  viewport?: CanvasViewport,
): void {
  const items = loadTemplateLayouts().filter((item) => !(item.serverId === serverId && item.template === template));
  items.push({ serverId, template, positions, viewport });
  persist(items);
}

/** 清理全部画布位置记忆（S3.5 Storage 页 CLEAR 用；U8 落地时接入）。 */
export function clearTemplateLayouts(): void {
  localStorage.removeItem(TEMPLATE_LAYOUT_KEY);
}
