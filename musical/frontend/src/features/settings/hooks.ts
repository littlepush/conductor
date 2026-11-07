// S3 系列页面共用的数据钩子：服务器探活（chip 状态点、离线判定、顶栏版本号）
// 与综合状态聚合（顶栏徽章 / 移动端状态点）。探活走 GET /api/health（api.md §3，
// 永不鉴权）；fixture 态直接读固定数据，一个请求都不发（像素对比的确定性要求）。

import { useSyncExternalStore } from "react";

import { useQueries } from "@tanstack/react-query";

import { fetchHealth } from "../../lib/api/health";
import type { HealthInfo, ServerEntry } from "../../lib/api/types";
import { lastConnectionState, onConnectionState } from "../../lib/ws/client";
import { queryKeys } from "../../lib/query";
import { markServerSeen } from "./lastSeen";

/** 单台服务器的探活结果；ok 时附带请求耗时（S3.1 LATENCY 列）。 */
export type ServerHealth =
  | { kind: "ok"; info: HealthInfo; latencyMs: number }
  | { kind: "fail" }
  | { kind: "pending" };

/** fixture 态的探活固定值（dev/fixtures 提供，按服务器 id 查找）。 */
export type FixtureHealth =
  | { ok: true; info: HealthInfo; latencyMs?: number }
  | { ok: false };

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
      queryKey: queryKeys.healthProbe(server.id),
      // 探活失败重试无意义（离线是常态），离线状态要尽快透出
      retry: 0,
      staleTime: 30_000,
      // 15 秒可见时轮询（2026-11-07 断线呈现重设计）：探活结果不再依赖窗口
      // 焦点等偶发触发，徽章 / 状态不会长期停留在旧结果；页面不可见时暂停
      refetchInterval: () => (document.visibilityState === "visible" ? 15_000 : false),
      enabled: fixtureMap === null,
      queryFn: async () => {
        const startedAt = performance.now();
        const info = await fetchHealth(server);
        // 探活成功 → 记录「上次在线」时刻（S3.1 离线卡 last seen 的数据源）
        markServerSeen(server.id);
        return { info, latencyMs: Math.max(1, Math.round(performance.now() - startedAt)) };
      },
    })),
  });

  return servers.map((server, index) => {
    if (fixtureMap !== null) {
      const fixed = fixtureMap[server.id];
      if (!fixed) return { kind: "pending" } as const;
      return fixed.ok
        ? ({ kind: "ok", info: fixed.info, latencyMs: fixed.latencyMs ?? 0 } as const)
        : ({ kind: "fail" } as const);
    }
    const query = results[index];
    if (query.isSuccess) {
      return { kind: "ok", info: query.data.info, latencyMs: query.data.latencyMs } as const;
    }
    if (query.isError) return { kind: "fail" } as const;
    return { kind: "pending" } as const;
  });
}

/** 单台服务器的综合状态（2026-11-07 断线呈现重设计，顶栏徽章 / 移动端状态点）。 */
export type ServerStatus =
  | { kind: "online"; info: HealthInfo | null; latencyMs: number | null }
  | { kind: "reconnecting"; info: HealthInfo | null; latencyMs: number | null }
  | { kind: "offline" };

/**
 * 逐服务器聚合探活缓存与 WS 数据通道连接状态广播（client.ts 注册表）：
 * - offline：探活失败——服务端 HTTP 层面不可达，唯一的「服务端断线」判定；
 * - reconnecting：探活成功但数据通道处于 closed（自动重连进行中）；
 * - online：其余情况（探活成功且通道正常 / 未订阅通道 / 探活尚未首次决出——
 *   开页闪红比短暂乐观更伤人，pending 记 online）。
 *
 * 「数据通道断了」不等于「服务端离线」：两套状态源独立，本 hook 是它们
 * 唯一的汇合点（2026-11-07 用户口径，Issue #68）。
 */
export function useServerStatus(
  servers: ServerEntry[],
  fixtureMap: Record<string, FixtureHealth> | null,
): ServerStatus[] {
  const health = useServersHealth(servers, fixtureMap);

  // 一次订阅整组服务器；快照用「id=状态」拼接串（原始值、引用稳定，满足
  // useSyncExternalStore 的缓存约定），任一服务器状态变化都触发重渲染。
  const connectionSnapshot = useSyncExternalStore(
    (onChange) => {
      const unsubscribes = servers.map((server) =>
        onConnectionState(server.id, () => onChange()),
      );
      return () => unsubscribes.forEach((unsubscribe) => unsubscribe());
    },
    () =>
      servers
        .map((server) => `${server.id}=${lastConnectionState(server.id) ?? "-"}`)
        .join(","),
  );
  const channelStates = new Map(
    connectionSnapshot.split(",").map((entry) => {
      const separator = entry.indexOf("=");
      return [entry.slice(0, separator), entry.slice(separator + 1)] as const;
    }),
  );

  return servers.map((server, index) => {
    const probe = health[index];
    if (probe.kind === "fail") {
      return { kind: "offline" } as const;
    }
    if (probe.kind === "ok") {
      return channelStates.get(server.id) === "closed"
        ? ({ kind: "reconnecting", info: probe.info, latencyMs: probe.latencyMs } as const)
        : ({ kind: "online", info: probe.info, latencyMs: probe.latencyMs } as const);
    }
    return { kind: "online", info: null, latencyMs: null } as const;
  });
}
