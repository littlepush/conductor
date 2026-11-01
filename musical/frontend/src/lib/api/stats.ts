// api.md §14 用量统计：S3.5 Storage 页七组指标的数据来源。
// daily_days 决定窗口：daily_turns / tokens / provider_share / outcomes 跟随切换
// （缺省 7，只接受 7 / 30）。

import { get } from "./request";
import type { ServerEntry, StatsResponse } from "./types";

/** GET /api/stats?daily_days=7|30：七组统计指标。 */
export function fetchStats(server: ServerEntry, dailyDays: 7 | 30 = 7): Promise<StatsResponse> {
  return get<StatsResponse>(server, `/api/stats?daily_days=${dailyDays}`);
}
