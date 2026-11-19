// api.md §12.5 webroot 设置端点（work item #271）：GET / PUT
// /api/settings/webroot。提供页面的 podium 在进程内保存当前静态目录（path）
// 与启动目录（startup_path）：PUT 在写入入口完成目录校验（400 时当前值不变），
// 重启后重新使用启动配置。前端只在 Settings → Debug 页使用。

import { get, send } from "./request";
import type { ServerEntry, WebrootSettings } from "./types";

/** GET /api/settings/webroot：当前目录与启动目录。 */
export function getWebroot(server: ServerEntry): Promise<WebrootSettings> {
  return get<WebrootSettings>(server, "/api/settings/webroot");
}

/** PUT /api/settings/webroot：替换当前目录（服务端校验，400 时当前值不变）。 */
export function putWebroot(server: ServerEntry, path: string): Promise<WebrootSettings> {
  return send<WebrootSettings>(server, "PUT", "/api/settings/webroot", { path });
}
