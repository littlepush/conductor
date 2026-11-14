import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { Tabs } from "../../components/Tabs";
import { OfflineNotice } from "../../features/settings/OfflineNotice";
import { ServerChips } from "../../features/settings/ServerChips";
import { useServersHealth } from "../../features/settings/hooks";
import {
  mapDailyBars,
  mapOutcomeSegments,
  mapStatCards,
} from "../../features/settings/mappers";
import { fetchStats } from "../../lib/api/stats";
import type { StatsResponse } from "../../lib/api/types";
import { formatTokenCount } from "../../lib/format";
import { useFixture } from "../../lib/fixture";
import { queryKeys } from "../../lib/query";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import styles from "./StatisticsPage.module.css";

// S3.7 设置 - Statistics（designs/web/screens/S3.7-settings-statistics.png，走查批 G18）：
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

const CHART_COLORS = ["var(--accent)", "var(--info)", "var(--warn)", "var(--text-secondary)", "var(--text-dim)"];
const TOKEN_TYPES = [
  { key: "input", label: "Input" },
  { key: "output", label: "Output" },
  { key: "cache_read", label: "Cache read" },
  { key: "cache_write", label: "Cache write" },
  { key: "reasoning_output", label: "Reasoning" },
] as const;

function formatStatTokens(value: number): string {
  if (Math.abs(value) >= 1_000_000_000) {
    return `${Number((value / 1_000_000_000).toFixed(2))}B`;
  }
  return formatTokenCount(value);
}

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

