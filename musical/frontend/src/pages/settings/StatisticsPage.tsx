import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { Tabs } from "../../components/Tabs";
import { OfflineNotice } from "../../features/settings/OfflineNotice";
import { ServerChips } from "../../features/settings/ServerChips";
import { useServersHealth } from "../../features/settings/hooks";
import {
  mapDailyBars,
  mapOutcomeSegments,
  mapShareBars,
  mapStatCards,
} from "../../features/settings/mappers";
import { fetchStats } from "../../lib/api/stats";
import type { StatsResponse } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { queryKeys } from "../../lib/query";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import styles from "./StatisticsPage.module.css";

// S3.7 设置 - Statistics（designs/web/screens/S3.7-设置-Statistics.png，走查批 G18）：
// 自 STORAGE 页拆出的服务器侧统计（浏览器本地数据留在 STORAGE 页）。
// 当前服务器 GET /api/stats 各组指标（api.md §14，daily_days 决定窗口：
// turns / jobs / daily_turns / tokens / provider_share / outcomes 跟随 7d/30d 切换），
// tokens available=false 时该卡隐藏。

interface StatisticsFixture {
  health: Record<string, import("../../features/settings/hooks").FixtureHealth>;
  statsByDays: Record<"7" | "30", StatsResponse>;
}

const DAILY_TABS = [
  { key: "7", label: "7d" },
  { key: "30", label: "30d" },
];

const SHARE_COLORS = ["var(--ok)", "var(--info)", "var(--warn)"] as const;

export function StatisticsPage() {
  const servers = useServersStore((s) => s.servers);
  const activeServer = useServersStore(selectActiveServer);
  const setActiveServer = useServersStore((s) => s.setActiveServer);
  const fx = useFixture<StatisticsFixture>("storage");
  if (fx.kind === "loading") return null;
  const fixtureData = fx.kind === "on" ? fx.data : null;

  return (
    <StatisticsBody
      servers={servers}
      activeServerId={activeServer?.id ?? null}
      setActiveServer={setActiveServer}
      fixtureData={fixtureData}
    />
  );
}

function StatisticsBody({
  servers,
  activeServerId,
  setActiveServer,
  fixtureData,
}: {
  servers: ReturnType<typeof useServersStore.getState>["servers"];
  activeServerId: string | null;
  setActiveServer: (id: string) => void;
  fixtureData: StatisticsFixture | null;
}) {
  const [dailyDays, setDailyDays] = useState<"7" | "30">("7");

  const fixtureHealth = fixtureData?.health ?? null;
  const health = useServersHealth(servers, fixtureHealth);
  const activeIndex = servers.findIndex((server) => server.id === activeServerId);
  const activeServer = activeIndex >= 0 ? servers[activeIndex] : null;
  const activeOnline = health[activeIndex]?.kind === "ok";

  const statsQuery = useQuery({
    queryKey: queryKeys.stats(activeServerId ?? "", dailyDays === "7" ? 7 : 30),
    enabled: activeServer !== null && activeOnline && fixtureData === null,
    retry: 0,
    queryFn: async () => {
      if (!activeServer) throw new Error("server not found");
      return fetchStats(activeServer, dailyDays === "7" ? 7 : 30);
    },
  });

  const stats = fixtureData?.statsByDays[dailyDays] ?? (statsQuery.isSuccess ? statsQuery.data : null);

  const handleRetry = () => {
    void statsQuery.refetch();
  };

  return (
    <div className={styles.page}>
      <div className={styles.title}>STATISTICS</div>
      <div className={styles.note}>server-side metrics · browser-local data lives in STORAGE</div>

      <div className={styles.sectionTitle}>SERVER · AGGREGATED STATS</div>
      <div className={styles.chips}>
        <ServerChips servers={servers} health={health} activeServerId={activeServerId} onSelect={setActiveServer} />
      </div>

      {activeServer && !activeOnline && fixtureData === null ? (
        <OfflineNotice serverName={activeServer.name} onRetry={handleRetry} />
      ) : stats ? (
        <ServerStats stats={stats} dailyDays={dailyDays} onDailyDays={(key) => setDailyDays(key as "7" | "30")} />
      ) : statsQuery.isError ? (
        <div className={styles.loading}>stats unavailable</div>
      ) : (
        <div className={styles.loading}>collecting stats…</div>
      )}
    </div>
  );
}

