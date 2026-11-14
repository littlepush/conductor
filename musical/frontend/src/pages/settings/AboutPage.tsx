import { useQuery } from "@tanstack/react-query";

import { LogoMark40 } from "../../components/logo/LogoMark40";
import { OfflineNotice } from "../../features/settings/OfflineNotice";
import { fetchHealth } from "../../lib/api/health";
import type { HealthInfo } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { queryKeys } from "../../lib/query";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import styles from "./AboutPage.module.css";

// S3.6 设置 - 关于（designs/web/screens/S3.6-settings-about.png，走查批 G19 改版）：
// 版本卡的 version / protocol 来自 GET /api/health（api.md §3，永不鉴权），
// 对当前服务器探活；探活失败显示离线提示与重试（不展示过期数据，§4.4）。
// 旧版的 FROM README 两段简介已按批 G19 移除，改为页面中部居中大 Logo
// （Logo Mark 40 资产放大到 104 + CONDUCTOR 字标）。

interface AboutFixtureData {
  health: Record<string, import("../../features/settings/hooks").FixtureHealth>;
  info: HealthInfo;
}

export function AboutPage() {
  const activeServer = useServersStore(selectActiveServer);
  const fx = useFixture<AboutFixtureData>("about");
  if (fx.kind === "loading") return null;
  const fixtureData = fx.kind === "on" ? fx.data.info : null;

  return (
    <AboutBody serverId={activeServer?.id ?? null} serverName={activeServer?.name ?? ""} fixtureData={fixtureData} />
  );
}

function AboutBody({
  serverId,
  serverName,
  fixtureData,
}: {
  serverId: string | null;
  serverName: string;
  fixtureData: HealthInfo | null;
}) {
  const health = useQuery({
    queryKey: queryKeys.health(serverId ?? ""),
    enabled: serverId !== null && fixtureData === null,
    retry: 0,
    queryFn: async (): Promise<HealthInfo> => {
      const server = useServersStore.getState().servers.find((item) => item.id === serverId);
      if (!server) throw new Error("server not found");
      return fetchHealth(server);
    },
  });

  const info = fixtureData ?? (health.isSuccess ? health.data : null);

  return (
    <div className={styles.page}>
      <div className={styles.title}>ABOUT</div>
      {info ? (
        <>
          <div className={styles.versionCard}>
            <div className={styles.versionMain}>CONDUCTOR web · v{info.version}</div>
            <div className={styles.versionSub}>
              expects report protocol v{info.protocol} · compatible with protocol-{info.protocol} podium
            </div>
          </div>
          {/* 走查批 G19：居中大 Logo（Mark 40 资产 2.6 倍放大 = 104 + 字标） */}
          <div className={styles.hero}>
            <div className={styles.heroMark}>
              <LogoMark40 className={styles.heroMarkSvg} />
            </div>
            <div className={styles.heroWord}>CONDUCTOR</div>
          </div>
        </>
      ) : health.isError ? (
        <OfflineNotice serverName={serverName} onRetry={() => void health.refetch()} />
      ) : (
        <div className={styles.loading}>connecting…</div>
      )}
    </div>
  );
}
