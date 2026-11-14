import { useQuery, useQueryClient } from "@tanstack/react-query";

import { Button } from "../../components/Button";
import { Icon } from "../../components/icons";
import { OfflineNotice } from "../../features/settings/OfflineNotice";
import { ServerChips } from "../../features/settings/ServerChips";
import { useServersHealth } from "../../features/settings/hooks";
import { collectCollectedAt, mapProviderRows } from "../../features/settings/mappers";
import { fetchMetadata, listProviders } from "../../lib/api/providers";
import type { MetadataEnvelope, ProviderSummary } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { formatGeneratedAt } from "../../lib/format";
import { queryKeys } from "../../lib/query";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import styles from "./ProvidersPage.module.css";

// S3.4 设置 - Providers（designs/web/screens/S3.4-settings-providers.png）：
// 数据 = GET /api/providers（清单，collected_at 做状态点提示）+
// GET /api/providers/metadata（全量能力信封拼装：baton_version / generated_at /
// 每 provider 的 agent 与五类计数 + collecting 名单，api.md §6，Issue #184）。
// 查询键与 Composer 同用 queryKeys.metadata——serverEventSync 收到
// metadata_updated 帧失效前缀后本页自动重拉，逐 provider 更新。
// REFRESH 带 refresh=true 触发 podium 后台强制重采：请求立即返回旧值 +
// collecting 名单，按钮进入采集中状态，帧驱动收敛后恢复（异步强刷）。

interface ProvidersFixture {
  health: Record<string, import("../../features/settings/hooks").FixtureHealth>;
  metadata: MetadataEnvelope;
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

  // 与 Composer 同键（queryKeys.metadata）：metadata_updated 帧的前缀失效
  // 同时覆盖两处，本页随帧自动重拉（Issue #184）
  const metadataQuery = useQuery({
    queryKey: queryKeys.metadata(activeServerId ?? "", undefined),
    enabled: activeServer !== null && activeOnline && fixtureData === null,
    staleTime: 60_000,
    retry: 0,
    queryFn: async (): Promise<MetadataEnvelope> => {
      if (!activeServer) throw new Error("server not found");
      return (await fetchMetadata(activeServer)).data;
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

  const envelope = fixtureData?.metadata ?? (metadataQuery.isSuccess ? metadataQuery.data : null);
  // 后台正在排队重采的 provider 名单（拼装响应恒携带，Issue #184）：驱动
  // REFRESH 按钮的采集中状态与空表占位；帧到达 → 重拉 → 名单随收敛变空
  const collecting = envelope?.collecting ?? [];
  const collectedAt = fixtureData
    ? collectCollectedAt(fixtureData.providersList.items)
    : listQuery.isSuccess
      ? collectCollectedAt(listQuery.data.items)
      : {};

  const handleRefresh = () => {
    if (!activeServer || activeServerId === null || collecting.length > 0) return;
    // 异步强刷（Issue #184）：请求立即返回当前拼装数据（setQueryData 先行
    // 回填 collecting 名单让按钮进入采集中），后台逐 provider 采集经
    // metadata_updated 帧驱动重拉收敛
    void fetchMetadata(activeServer, undefined, true)
      .then((result) => {
        queryClient.setQueryData(queryKeys.metadata(activeServerId, undefined), result.data);
        void queryClient.invalidateQueries({ queryKey: queryKeys.providers(activeServerId) });
      })
      .catch(() => {
        // 强刷请求失败（离线等）：不动现有数据，等恢复后重试
      });
  };

  const handleRetry = () => {
    void queryClient.invalidateQueries({ queryKey: [activeServerId ?? "", "health"] });
  };

  return (
    <div className={styles.page}>
      <div className={styles.titleRow}>
        <div className={styles.title}>PROVIDERS</div>
        <span className={styles.spacer} />
        <Button
          variant="primary"
          className={styles.refreshButton}
          onClick={handleRefresh}
          disabled={collecting.length > 0}
        >
          <Icon name="refresh-cw" size={12} />
          {"\u00a0"}
          {collecting.length > 0 ? "COLLECTING…" : "REFRESH"}
        </Button>
      </div>

      <div className={styles.chips}>
        <ServerChips servers={servers} health={health} activeServerId={activeServerId} onSelect={setActiveServer} />
      </div>

      {activeServer && !activeOnline && fixtureData === null ? (
        <OfflineNotice serverName={activeServer.name} onRetry={handleRetry} />
      ) : envelope && (envelope.providers.length > 0 || collecting.length === 0) ? (
        <>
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
        // 查询进行中与首装空表（providers 空 + 后台在采）共用同一占位文案
        <div className={styles.loading}>collecting provider metadata…</div>
      )}
    </div>
  );
}
