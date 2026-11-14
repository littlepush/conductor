// api.md §11 模板 CRUD：编排工作流的声明式定义（2026-11-09 删除版本号语义，Issue #82，
// 每次覆盖更新自增）；创建 / 更新 / 读取的响应带 warnings 列表（T2 分流交付）。
// 校验接口（§11.4，模板校验单点化）：编辑器的校验数据源，前端不实现校验规则（Issue #92）。

import { get, request, send } from "./request";
import type { Paged, ServerEntry, Template, TemplateCanvasResource } from "./types";

/** 校验接口的响应体：errors 非空 = 保存会被 400 template_invalid 拒收；warnings 只提示不阻断。 */
export interface TemplateValidationIssue {
  message: string;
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

/** POST /api/templates：创建模板（重名 409 template_exists；违例 400 template_invalid）。 */
export function createTemplate(server: ServerEntry, body: Record<string, unknown>): Promise<Template> {
  return send<Template>(server, "POST", "/api/templates", body);
}

/** GET /api/templates：模板列表（按名排序，分页）。 */
export function listTemplates(server: ServerEntry, paging?: { limit?: number; offset?: number }): Promise<Paged<Template>> {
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

/** GET /api/templates/{name}：读取模板（404 not_found）。 */
export function getTemplate(server: ServerEntry, name: string): Promise<Template> {
  return get<Template>(server, `/api/templates/${encodeURIComponent(name)}`);
}

/** PUT /api/templates/{name}：覆盖更新。 */
export function updateTemplate(server: ServerEntry, name: string, body: Record<string, unknown>): Promise<Template> {
  return send<Template>(server, "PUT", `/api/templates/${encodeURIComponent(name)}`, body);
}

/** DELETE /api/templates/{name}：删除 → 200 {"deleted": "<name>"}（画布记录级联删除）。 */
export function deleteTemplate(server: ServerEntry, name: string): Promise<{ deleted: string }> {
  return request<{ deleted: string }>(server, `/api/templates/${encodeURIComponent(name)}`, { method: "DELETE" });
}

/** GET /api/templates/{name}/canvas：读取画布形态（api.md §11.5；404 canvas_not_found = 从未保存过）。 */
export function getTemplateCanvas(server: ServerEntry, name: string): Promise<TemplateCanvasResource> {
  return get<TemplateCanvasResource>(server, `/api/templates/${encodeURIComponent(name)}/canvas`);
}

/** PUT /api/templates/{name}/canvas：覆盖保存画布形态（请求体即画布 JSON 本身）。 */
export function updateTemplateCanvas(
  server: ServerEntry,
  name: string,
  canvas: Record<string, unknown>,
): Promise<TemplateCanvasResource> {
  return send<TemplateCanvasResource>(server, "PUT", `/api/templates/${encodeURIComponent(name)}/canvas`, canvas);
}
