import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { Button } from "../../components/Button";
import { Icon } from "../../components/icons";
import { OfflineNotice } from "../../features/settings/OfflineNotice";
import { ServerChips } from "../../features/settings/ServerChips";
import { useServersHealth } from "../../features/settings/hooks";
import { collectCollectedAt, mapProviderRows } from "../../features/settings/mappers";
import { fetchMetadata, listProviders } from "../../lib/api/providers";
import type { MetadataResult } from "../../lib/api/providers";
import type { MetadataEnvelope, ProviderSummary } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { formatGeneratedAt } from "../../lib/format";
import { queryKeys } from "../../lib/query";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import styles from "./ProvidersPage.module.css";

// S3.4 设置 - Providers（designs/web/screens/S3.4-设置-Providers.png）：
// 数据 = GET /api/providers（清单，collected_at 做状态点提示）+
// GET /api/providers/metadata（全量能力信封：baton_version / generated_at /
// 每 provider 的 agent 与五类计数，api.md §6）。REFRESH 带 refresh=true 强制重采；
// 缓存头 X-Podium-Cache（hit/miss）与 TTL 300s 展示在信息行。

interface ProvidersFixture {
  health: Record<string, import("../../features/settings/hooks").FixtureHealth>;
  metadata: MetadataEnvelope;
  cache: "hit" | "miss" | null;
  providersList: { items: ProviderSummary[] };
}

export function ProvidersPage() {
  const servers = useServersStore((s) => s.servers);
  const activeServer = useServersStore(selectActiveServer);
  const setActiveServer = useServersStore((s) => s.setActiveServer);
  const fx = useFixture<ProvidersFixture>("providers");
  if (fx.kind === "loading") return null;
  const fixtureData = fx.kind === "on" ? fx.data : null;

  return (
    <ProvidersBody
      servers={servers}
      activeServerId={activeServer?.id ?? null}
      setActiveServer={setActiveServer}
      fixtureData={fixtureData}
    />
  );
}

function ProvidersBody({
  servers,
  activeServerId,
  setActiveServer,
  fixtureData,
}: {
  servers: ReturnType<typeof useServersStore.getState>["servers"];
  activeServerId: string | null;
  setActiveServer: (id: string) => void;
  fixtureData: ProvidersFixture | null;
}) {
  const queryClient = useQueryClient();
  const fixtureHealth = fixtureData?.health ?? null;
  const health = useServersHealth(servers, fixtureHealth);

  const activeIndex = servers.findIndex((server) => server.id === activeServerId);
  const activeServer = activeIndex >= 0 ? servers[activeIndex] : null;
  const activeHealth = activeIndex >= 0 ? health[activeIndex] : null;
  const activeOnline = activeHealth?.kind === "ok";

  // refreshGeneration 进 queryKey：REFRESH 换新键重采，queryFn 从第二代起带 refresh=true
  const [refreshGeneration, setRefreshGeneration] = useState(0);
  const metadataQuery = useQuery({
    queryKey: [activeServerId ?? "", "providers-metadata", refreshGeneration],
    enabled: activeServer !== null && activeOnline && fixtureData === null,
    retry: 0,
    queryFn: async (): Promise<MetadataResult<MetadataEnvelope>> => {
      if (!activeServer) throw new Error("server not found");
      return fetchMetadata(activeServer, undefined, refreshGeneration > 0);
    },
  });

  const listQuery = useQuery({
    queryKey: queryKeys.providers(activeServerId ?? ""),
    enabled: activeServer !== null && activeOnline && fixtureData === null,
    retry: 0,
    queryFn: async () => {
      if (!activeServer) throw new Error("server not found");
      return listProviders(activeServer);
    },
  });

  const envelope = fixtureData?.metadata ?? (metadataQuery.isSuccess ? metadataQuery.data.data : null);
  const cacheHeader = fixtureData ? fixtureData.cache : metadataQuery.isSuccess ? metadataQuery.data.cache : null;
  const collectedAt = fixtureData
    ? collectCollectedAt(fixtureData.providersList.items)
    : listQuery.isSuccess
      ? collectCollectedAt(listQuery.data.items)
      : {};

  const handleRefresh = () => {
    setRefreshGeneration((generation) => generation + 1);
    if (activeServerId) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.providers(activeServerId) });
    }
  };

  const handleRetry = () => {
    void queryClient.invalidateQueries({ queryKey: [activeServerId ?? "", "health"] });
  };

  return (
    <div className={styles.page}>
      <div className={styles.title}>PROVIDERS</div>
      {/* 走查批 G10/G11 验收：界面不出现接口路径说明文；批 G17 补 MODELS 列口径 */}
      <div className={styles.note}>
        provider capability metadata · per server · refresh = re-probe · MODELS 列 = 组数/条目数（同名模型按账户/套餐归组）
      </div>

      <div className={styles.chips}>
        <ServerChips servers={servers} health={health} activeServerId={activeServerId} onSelect={setActiveServer} />
      </div>

      {activeServer && !activeOnline && fixtureData === null ? (
        <OfflineNotice serverName={activeServer.name} onRetry={handleRetry} />
      ) : envelope ? (
        <>
          <div className={styles.metaRow}>
            <span className={styles.metaText}>
              baton {envelope.baton_version} · generated {formatGeneratedAt(envelope.generated_at)} · scope: global ·
              cache {cacheHeader ?? "—"} · TTL 300s
            </span>
            <span className={styles.spacer} />
            <Button variant="ghost" onClick={handleRefresh}>
              <Icon name="refresh-cw" size={12} />
              {"\u00a0"}REFRESH
            </Button>
          </div>
          <div className={styles.table} role="table" aria-label="Providers">
            <div className={styles.head} role="row">
              <span>PROVIDER</span>
              <span>STATUS</span>
              <span>AGENT</span>
              <span>MODELS</span>
              <span>AGENTS</span>
              <span>SKILLS</span>
              <span>COMMANDS</span>
              <span>THOUGHT</span>
            </div>
            {mapProviderRows(envelope).map((row) => {
              // 悬停提示里的采集时间同样按本地时区显示（2026-11-07 时区修复）
              const collected = collectedAt[row.provider];
              return (
              <div
                className={`${styles.row} ${row.statusOk ? "" : styles.rowFailed}`}
                role="row"
                key={row.provider}
              >
                <span>{row.provider}</span>
                <span title={collected ? `collected at ${formatGeneratedAt(collected)}` : undefined}>
                  <span className={`${styles.statusDot} ${row.statusOk ? styles.dotOk : styles.dotErr}`} />
                  <span className={row.statusOk ? styles.statusOk : styles.statusErr}>{row.status}</span>
                </span>
                <span className={row.agent ? styles.cellAgent : styles.cellDim}>{row.agent ?? "–"}</span>
                <span>{row.models ?? "–"}</span>
                <span>{row.agents ?? "–"}</span>
                <span>{row.skills ?? "–"}</span>
                <span>{row.commands ?? "–"}</span>
                <span>{row.thought ?? "–"}</span>
              </div>
              );
            })}
          </div>
        </>
      ) : metadataQuery.isError ? (
        <div className={styles.loading}>metadata unavailable · {(metadataQuery.error as { code?: string }).code ?? "unknown"}</div>
      ) : (
        <div className={styles.loading}>collecting provider metadata…</div>
      )}
    </div>
  );
}
