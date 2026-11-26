



import { useSyncExternalStore } from "react";

import { useQueries } from "@tanstack/react-query";

import { fetchHealth } from "../../lib/api/health";
import type { HealthInfo, ServerEntry } from "../../lib/api/types";
import { lastConnectionState, onConnectionState } from "../../lib/ws/client";
import { queryKeys } from "../../lib/query";
import { markServerSeen } from "./lastSeen";


export type ServerHealth =
  | { kind: "ok"; info: HealthInfo; latencyMs: number }
  | { kind: "fail" }
  | { kind: "pending" };


export type FixtureHealth =
  | { ok: true; info: HealthInfo; latencyMs?: number }
  | { ok: false };





export function useServersHealth(
  servers: ServerEntry[],
  fixtureMap: Record<string, FixtureHealth> | null,
): ServerHealth[] {
  const results = useQueries({
    queries: servers.map((server) => ({
      queryKey: queryKeys.healthProbe(server.id),

      retry: 0,
      staleTime: 30_000,


      refetchInterval: () => (document.visibilityState === "visible" ? 15_000 : false),
      enabled: fixtureMap === null,
      queryFn: async () => {
        const startedAt = performance.now();
        const info = await fetchHealth(server);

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


export type ServerStatus =
  | { kind: "online"; info: HealthInfo | null; latencyMs: number | null }
  | { kind: "reconnecting"; info: HealthInfo | null; latencyMs: number | null }
  | { kind: "offline" };











export function useServerStatus(
  servers: ServerEntry[],
  fixtureMap: Record<string, FixtureHealth> | null,
): ServerStatus[] {
  const health = useServersHealth(servers, fixtureMap);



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
