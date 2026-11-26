



import { get } from "./request";
import type { ServerEntry, StatsResponse } from "./types";


export function fetchStats(server: ServerEntry, dailyDays: 7 | 30 = 7): Promise<StatsResponse> {
  return get<StatsResponse>(server, `/api/stats?daily_days=${dailyDays}`);
}
