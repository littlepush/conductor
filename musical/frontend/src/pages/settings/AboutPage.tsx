import { useQuery } from "@tanstack/react-query";

import { OfflineNotice } from "../../features/settings/OfflineNotice";
import { fetchHealth } from "../../lib/api/health";
import type { HealthInfo } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { queryKeys } from "../../lib/query";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import styles from "./AboutPage.module.css";

// S3.6 设置 - 关于（designs/web/screens/S3.6-设置-About.png）：
// 版本卡的 version / protocol 来自 GET /api/health（api.md §3，永不鉴权），
// 对当前服务器探活；探活失败显示离线提示与重试（不展示过期数据，§4.4）。
// FROM README 两段文字是根 README 的项目简介原文（用户内容保持原文）。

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
          <div className={styles.readme}>
            <div className={styles.readmeTitle}>FROM README</div>
            <p className={styles.readmeP1}>
              一个串联多个 Agent 来编排 workflow（工作流）的项目。它把不同的 Agent
              组织起来，在统一的编排下合作与竞争，最终完成用户交付的任务。
            </p>
            <p className={styles.readmeP2}>
              Conductor（指挥家）—— 就像乐团指挥一样，它不亲自演奏每种乐器，而是协调所有
              Agent，让它们按编排好的流程协同工作。podium = 指挥台（本地 server），baton =
              指挥棒（agent wrapper）。
            </p>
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
