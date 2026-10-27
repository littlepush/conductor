// api.md §3 健康检查：永不鉴权、不限来源，是服务器探活（S3.1）与
// About 页（S3.6）的数据源。

import { get } from "./request";
import type { HealthInfo, ServerEntry } from "./types";

/** GET /api/health → {status, version, protocol, baton_version}。 */
export function fetchHealth(server: ServerEntry): Promise<HealthInfo> {
  return get<HealthInfo>(server, "/api/health");
}
