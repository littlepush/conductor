// api.md §11 模板 CRUD：编排工作流的声明式定义（2026-11-09 删除版本号语义，Issue #82，
// 每次覆盖更新自增）；创建 / 更新 / 读取的响应带 warnings 列表（T2 分流交付）。
// 校验接口（§11.4，模板校验单点化）：编辑器的校验数据源，前端不实现校验规则（Issue #92）。

import { get, send } from "./request";
import type { Paged, ServerEntry, Template, TemplateCanvasResource } from "./types";

/** 校验接口的响应体：errors 非空 = 保存会被 400 template_invalid 拒收；warnings 只提示不阻断。 */
export interface TemplateValidationIssue {
  severity?: "error" | "warning";
  code?: string;
  message: string;
  path?: Array<string | number>;
  step_id?: string;
  rule_index?: number;
  field?: string;
}

export interface TemplateValidationReport {
  errors: string[];
  warnings: string[];
  issues?: TemplateValidationIssue[];
}

/** POST /api/templates/validate：与保存同一套检查的静态校验（不保存、不做重名检查）。 */
export function validateTemplateBody(server: ServerEntry, body: Record<string, unknown>): Promise<TemplateValidationReport> {
  return send<TemplateValidationReport>(server, "POST", "/api/templates/validate", body);
}

export interface TemplateOriginal {
  body: Record<string, unknown>;
  canvas: Record<string, unknown> | null;
}

export interface SaveTemplateRequest {
  request_id: string;
  original_name: string | null;
  original: TemplateOriginal | null;
  body: Record<string, unknown>;
  canvas: Record<string, unknown> | null;
}

/** Atomically create, update, or rename a template and its canvas. */
export function saveTemplate(server: ServerEntry, payload: SaveTemplateRequest): Promise<Template> {
  return send<Template>(server, "POST", "/api/templates/save", payload);
}

async function listTemplatePage(server: ServerEntry, paging: { limit?: number; offset?: number }): Promise<Paged<Template>> {
  const params = new URLSearchParams();
  if (paging?.limit !== undefined) {
    params.set("limit", String(paging.limit));
  }
  if (paging?.offset !== undefined) {
    params.set("offset", String(paging.offset));
  }
  const query = params.size > 0 ? `?${params.toString()}` : "";
  return get<Paged<Template>>(server, `/api/templates${query}`);
}

/** GET /api/templates: an explicit page, or every page when paging is omitted. */
export async function listTemplates(server: ServerEntry, paging?: { limit?: number; offset?: number }): Promise<Paged<Template>> {
  if (paging !== undefined) return listTemplatePage(server, paging);
  const items: Template[] = [];
  const limit = 200;
  let total = 0;
  do {
    const page = await listTemplatePage(server, { limit, offset: items.length });
    total = page.total;
    items.push(...page.items);
    if (page.items.length === 0) break;
  } while (items.length < total);
  return { items, total };
}

/** GET /api/templates/{name}：读取模板（404 not_found）。 */
export function getTemplate(server: ServerEntry, name: string): Promise<Template> {
  return get<Template>(server, `/api/templates/${encodeURIComponent(name)}`);
}

/** Delete the current content after loading the full body/canvas baseline. */
export async function deleteTemplate(server: ServerEntry, name: string): Promise<{ deleted: string }> {
  const current = await getTemplate(server, name);
  return send<{ deleted: string }>(server, "POST", "/api/templates/delete", {
    request_id: crypto.randomUUID(),
    name,
    original: { body: current.body, canvas: current.canvas ?? null },
  });
}

/** GET /api/templates/{name}/canvas：读取画布形态（api.md §11.5；404 canvas_not_found = 从未保存过）。 */
export function getTemplateCanvas(server: ServerEntry, name: string): Promise<TemplateCanvasResource> {
  return get<TemplateCanvasResource>(server, `/api/templates/${encodeURIComponent(name)}/canvas`);
}
