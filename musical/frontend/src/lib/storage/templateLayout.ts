





import { readJson, writeJson } from "./json";
import { STORAGE_SCHEMA_VERSION, TEMPLATE_LAYOUT_KEY } from "./keys";
import type { NodeLayout } from "../../features/settings/templates/model";


export interface CanvasViewport {
  x: number;
  y: number;
  zoom: number;
}




export type EdgeHandleMemory = Record<string, { sourceHandle: string; targetHandle: string }>;

export interface TemplateLayoutEntry {
  serverId: string;
  template: string;
  positions: NodeLayout;

  viewport?: CanvasViewport;

  handles?: EdgeHandleMemory;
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
  if (item.handles !== undefined) {
    if (typeof item.handles !== "object" || item.handles === null) return false;
    for (const pair of Object.values(item.handles as Record<string, unknown>)) {
      if (typeof pair !== "object" || pair === null) return false;
      const pairRecord = pair as { sourceHandle?: unknown; targetHandle?: unknown };
      if (typeof pairRecord.sourceHandle !== "string" || typeof pairRecord.targetHandle !== "string") {
        return false;
      }
    }
  }
  return true;
}

interface LayoutEnvelope {
  version: number;
  items: unknown[];
}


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


export function loadTemplateLayout(serverId: string, template: string): TemplateLayoutEntry | null {
  return loadTemplateLayouts().find((item) => item.serverId === serverId && item.template === template) ?? null;
}



export function saveTemplateLayout(
  serverId: string,
  template: string,
  positions: NodeLayout,
  viewport?: CanvasViewport,
  handles?: EdgeHandleMemory,
): void {
  const existing = loadTemplateLayout(serverId, template);
  const items = loadTemplateLayouts().filter((item) => !(item.serverId === serverId && item.template === template));
  items.push({ serverId, template, positions, viewport, handles: handles ?? existing?.handles });
  persist(items);
}


export function clearTemplateLayouts(): void {
  localStorage.removeItem(TEMPLATE_LAYOUT_KEY);
}
