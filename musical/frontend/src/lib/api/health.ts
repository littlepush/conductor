


import { get } from "./request";
import type { HealthInfo, ServerEntry } from "./types";


export function fetchHealth(server: ServerEntry): Promise<HealthInfo> {
  return get<HealthInfo>(server, "/api/health");
}
