// S3 系列页面共用的数据钩子：服务器探活（chip 状态点、离线判定、顶栏版本号）。
// 探活走 GET /api/health（api.md §3，永不鉴权）；fixture 态直接读固定数据，
// 一个请求都不发（像素对比的确定性要求）。

import { useQueries } from "@tanstack/react-query";

import { fetchHealth } from "../../lib/api/health";
import type { HealthInfo, ServerEntry } from "../../lib/api/types";
import { queryKeys } from "../../lib/query";

/** 单台服务器的探活结果。 */
export type ServerHealth =
  | { kind: "ok"; info: HealthInfo }
  | { kind: "fail" }
  | { kind: "pending" };

/** fixture 态的探活固定值（dev/fixtures 提供，按服务器 id 查找）。 */
export type FixtureHealth = { ok: true; info: HealthInfo } | { ok: false };

/**
 * 批量探活：与服务器清单一一对应返回状态。
 * fixtureMap 非 null（fixture 态）时不发请求，直接读固定值。
 */
export function useServersHealth(
  servers: ServerEntry[],
  fixtureMap: Record<string, FixtureHealth> | null,
): ServerHealth[] {
  const results = useQueries({
    queries: servers.map((server) => ({
      queryKey: queryKeys.health(server.id),
      queryFn: () => fetchHealth(server),
      // 探活失败重试无意义（离线是常态），离线状态要尽快透出
      retry: 0,
      staleTime: 30_000,
      enabled: fixtureMap === null,
    })),
  });

  return servers.map((server, index) => {
    if (fixtureMap !== null) {
      const fixed = fixtureMap[server.id];
      if (!fixed) return { kind: "pending" } as const;
      return fixed.ok ? ({ kind: "ok", info: fixed.info } as const) : ({ kind: "fail" } as const);
    }
    const query = results[index];
    if (query.isSuccess) return { kind: "ok", info: query.data } as const;
    if (query.isError) return { kind: "fail" } as const;
    return { kind: "pending" } as const;
  });
}