function ServerStats({
  stats,
  dailyDays,
  onDailyDays,
}: {
  stats: StatsResponse;
  dailyDays: "7" | "30";
  onDailyDays: (key: string) => void;
}) {
  const cards = mapStatCards(stats);
  const dailyBars = mapDailyBars(stats.daily_turns);
  const shareBars = mapShareBars(stats.provider_share);
  const outcomeSegments = mapOutcomeSegments(stats.outcomes);

  return (
    <>
      <div className={styles.cards}>
        <div className={styles.statCard}>
          <span className={styles.statLabel}>TURNS · {dailyDays}d</span>
          <span className={styles.statValue}>{cards.turns.count}</span>
          {cards.turns.delta !== null && (
            <span className={styles.statSub}>↑ {cards.turns.delta}% vs prev {dailyDays}d</span>
          )}
        </div>
        {stats.tokens.available && (
          <div className={styles.statCard}>
            <span className={styles.statLabel}>TOKENS · {dailyDays}d</span>
            <span className={styles.statValue}>{cards.tokens.total}</span>
            <span className={styles.statSub}>
              in {cards.tokens.input} · out {cards.tokens.output} · cache r {cards.tokens.cacheRead} ·
              cache w {cards.tokens.cacheWrite} · reasoning {cards.tokens.reasoningOutput}
            </span>
          </div>
        )}
        <div className={styles.statCard}>
          <span className={styles.statLabel}>JOBS · {dailyDays}d</span>
          <span className={styles.statValue}>{cards.jobs.count}</span>
          <span className={styles.statSub}>incl. {cards.jobs.formatterCount} formatter</span>
        </div>
        <div className={styles.statCard}>
          <span className={styles.statLabel}>SESSIONS · now</span>
          <span className={styles.statValue}>{cards.sessions.total}</span>
          <span className={styles.statSub}>
            snapshot · active {cards.sessions.active} · waiting {cards.sessions.waiting}
          </span>
        </div>
      </div>

      <div className={styles.panel}>
        <div className={styles.panelHead}>
          <span className={styles.panelLabel}>DAILY TURNS</span>
          <span className={styles.spacer} />
          <Tabs
            tabs={DAILY_TABS}
            active={dailyDays}
            onChange={onDailyDays}
            className={styles.dailyTabs}
          />
        </div>
        <div className={styles.bars}>
          {dailyBars.map((bar) => (
            <div className={styles.barCol} key={bar.date}>
              <span className={styles.barCount}>{bar.count}</span>
              <div
                className={`${styles.bar} ${bar.highlight ? styles.barHighlight : ""}`}
                style={{ height: `${Math.max(Math.round(bar.heightPct * 0.55 * 10) / 10, 2)}px` }}
                title={`${bar.date}: ${bar.count}`}
              />
            </div>
          ))}
        </div>
      </div>

      <div className={`${styles.panel} ${styles.compactPanel}`}>
        <div className={styles.panelHead}>
          <span className={styles.panelLabel}>PROVIDER SHARE · tokens {dailyDays}d</span>
        </div>
        <div className={styles.shareRows}>
          {shareBars.map((share) => (
            <div className={styles.shareRow} key={share.provider}>
              <span className={styles.shareName}>{share.provider}</span>
              <span className={styles.shareTrack}>
                {/* 填充条宽 = 占轨道的百分比（pct 直接换算 width 百分比） */}
                <span
                  className={styles.shareFill}
                  style={{ width: `${share.pct}%`, background: SHARE_COLORS[share.colorIndex] }}
                />
              </span>
              <span className={styles.sharePct}>{share.pct}%</span>
            </div>
          ))}
        </div>
      </div>

      <div className={`${styles.panel} ${styles.outcomesPanel}`}>
        <div className={styles.panelHead}>
          <span className={styles.panelLabel}>TURN OUTCOMES · {dailyDays}d</span>
        </div>
        <div className={styles.outcomeBar}>
          {outcomeSegments.map((segment) => (
            <span
              key={segment.status}
              style={{ width: `${segment.pct}%` }}
              className={
                segment.tone === "ok"
                  ? styles.outcomeSegOk
                  : segment.tone === "err"
                    ? styles.outcomeSegErr
                    : styles.outcomeSegDim
              }
              title={`${segment.status} ${segment.pct}%`}
            />
          ))}
        </div>
        <div className={styles.legend}>
          {outcomeSegments.map((segment) => (
            <span className={styles.legendItem} key={segment.status}>
              <span
                className={styles.legendDot}
                style={{
                  background:
                    segment.tone === "ok" ? "var(--ok)" : segment.tone === "err" ? "var(--err)" : "var(--text-dim)",
                }}
              />
              {segment.status} {segment.pct}%
            </span>
          ))}
        </div>
      </div>
    </>
  );
}