export function ServerStats({
  stats,
  dailyDays,
  onDailyDays,
}: {
  stats: StatsResponse;
  dailyDays: "7" | "30";
  onDailyDays: (key: string) => void;
}) {
  const [trendProvider, setTrendProvider] = useState("all");
  const [trendMode, setTrendMode] = useState<"daily" | "rolling">("daily");
  const [nonzeroOnly, setNonzeroOnly] = useState(false);
  const cards = mapStatCards(stats);
  const dailyBars = mapDailyBars(stats.daily_turns);
  const outcomeSegments = mapOutcomeSegments(stats.outcomes);
  const providers = stats.provider_tokens?.filter((item) => item.total > 0) ?? [];
  const maxType = Math.max(0, ...providers.flatMap((item) => TOKEN_TYPES.map((type) => item[type.key])));
  const shares = stats.provider_share.filter((item) => item.tokens > 0);
  const topShares = shares.slice(0, 4).map((item) => ({ name: item.provider, tokens: item.tokens }));
  const otherTokens = shares.slice(4).reduce((sum, item) => sum + item.tokens, 0);
  if (otherTokens > 0) topShares.push({ name: "Other", tokens: otherTokens });
  const shareTotal = topShares.reduce((sum, item) => sum + item.tokens, 0);
  const exactPcts = topShares.map((item) => item.tokens * 100 / shareTotal);
  const roundedPcts = exactPcts.map(Math.floor);
  const remainderOrder = exactPcts.map((pct, index) => ({ index, fraction: pct - roundedPcts[index] })).sort((a, b) => b.fraction - a.fraction);
  for (const item of remainderOrder.slice(0, 100 - roundedPcts.reduce((sum, pct) => sum + pct, 0))) roundedPcts[item.index] += 1;
  const dailyTokens = stats.daily_tokens ?? [];
  const rolling = trendMode === "rolling" && dailyDays === "30" && trendProvider === "all" && stats.trend_history?.length === 6;
  const trendHistory = [...(stats.trend_history ?? []), ...dailyTokens];
  const trendValues = dailyTokens.map((day, index) => rolling
    ? trendHistory.slice(index, index + 7).reduce((sum, item) => sum + item.total, 0)
    : trendProvider === "all" ? day.total : day.providers.find((item) => item.provider === trendProvider)?.total ?? 0);
  const trendMax = Math.max(0, ...trendValues);

  return (
    <>
      <div className={styles.windowRow}><span>USAGE · LAST {dailyDays} UTC DAYS</span><Tabs tabs={DAILY_TABS} active={dailyDays} onChange={onDailyDays} className={styles.dailyTabs} /></div>
      <div className={styles.cards}>
        <div className={styles.statCard}>
          <span className={styles.statLabel}>TOKENS · {dailyDays}d</span>
          <span className={styles.statValue}>{stats.tokens.available ? formatStatTokens(stats.tokens.total) : "—"}</span>
          <span className={styles.statSub}>{stats.coverage ? `${stats.coverage.reported_turns} / ${stats.coverage.turns} turns reported` : "token reporting unavailable"}</span>
        </div>
        <div className={styles.statCard}><span className={styles.statLabel}>DAILY AVERAGE</span><span className={styles.statValue}>{stats.tokens.available ? formatStatTokens(stats.tokens.total / Number(dailyDays)) : "—"}</span><span className={styles.statSub}>tokens per UTC day</span></div>
        <div className={styles.statCard}>
          <span className={styles.statLabel}>TURNS · {dailyDays}d</span>
          <span className={styles.statValue}>{cards.turns.count}</span>
          {cards.turns.delta !== null && (
            <span className={styles.statSub}>↑ {cards.turns.delta}% vs prev {dailyDays}d</span>
          )}
        </div>
        <div className={styles.statCard}>
          <span className={styles.statLabel}>SESSIONS · now</span>
          <span className={styles.statValue}>{cards.sessions.total}</span>
          <span className={styles.statSub}>
            snapshot · active {cards.sessions.active} · waiting {cards.sessions.waiting}
          </span>
        </div>
      </div>

      <div className={styles.chartGrid}>
        <section className={styles.panel} aria-label="Provider token share">
          <div className={styles.panelLabel}>PROVIDER SHARE · TOKENS</div>
          {shareTotal === 0 ? <p className={styles.empty}>No token data reported</p> : <div className={styles.shareLayout}>
            <div className={styles.donutWrap}>
              <svg className={styles.donut} viewBox="0 0 120 120" role="img" aria-label="Provider token share chart">
                <circle cx="60" cy="60" r="46" fill="none" stroke="var(--bg-inset)" strokeWidth="16" />
                {topShares.map((share, index) => {
                  const length = share.tokens / shareTotal * 289.027;
                  const offset = topShares.slice(0, index).reduce((sum, item) => sum + item.tokens / shareTotal * 289.027, 0);
                  return <circle key={share.name} cx="60" cy="60" r="46" fill="none" stroke={CHART_COLORS[index]} strokeWidth="16" strokeDasharray={`${length} 289.027`} strokeDashoffset={-offset} transform="rotate(-90 60 60)"><title>{share.name}: {roundedPcts[index]}% · {share.tokens.toLocaleString()} tokens</title></circle>;
                })}
              </svg>
              <div className={styles.donutCenter}><strong>{formatStatTokens(shareTotal)}</strong><span>tokens</span></div>
            </div>
            <div className={styles.donutList}>
              {topShares.map((share, index) => <div className={styles.donutRow} key={share.name}><span className={styles.legendDot} style={{ background: CHART_COLORS[index] }} /><span>{share.name}</span><span>{formatStatTokens(share.tokens)}</span><strong>{roundedPcts[index]}%</strong></div>)}
              {shares.length > 4 && <details><summary>Show providers in Other</summary>{shares.slice(4).map((item) => <div key={item.provider}>{item.provider} · {item.tokens.toLocaleString()}</div>)}</details>}
            </div>
          </div>}
        </section>
        <section className={styles.panel} aria-label="Token categories by provider">
          <div className={styles.panelHead}><span className={styles.panelLabel}>TOKEN TYPES BY PROVIDER</span><span className={styles.spacer} /><label className={styles.controlLabel}><input type="checkbox" checked={nonzeroOnly} onChange={(event) => setNonzeroOnly(event.target.checked)} /> Nonzero only</label></div>
          {providers.length === 0 ? <p className={styles.empty}>No provider token breakdown</p> : <div className={styles.providerGroups}>{providers.map((provider) => <div className={styles.providerGroup} key={provider.provider}>
            <div className={styles.providerHead}><strong>{provider.provider}</strong><span>{formatStatTokens(provider.total)} tokens</span></div>
            {TOKEN_TYPES.filter((type) => !nonzeroOnly || provider[type.key] > 0).map((type, index) => <div className={styles.typeRow} key={type.key} tabIndex={0} title={`${provider.provider} · ${type.label}: ${provider[type.key].toLocaleString()} tokens`}><span>{type.label}</span><span className={styles.typeTrack}><span style={{ width: `${maxType ? provider[type.key] / maxType * 100 : 0}%`, background: CHART_COLORS[index] }} /></span><strong>{formatStatTokens(provider[type.key])}</strong></div>)}
          </div>)}</div>}
        </section>
      </div>

      <section className={styles.panel} aria-label="Daily token trend">
        <div className={styles.panelHead}><span className={styles.panelLabel}>TOKEN TREND · UTC</span><span className={styles.spacer} /><div className={styles.trendControls}>
          <select aria-label="Trend provider" value={trendProvider} onChange={(event) => { setTrendProvider(event.target.value); setTrendMode("daily"); }}><option value="all">All providers</option>{providers.map((item) => <option key={item.provider} value={item.provider}>{item.provider}</option>)}</select>
          {dailyDays === "30" && trendProvider === "all" && stats.trend_history?.length === 6 && <select aria-label="Trend grouping" value={trendMode} onChange={(event) => setTrendMode(event.target.value as "daily" | "rolling")}><option value="daily">Daily</option><option value="rolling">Last 7 days</option></select>}
        </div></div>
        {dailyTokens.length === 0 || !stats.tokens.available ? <p className={styles.empty}>No token data reported</p> : <><div className={styles.trendChart}>{dailyTokens.map((day, index) => {
          const reported = trendProvider === "all" ? day.reported_turns : day.providers.find((item) => item.provider === trendProvider)?.reported_turns ?? 0;
          const unavailable = reported === 0 && !rolling;
          return <div className={styles.trendColumn} key={day.date} tabIndex={0} title={`${day.date}: ${unavailable ? "not reported" : `${trendValues[index].toLocaleString()} tokens`}`} aria-label={`${day.date}: ${unavailable ? "not reported" : `${trendValues[index].toLocaleString()} tokens`}`}>
          <span className={styles.trendValue}>{dailyDays === "7" || index % 5 === 0 ? unavailable ? "—" : formatStatTokens(trendValues[index]) : ""}</span>
          <span className={`${styles.trendBar} ${unavailable ? styles.noReport : ""}`} style={{ height: `${trendMax ? Math.max(2, trendValues[index] / trendMax * 110) : 2}px` }} />
          <span className={styles.trendDate}>{dailyDays === "7" || index % 5 === 0 || index === dailyTokens.length - 1 ? day.date.slice(5) : ""}</span>
        </div>; })}</div><div className={styles.trendNote}>UTC calendar days{stats.range?.end === new Date().toISOString().slice(0, 10) ? " · today is still in progress" : ""} · — means no token data reported</div></>}
      </section>

      <div className={styles.panel}>
        <div className={styles.panelHead}>
          <span className={styles.panelLabel}>DAILY TURNS</span>
          <span className={styles.spacer} />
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
        <div className={styles.jobsNote}>Jobs {cards.jobs.count} · including {cards.jobs.formatterCount} formatter</div>
      </div>
    </>
  );
}
