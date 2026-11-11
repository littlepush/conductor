// api.md §4.8 自定义皮肤库：皮肤本体存每台 podium 的 custom_skins 表
// （schema v19），任何浏览器连到同一台服务器看到同一份皮肤库。GET 全量
// （created_at 升序，无分页信封）/ POST 创建（服务端生成 id 与时间戳）/
// PUT 子集更新 / DELETE 移除。校验违例 400 skin_invalid、重名 409
// skin_exists、id 不存在 404 not_found（统一错误形态由 request.ts 抛 ApiError）。

import { get, request, send } from "./request";
import type { ServerEntry } from "./types";

/** 16 个随皮肤颜色变量的键名（design-tokens.md §一.1，与服务端校验同一套）。 */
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

/** 16 键全量的颜色表（值为 # 开头的 6 或 8 位 hex，服务端统一小写存储）。 */
export type SkinColors = Record<SkinColorKey, string>;

/** 服务端自定义皮肤对象（api.md §4.8）。 */
export interface CustomSkin {
  id: string;
  name: string;
  /** 复制自哪个皮肤（纯展示元数据，不参与渲染；可为 null）。 */
  base_skin: string | null;
  colors: SkinColors;
  created_at: string;
  updated_at: string;
}

/** GET /api/custom-skins 全量响应（无分页信封，total = items 长度）。 */
export interface CustomSkinsResult {
  items: CustomSkin[];
  total: number;
}

/** POST / PUT 请求体（PUT 任意子集，至少一键由调用方保证）。 */
export interface CustomSkinPayload {
  name?: string;
  base_skin?: string | null;
  colors: SkinColors;
}

/** GET /api/custom-skins：全量清单，按 created_at 升序（先建的在前，卡片顺序稳定）。 */
export function listCustomSkins(server: ServerEntry): Promise<CustomSkinsResult> {
  return get<CustomSkinsResult>(server, "/api/custom-skins");
}

/** POST /api/custom-skins：创建（id / created_at / updated_at 服务端生成）。 */
export function createCustomSkin(server: ServerEntry, payload: CustomSkinPayload): Promise<CustomSkin> {
  return send<CustomSkin>(server, "POST", "/api/custom-skins", payload);
}

/** PUT /api/custom-skins/{id}：更新子集（name / base_skin / colors 给哪个改哪个）。 */
export function updateCustomSkin(
  server: ServerEntry,
  skinId: string,
  payload: Partial<CustomSkinPayload>,
): Promise<CustomSkin> {
  return send<CustomSkin>(server, "PUT", `/api/custom-skins/${skinId}`, payload);
}

/** DELETE /api/custom-skins/{id}：移除（204；服务端无引用，选中回退由前端处理）。 */
export function removeCustomSkin(server: ServerEntry, skinId: string): Promise<null> {
  return request<null>(server, `/api/custom-skins/${skinId}`, { method: "DELETE" });
}
