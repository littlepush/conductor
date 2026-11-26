





import { get, request, send } from "./request";
import type { ServerEntry } from "./types";


export const SKIN_COLOR_KEYS = [
  "bg-base",
  "bg-panel",
  "bg-elevated",
  "bg-inset",
  "border-subtle",
  "border-strong",
  "text-primary",
  "text-secondary",
  "text-dim",
  "accent",
  "accent-soft",
  "ok",
  "warn",
  "err",
  "err-soft",
  "info",
] as const;

export type SkinColorKey = (typeof SKIN_COLOR_KEYS)[number];


export type SkinColors = Record<SkinColorKey, string>;


export interface CustomSkin {
  id: string;
  name: string;

  base_skin: string | null;
  colors: SkinColors;
  created_at: string;
  updated_at: string;
}


export interface CustomSkinsResult {
  items: CustomSkin[];
  total: number;
}


export interface CustomSkinPayload {
  name?: string;
  base_skin?: string | null;
  colors: SkinColors;
}


export function listCustomSkins(server: ServerEntry): Promise<CustomSkinsResult> {
  return get<CustomSkinsResult>(server, "/api/custom-skins");
}


export function createCustomSkin(server: ServerEntry, payload: CustomSkinPayload): Promise<CustomSkin> {
  return send<CustomSkin>(server, "POST", "/api/custom-skins", payload);
}


export function updateCustomSkin(
  server: ServerEntry,
  skinId: string,
  payload: Partial<CustomSkinPayload>,
): Promise<CustomSkin> {
  return send<CustomSkin>(server, "PUT", `/api/custom-skins/${skinId}`, payload);
}


export function removeCustomSkin(server: ServerEntry, skinId: string): Promise<null> {
  return request<null>(server, `/api/custom-skins/${skinId}`, { method: "DELETE" });
}
