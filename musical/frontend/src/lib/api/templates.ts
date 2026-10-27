// api.md §11 模板 CRUD：编排工作流的声明式定义，版本由服务端管理（创建 version=1，
// 每次覆盖更新自增）；创建 / 更新 / 读取的响应带 warnings 列表（T2 分流交付）。

import { get, request, send } from "./request";
import type { Paged, ServerEntry, Template } from "./types";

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

/** PUT /api/templates/{name}：覆盖更新（version 自增；请求体里的 version 字段被忽略）。 */
export function updateTemplate(server: ServerEntry, name: string, body: Record<string, unknown>): Promise<Template> {
  return send<Template>(server, "PUT", `/api/templates/${encodeURIComponent(name)}`, body);
}

/** DELETE /api/templates/{name}：删除 → 200 {"deleted": "<name>"}。 */
export function deleteTemplate(server: ServerEntry, name: string): Promise<{ deleted: string }> {
  return request<{ deleted: string }>(server, `/api/templates/${encodeURIComponent(name)}`, { method: "DELETE" });
}
