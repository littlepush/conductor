import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { Tabs } from "../../components/Tabs";
import { OfflineNotice } from "../../features/settings/OfflineNotice";
import { ServerChips } from "../../features/settings/ServerChips";
import { useServersHealth } from "../../features/settings/hooks";
import {
  mapDailyBars,
  mapStatCards,
} from "../../features/settings/mappers";
import { fetchStats } from "../../lib/api/stats";
import type {
  StatsResponse,
  StatsTimingHistogram,
  StatsTimingSummary,
  TokenBreakdown,
} from "../../lib/api/types";
import { formatTokenCount } from "../../lib/format";
import { useFixture } from "../../lib/fixture";
import { queryKeys } from "../../lib/query";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import styles from "./StatisticsPage.module.css";

interface StatisticsFixture {
  health: Record<string, import("../../features/settings/hooks").FixtureHealth>;
  statsByDays: Record<"7" | "30", StatsResponse>;
}

type TokenKey =
  | "input"
  | "cache_read"
  | "cache_write"
  | "output"
  | "reasoning_output";
type TimingMetric = "wall" | "tool" | "human" | "agent";
type TimingPartKey = "agent" | "tool" | "human";

const DAILY_TABS = [
  { key: "7", label: "7d" },
  { key: "30", label: "30d" },
];
const TOKEN_TYPES: { key: TokenKey; label: string; color: string }[] = [
  { key: "input", label: "Input", color: "var(--accent)" },
  { key: "cache_read", label: "Cache read", color: "var(--info)" },
  { key: "cache_write", label: "Cache write", color: "var(--text-secondary)" },
  { key: "output", label: "Output", color: "var(--ok)" },
  { key: "reasoning_output", label: "Reasoning", color: "var(--warn)" },
];
const TIMING_PARTS = [
  { key: "agent", valueKey: "agent_ms", label: "Agent execution", shortLabel: "Agent", color: "var(--accent)" },
  { key: "tool", valueKey: "tool_ms", label: "Tool calls", shortLabel: "Tool", color: "var(--info)" },
  { key: "human", valueKey: "human_ms", label: "Wait for human", shortLabel: "Human", color: "var(--warn)" },
] as const;
const DISTRIBUTION_METRICS: { key: TimingMetric; label: string; color: string }[] = [
  { key: "wall", label: "Total", color: "var(--text-secondary)" },
  { key: "tool", label: "Tool", color: "var(--info)" },
  { key: "human", label: "Human", color: "var(--warn)" },
  { key: "agent", label: "Agent", color: "var(--accent)" },
];

export function statisticsRefetchInterval(): number | false {
  return document.visibilityState === "visible" ? 30_000 : false;
}

function moveChartFocus(
  event: React.KeyboardEvent<HTMLElement>,
  index: number,
  count: number,
  onClear: () => void,
): void {
  if (event.key === "Escape") {
    event.preventDefault();
    onClear();
    return;
  }
  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
  event.preventDefault();
  const offset = event.key === "ArrowRight" ? 1 : -1;
  const nextIndex = (index + offset + count) % count;
  const nextItem = event.currentTarget.parentElement?.children[nextIndex];
  if (nextItem instanceof HTMLElement) nextItem.focus();
}

function formatStatTokens(value: number): string {
  if (Math.abs(value) >= 1_000_000_000) {
    return `${Number((value / 1_000_000_000).toFixed(2))}B`;
  }
  return formatTokenCount(value);
}

function formatDuration(value: number | null): string {
  if (value === null) return "—";
  if (value < 1_000) return `${Math.round(value)}ms`;
  if (value < 60_000) return `${Number((value / 1_000).toFixed(1))}s`;
  if (value < 3_600_000) {
    const minutes = Math.floor(value / 60_000);
    const seconds = Math.floor((value % 60_000) / 1_000);
    return seconds ? `${minutes}m ${seconds}s` : `${minutes}m`;
  }
  const hours = Math.floor(value / 3_600_000);
  const minutes = Math.floor((value % 3_600_000) / 60_000);
  return minutes ? `${hours}h ${minutes}m` : `${hours}h`;
}

function formatChartDate(value: string): string {
  const date = new Date(`${value}T00:00:00Z`);
  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  }).format(date);
}

function roundedTenths(values: number[]): number[] {
  const total = values.reduce((sum, value) => sum + value, 0);
  if (total === 0) return values.map(() => 0);
  const exact = values.map((value) => (value * 1_000) / total);
  const floors = exact.map(Math.floor);
  let remaining = 1_000 - floors.reduce((sum, value) => sum + value, 0);
  const order = exact
    .map((value, index) => ({ index, fraction: value - floors[index] }))
    .sort((left, right) => right.fraction - left.fraction);
  for (const item of order) {
    if (remaining === 0) break;
    floors[item.index] += 1;
    remaining -= 1;
  }
  return floors;
}

function tokenTitle(day: TokenBreakdown & { date: string }): string {
  const parts = TOKEN_TYPES.map(
    (type) => `${type.label}: ${day[type.key].toLocaleString()}`,
  );
  return `${day.date} · ${parts.join(" · ")} · Total: ${day.total.toLocaleString()}`;
}

function histogramLabel(lowerMs: number, upperMs: number | null): string {
  if (upperMs === null) return "60m+";
  const labels: Record<number, string> = {
    1: "1ms–1s",
    1_000: "1s–10s",
    10_000: "10s–60s",
    60_000: "1m–5m",
    300_000: "5m–15m",
    900_000: "15m–60m",
  };
  return labels[lowerMs] ?? `${formatDuration(lowerMs)}–${formatDuration(upperMs)}`;
}

function outcomeLabel(status: string): string {
  if (status === "completed") return "Successful";
  return status.charAt(0).toUpperCase() + status.slice(1);
}

export function StatisticsPage() {
  const servers = useServersStore((state) => state.servers);
  const activeServer = useServersStore(selectActiveServer);
  const setActiveServer = useServersStore((state) => state.setActiveServer);
  const fixture = useFixture<StatisticsFixture>("storage");
  if (fixture.kind === "loading") return null;
  return (
    <StatisticsBody
      servers={servers}
      activeServerId={activeServer?.id ?? null}
      setActiveServer={setActiveServer}
      fixtureData={fixture.kind === "on" ? fixture.data : null}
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
  const health = useServersHealth(servers, fixtureData?.health ?? null);
  const activeIndex = servers.findIndex((server) => server.id === activeServerId);
  const activeServer = activeIndex >= 0 ? servers[activeIndex] : null;
  const activeOnline = health[activeIndex]?.kind === "ok";
  const statsQuery = useQuery({
    queryKey: queryKeys.stats(activeServerId ?? "", dailyDays === "7" ? 7 : 30),
    enabled: activeServer !== null && activeOnline && fixtureData === null,
    retry: 0,
    refetchInterval: statisticsRefetchInterval,
    refetchOnWindowFocus: "always",
    queryFn: async () => {
      if (!activeServer) throw new Error("server not found");
      return fetchStats(activeServer, Number(dailyDays) as 7 | 30);
    },
  });
  const stats = fixtureData?.statsByDays[dailyDays] ?? statsQuery.data ?? null;
  const range = stats?.range ? `${stats.range.start}–${stats.range.end} UTC` : null;
  const updated = stats?.generated_at
    ? new Date(stats.generated_at).toLocaleTimeString("en", {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
        timeZone: "UTC",
      })
    : null;
  const refresh = () => {
    if (fixtureData === null) void statsQuery.refetch();
  };

  return (
    <div className={styles.page}>
      <div className={styles.titleRow}>
        <h1>Statistics</h1>
        <span className={styles.spacer} />
        <Tabs
          tabs={DAILY_TABS}
          active={dailyDays}
          onChange={(key) => setDailyDays(key as "7" | "30")}
          className={styles.dailyTabs}
        />
        <button
          className={styles.refreshButton}
          type="button"
          onClick={refresh}
          disabled={statsQuery.isFetching || fixtureData !== null}
        >
          {statsQuery.isFetching ? "Updating" : "Refresh"}
        </button>
      </div>
      <div className={styles.serverRow}>
        <span className={styles.metaLabel}>Server</span>
        <ServerChips servers={servers} health={health} activeServerId={activeServerId} onSelect={setActiveServer} />
        {range && <span className={styles.range}>{range}</span>}
        {updated && <span className={styles.updated}>Updated {updated} UTC</span>}
        {statsQuery.isError && stats && fixtureData === null && (
          <span className={styles.refreshError} role="status">
            Update failed
            <button type="button" onClick={refresh}>Retry</button>
          </span>
        )}
      </div>
      {activeServer && !activeOnline && fixtureData === null ? (
        <OfflineNotice serverName={activeServer.name} onRetry={refresh} />
      ) : stats ? (
        <ServerStats key={`${activeServerId}:${dailyDays}`} stats={stats} dailyDays={dailyDays} />
      ) : statsQuery.isError ? (
        <div className={styles.loading} role="alert">
          Statistics unavailable
          <button type="button" onClick={refresh}>Retry</button>
        </div>
      ) : (
        <div className={styles.loading}>Collecting statistics…</div>
      )}
    </div>
  );
}

export function ServerStats({ stats, dailyDays }: { stats: StatsResponse; dailyDays: "7" | "30" }) {
  const [trendProvider, setTrendProvider] = useState("all");
  const [trendMode, setTrendMode] = useState<"daily" | "rolling">("daily");
  const [showAllProviders, setShowAllProviders] = useState(false);
  const [distributionMetric, setDistributionMetric] = useState<TimingMetric>("wall");
  const [activeDate, setActiveDate] = useState<string | null>(null);
  const [activeTimingPart, setActiveTimingPart] = useState<TimingPartKey | null>(null);
  const cards = mapStatCards(stats);
  const dailyBars = mapDailyBars(stats.daily_turns);
  const providers = stats.provider_tokens ?? [];
  const visibleProviders = showAllProviders ? providers : providers.slice(0, 5);
  const dailyTokens = stats.daily_tokens ?? [];
  const filteredDailyTokens = dailyTokens.map((day) => {
    if (trendProvider === "all") return day;
    const provider = day.providers.find((item) => item.provider === trendProvider);
    return provider ? { date: day.date, ...provider } : {
      date: day.date,
      input: 0,
      cache_read: 0,
      cache_write: 0,
      output: 0,
      reasoning_output: 0,
      total: 0,
      reported_turns: 0,
    };
  });
  const canUseRolling = dailyDays === "30" && trendProvider === "all" && stats.trend_history?.length === 6;
  const tokenDays = trendMode === "rolling" && canUseRolling
    ? dailyTokens.map((day, index) => {
        const window = [...(stats.trend_history ?? []), ...dailyTokens].slice(index, index + 7);
        return TOKEN_TYPES.reduce(
          (result, type) => ({ ...result, [type.key]: window.reduce((sum, item) => sum + item[type.key], 0) }),
          {
            date: day.date,
            input: 0,
            cache_read: 0,
            cache_write: 0,
            output: 0,
            reasoning_output: 0,
            total: window.reduce((sum, item) => sum + item.total, 0),
            reported_turns: window.reduce((sum, item) => sum + item.reported_turns, 0),
          },
        );
      })
    : filteredDailyTokens;
  const tokenMaximum = Math.max(0, ...tokenDays.map((day) => day.total));
  const timing = stats.timing;
  const distribution = timing?.histograms.find((histogram) => histogram.metric === distributionMetric);

  return (
    <div className={styles.statistics}>
      <div className={styles.cards}>
        <SummaryCard
          label="Total tokens"
          value={stats.tokens.available ? formatStatTokens(stats.tokens.total) : "—"}
          valueTitle={stats.tokens.available ? stats.tokens.total.toLocaleString() : undefined}
          note={stats.coverage ? `${stats.coverage.reported_turns} / ${stats.coverage.turns} reported` : "Usage coverage unavailable"}
        />
        <SummaryCard
          label="Tasks"
          value={String(cards.turns.count)}
          note={stats.turns.delta_pct === null ? "No previous range" : `${stats.turns.delta_pct >= 0 ? "+" : ""}${stats.turns.delta_pct}% from previous ${dailyDays}d`}
        />
        <SummaryCard
          label="Median task time"
          value={formatDuration(timing?.summary.p50_wall_ms ?? null)}
          valueTitle={timing?.summary.p50_wall_ms == null ? undefined : `${timing.summary.p50_wall_ms.toLocaleString()} ms`}
          note={`${timing?.coverage.samples ?? 0} samples`}
        />
        <SummaryCard
          label="P95 task time"
          value={formatDuration(timing?.summary.p95_wall_ms ?? null)}
          valueTitle={timing?.summary.p95_wall_ms == null ? undefined : `${timing.summary.p95_wall_ms.toLocaleString()} ms`}
          note={`${timing?.coverage.samples ?? 0} samples`}
        />
      </div>

      <div className={styles.mainGrid}>
        <TokenTrendPanel
          days={tokenDays}
          maximum={tokenMaximum}
          providers={providers}
          provider={trendProvider}
          onProvider={(value) => {
            setTrendProvider(value);
            setTrendMode("daily");
          }}
          mode={trendMode}
          onMode={setTrendMode}
          canUseRolling={canUseRolling}
          activeDate={activeDate}
          onActiveDate={setActiveDate}
        />
        <TimeBreakdownPanel
          summary={timing?.summary ?? null}
          activePart={activeTimingPart}
          onActivePart={setActiveTimingPart}
        />
        <TaskTimeTrendPanel
          timing={timing ?? null}
          activeDate={activeDate}
          onActiveDate={setActiveDate}
          activePart={activeTimingPart}
          onActivePart={setActiveTimingPart}
        />
        <DurationDistributionPanel histogram={distribution ?? null} metric={distributionMetric} onMetric={setDistributionMetric} />
      </div>

      <ProviderUsagePanel
        providers={providers}
        visibleProviders={visibleProviders}
        total={stats.tokens.total}
        showAll={showAllProviders}
        onShowAll={() => setShowAllProviders((value) => !value)}
      />
      <ActivityPanel
        dailyBars={dailyBars}
        outcomes={stats.outcomes}
        jobs={stats.jobs.count}
        formatterJobs={stats.jobs.formatter_count}
        sessions={cards.sessions}
        dailyDays={dailyDays}
        activeDate={activeDate}
        onActiveDate={setActiveDate}
      />
    </div>
  );
}

function SummaryCard({ label, value, valueTitle, note }: { label: string; value: string; valueTitle?: string; note: string }) {
  return (
    <section className={styles.statCard}>
      <span className={styles.statLabel}>{label}</span>
      <span className={styles.statValue} title={valueTitle}>{value}</span>
      <span className={styles.statSub}>{note}</span>
    </section>
  );
}

function PanelHeading({ title, children }: { title: string; children?: React.ReactNode }) {
  return <div className={styles.panelHeading}><h2>{title}</h2><span className={styles.spacer} />{children}</div>;
}

function ChartLegend({ items }: { items: { label: string; color: string }[] }) {
  return (
    <div className={styles.chartLegend}>
      {items.map((item) => <span key={item.label}><i style={{ background: item.color }} />{item.label}</span>)}
    </div>
  );
}

function TokenTrendPanel({
  days,
  maximum,
  providers,
  provider,
  onProvider,
  mode,
  onMode,
  canUseRolling,
  activeDate,
  onActiveDate,
}: {
  days: (TokenBreakdown & { date: string })[];
  maximum: number;
  providers: (TokenBreakdown & { provider: string })[];
  provider: string;
  onProvider: (provider: string) => void;
  mode: "daily" | "rolling";
  onMode: (mode: "daily" | "rolling") => void;
  canUseRolling: boolean;
  activeDate: string | null;
  onActiveDate: (date: string | null) => void;
}) {
  const activeDateAvailable = days.some((day) => day.date === activeDate);
  return (
    <section className={`${styles.panel} ${styles.widePanel}`} aria-label="Token trend">
      <PanelHeading title="Token trend">
        <select className={styles.compactSelect} aria-label="Trend provider" value={provider} onChange={(event) => onProvider(event.target.value)}>
          <option value="all">All providers</option>
          {providers.map((item) => <option key={item.provider} value={item.provider}>{item.provider}</option>)}
        </select>
        {canUseRolling && (
          <select className={styles.compactSelect} aria-label="Trend grouping" value={mode} onChange={(event) => onMode(event.target.value as "daily" | "rolling")}>
            <option value="daily">Daily</option>
            <option value="rolling">Last 7 days</option>
          </select>
        )}
        <DataTable label="Token trend">
          <thead><tr><th>UTC date</th>{TOKEN_TYPES.map((type) => <th key={type.key}>{type.label}</th>)}<th>Total</th></tr></thead>
          <tbody>{days.map((day) => <tr key={day.date}><td>{day.date}</td>{TOKEN_TYPES.map((type) => <td key={type.key}>{day[type.key].toLocaleString()}</td>)}<td>{day.total.toLocaleString()}</td></tr>)}</tbody>
        </DataTable>
      </PanelHeading>
      <p className={styles.panelNote}>By task start date (UTC) · Uncached input excludes cache read</p>
      <ChartLegend items={TOKEN_TYPES} />
      {days.length === 0 || !days.some((day) => day.reported_turns > 0) ? (
        <ChartEmpty>No reported data</ChartEmpty>
      ) : (
        <div className={styles.chartArea}>
          <span className={styles.axisLabel}>tokens / UTC day</span>
          <span className={styles.axisMaximum}>{formatStatTokens(maximum)}</span>
          <div className={styles.gridLine} />
          <div className={styles.stackedColumns}>
            {days.map((day, index) => {
              const title = tokenTitle(day);
              const active = activeDate === day.date;
              return (
                <div
                  className={`${styles.chartColumn} ${active ? styles.chartColumnActive : ""}`}
                  key={day.date}
                  tabIndex={!activeDateAvailable ? (index === 0 ? 0 : -1) : (active ? 0 : -1)}
                  title={title}
                  aria-label={title}
                  aria-current={active ? "date" : undefined}
                  onFocus={() => onActiveDate(day.date)}
                  onKeyDown={(event) => moveChartFocus(event, index, days.length, () => onActiveDate(null))}
                  onPointerEnter={(event) => {
                    if (event.pointerType === "mouse") onActiveDate(day.date);
                  }}
                  onPointerLeave={(event) => {
                    if (event.pointerType === "mouse" && document.activeElement !== event.currentTarget) {
                      onActiveDate(null);
                    }
                  }}
                  onPointerUp={(event) => {
                    if (event.pointerType !== "mouse") onActiveDate(active ? null : day.date);
                  }}
                >
                  <div className={styles.tokenStack} style={{ height: `${maximum ? (day.total / maximum) * 100 : 0}%` }}>
                    {TOKEN_TYPES.map((type) => <span key={type.key} style={{ background: type.color, height: `${day.total ? (day[type.key] / day.total) * 100 : 0}%` }} />)}
                  </div>
                  <span className={styles.chartDate}>{days.length <= 7 || index % 5 === 0 || index === days.length - 1 ? formatChartDate(day.date) : ""}</span>
                  {active && <span className={styles.chartTooltip} role="status">{title}</span>}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}

function TimeBreakdownPanel({
  summary,
  activePart,
  onActivePart,
}: {
  summary: StatsTimingSummary | null;
  activePart: TimingPartKey | null;
  onActivePart: (part: TimingPartKey | null) => void;
}) {
  const values = summary ? TIMING_PARTS.map((part) => summary[part.valueKey]) : [0, 0, 0];
  const total = values.reduce((sum, value) => sum + value, 0);
  const percentages = roundedTenths(values);
  return (
    <section className={styles.panel} aria-label="Time breakdown">
      <PanelHeading title="Time breakdown">
        {summary && <DataTable label="Time breakdown"><thead><tr><th>Category</th><th>Duration</th><th>Share</th></tr></thead><tbody>{TIMING_PARTS.map((part, index) => <tr key={part.key}><td>{part.label}</td><td>{values[index].toLocaleString()} ms</td><td>{(percentages[index] / 10).toFixed(1)}%</td></tr>)}</tbody></DataTable>}
      </PanelHeading>
      {!summary || summary.count === 0 ? <ChartEmpty>No timing samples</ChartEmpty> : (
        <>
          <div className={styles.breakdownBar} aria-hidden="true">
            {TIMING_PARTS.map((part, index) => {
              const active = activePart === part.key;
              return (
                <span
                  key={part.key}
                  className={activePart !== null && !active ? styles.compositionMuted : undefined}
                  style={{ background: part.color, width: `${total ? (values[index] / total) * 100 : 0}%` }}
                  onPointerEnter={(event) => {
                    if (event.pointerType === "mouse") onActivePart(part.key);
                  }}
                  onPointerLeave={(event) => {
                    if (event.pointerType === "mouse") onActivePart(null);
                  }}
                  onPointerUp={(event) => {
                    if (event.pointerType !== "mouse") onActivePart(active ? null : part.key);
                  }}
                />
              );
            })}
          </div>
          <div className={styles.breakdownRows}>
            {TIMING_PARTS.map((part, index) => {
              const title = `${part.label}: ${formatDuration(values[index])} · ${(percentages[index] / 10).toFixed(1)}%`;
              const active = activePart === part.key;
              return (
                <button
                  type="button"
                  className={activePart !== null && !active ? styles.compositionMuted : undefined}
                  key={part.key}
                  title={title}
                  aria-label={title}
                  aria-pressed={active}
                  tabIndex={activePart === null ? (index === 0 ? 0 : -1) : (active ? 0 : -1)}
                  onFocus={() => onActivePart(part.key)}
                  onKeyDown={(event) => moveChartFocus(event, index, TIMING_PARTS.length, () => onActivePart(null))}
                  onPointerEnter={(event) => {
                    if (event.pointerType === "mouse") onActivePart(part.key);
                  }}
                  onPointerLeave={(event) => {
                    if (event.pointerType === "mouse" && document.activeElement !== event.currentTarget) {
                      onActivePart(null);
                    }
                  }}
                  onPointerUp={(event) => {
                    if (event.pointerType !== "mouse") onActivePart(active ? null : part.key);
                  }}
                >
                  <span>{part.label}</span>
                  <strong style={{ color: part.color }}>{formatDuration(values[index])} · {(percentages[index] / 10).toFixed(1)}%</strong>
                </button>
              );
            })}
          </div>
          <p className={styles.breakdownTotal}>Total task time {formatDuration(summary.wall_ms)} · {summary.count} samples</p>
        </>
      )}
    </section>
  );
}

function TaskTimeTrendPanel({
  timing,
  activeDate,
  onActiveDate,
  activePart,
  onActivePart,
}: {
  timing: StatsResponse["timing"] | null;
  activeDate: string | null;
  onActiveDate: (date: string | null) => void;
  activePart: TimingPartKey | null;
  onActivePart: (part: TimingPartKey | null) => void;
}) {
  const days = timing?.daily ?? [];
  const values = days.map((day) => {
    const count = day.summary.count;
    return { date: day.date, count, agent: count ? day.summary.agent_ms / count : 0, tool: count ? day.summary.tool_ms / count : 0, human: count ? day.summary.human_ms / count : 0, p50: day.summary.p50_wall_ms, p95: day.summary.p95_wall_ms };
  });
  const activeDateAvailable = values.some((day) => day.date === activeDate);
  const maximum = Math.max(0, ...values.map((day) => day.agent + day.tool + day.human), ...values.map((day) => day.p95 ?? 0));
  const segments: { x: number; y: number }[][] = [];
  let current: { x: number; y: number }[] = [];
  values.forEach((day, index) => {
    if (day.p95 === null || day.count === 0) {
      if (current.length > 1) segments.push(current);
      current = [];
      return;
    }
    current.push({ x: index * 100 + 50, y: 96 - (day.p95 / maximum) * 90 });
  });
  if (current.length > 1) segments.push(current);
  return (
    <section className={`${styles.panel} ${styles.widePanel}`} aria-label="Task time trend">
      <PanelHeading title="Task time trend">
        <DataTable label="Task time trend"><thead><tr><th>UTC date</th><th>Agent mean</th><th>Tool mean</th><th>Human mean</th><th>P50</th><th>P95</th></tr></thead><tbody>{values.map((day) => <tr key={day.date}><td>{day.date}</td><td>{Math.round(day.agent)} ms</td><td>{Math.round(day.tool)} ms</td><td>{Math.round(day.human)} ms</td><td>{day.p50 ?? "—"}</td><td>{day.p95 ?? "—"}</td></tr>)}</tbody></DataTable>
      </PanelHeading>
      <p className={styles.panelNote}>By task start date (UTC) · Daily mean stack · P95 dashed</p>
      <ChartLegend items={TIMING_PARTS.map((part) => ({ label: part.shortLabel, color: part.color }))} />
      {!timing?.available || values.length === 0 ? <ChartEmpty>No tasks</ChartEmpty> : (
        <div className={styles.chartArea}>
          <span className={styles.axisLabel}>mean duration</span>
          <span className={styles.axisMaximum}>{formatDuration(maximum)}</span>
          <div className={styles.gridLine} />
          <svg className={styles.p95Line} viewBox={`0 0 ${values.length * 100} 100`} preserveAspectRatio="none" aria-label="Daily P95 task time">
            {segments.map((segment, index) => <polyline key={index} points={segment.map((point) => `${point.x},${point.y}`).join(" ")} vectorEffect="non-scaling-stroke" />)}
          </svg>
          <div className={styles.stackedColumns}>
            {values.map((day, index) => {
              const total = day.agent + day.tool + day.human;
              const title = `${day.date} · Mean ${formatDuration(total)} · Agent ${formatDuration(day.agent)} · Tool ${formatDuration(day.tool)} · Human ${formatDuration(day.human)} · P50 ${formatDuration(day.p50)} · P95 ${formatDuration(day.p95)} · ${day.count} samples`;
              const active = activeDate === day.date;
              const parts: { key: TimingPartKey; value: number; color: string }[] = [
                { key: "agent", value: day.agent, color: "var(--accent)" },
                { key: "tool", value: day.tool, color: "var(--info)" },
                { key: "human", value: day.human, color: "var(--warn)" },
              ];
              return (
                <div
                  className={`${styles.chartColumn} ${active ? styles.chartColumnActive : ""}`}
                  key={day.date}
                  tabIndex={!activeDateAvailable ? (index === 0 ? 0 : -1) : (active ? 0 : -1)}
                  title={title}
                  aria-label={title}
                  aria-current={active ? "date" : undefined}
                  onFocus={() => onActiveDate(day.date)}
                  onKeyDown={(event) => moveChartFocus(event, index, values.length, () => onActiveDate(null))}
                  onPointerEnter={(event) => {
                    if (event.pointerType === "mouse") onActiveDate(day.date);
                  }}
                  onPointerLeave={(event) => {
                    if (event.pointerType === "mouse" && document.activeElement !== event.currentTarget) {
                      onActiveDate(null);
                    }
                  }}
                  onPointerUp={(event) => {
                    if (event.pointerType !== "mouse" && event.target === event.currentTarget) {
                      onActiveDate(active ? null : day.date);
                      if (active) onActivePart(null);
                    }
                  }}
                >
                  <div className={styles.tokenStack} style={{ height: `${maximum ? (total / maximum) * 100 : 0}%` }}>
                    {parts.map((part) => (
                      <span
                        className={activePart !== null && activePart !== part.key ? styles.compositionMuted : undefined}
                        data-timing-part={part.key}
                        data-highlighted={activePart === null || activePart === part.key}
                        key={part.key}
                        style={{ background: part.color, height: `${total ? (part.value / total) * 100 : 0}%` }}
                        onPointerEnter={(event) => {
                          if (event.pointerType === "mouse") onActivePart(part.key);
                        }}
                        onPointerLeave={(event) => {
                          if (event.pointerType === "mouse") onActivePart(null);
                        }}
                        onPointerUp={(event) => {
                          if (event.pointerType !== "mouse") {
                            event.stopPropagation();
                            onActiveDate(active ? null : day.date);
                            onActivePart(active ? null : part.key);
                          }
                        }}
                      />
                    ))}
                  </div>
                  <span className={styles.chartDate}>{values.length <= 7 || index % 5 === 0 || index === values.length - 1 ? formatChartDate(day.date) : ""}</span>
                  {active && <span className={styles.chartTooltip} role="status">{title}</span>}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}

function DurationDistributionPanel({ histogram, metric, onMetric }: { histogram: StatsTimingHistogram | null; metric: TimingMetric; onMetric: (metric: TimingMetric) => void }) {
  const [activeColumn, setActiveColumn] = useState<number | null>(null);
  const columns = histogram ? [{ label: "No time", count: histogram.zero_count }, ...histogram.bins.map((item) => ({ label: histogramLabel(item.lower_ms, item.upper_ms), count: item.count }))].map((column) => ({ ...column, percentage: histogram.count ? (column.count / histogram.count) * 100 : 0 })) : [];
  const maximum = Math.max(0, ...columns.map((column) => column.count));
  const activeMetric = DISTRIBUTION_METRICS.find((item) => item.key === metric) ?? DISTRIBUTION_METRICS[0];
  return (
    <section className={styles.panel} aria-label="Duration distribution">
      <PanelHeading title={`Duration distribution · ${activeMetric.label}`}>
        {histogram && <DataTable label="Duration distribution"><thead><tr><th>Range</th><th>Tasks</th><th>Samples</th></tr></thead><tbody>{columns.map((column) => <tr key={column.label}><td>{column.label}</td><td>{column.count}</td><td>{column.percentage.toFixed(1)}%</td></tr>)}</tbody></DataTable>}
      </PanelHeading>
      <div className={styles.metricTabs} aria-label="Duration metric">
        {DISTRIBUTION_METRICS.map((item) => <button type="button" key={item.key} className={metric === item.key ? styles.metricTabActive : undefined} onClick={() => { setActiveColumn(null); onMetric(item.key); }}>{item.label}</button>)}
        {histogram && <span>P50 {formatDuration(histogram.p50_ms)} · P95 {formatDuration(histogram.p95_ms)}</span>}
      </div>
      {!histogram || histogram.count === 0 ? <ChartEmpty>No time recorded</ChartEmpty> : (
        <div className={styles.histogram}>{columns.map((column, index) => {
          const title = `${column.label}: ${column.count} tasks · ${column.percentage.toFixed(1)}% of samples`;
          const active = activeColumn === index;
          return (
            <div
              className={active ? styles.histogramColumnActive : undefined}
              key={column.label}
              tabIndex={activeColumn === null ? (index === 0 ? 0 : -1) : (active ? 0 : -1)}
              title={title}
              aria-label={title}
              onFocus={() => setActiveColumn(index)}
              onKeyDown={(event) => moveChartFocus(event, index, columns.length, () => setActiveColumn(null))}
              onPointerEnter={(event) => {
                if (event.pointerType === "mouse") setActiveColumn(index);
              }}
              onPointerLeave={(event) => {
                if (event.pointerType === "mouse" && document.activeElement !== event.currentTarget) {
                  setActiveColumn(null);
                }
              }}
              onPointerUp={(event) => {
                if (event.pointerType !== "mouse") setActiveColumn(active ? null : index);
              }}
            >
              <span className={styles.histogramBar} style={{ background: activeMetric.color, height: `${maximum ? (column.count / maximum) * 100 : 0}%` }} />
              <small>{column.label}</small>
              {active && <span className={styles.chartTooltip} role="status">{title}</span>}
            </div>
          );
        })}</div>
      )}
    </section>
  );
}

function ProviderUsagePanel({ providers, visibleProviders, total, showAll, onShowAll }: { providers: (TokenBreakdown & { provider: string })[]; visibleProviders: (TokenBreakdown & { provider: string })[]; total: number; showAll: boolean; onShowAll: () => void }) {
  const maximum = Math.max(0, ...providers.map((provider) => provider.total));
  return (
    <section className={`${styles.panel} ${styles.providerPanel}`} aria-label="Provider usage">
      <PanelHeading title="Provider usage"><ChartLegend items={TOKEN_TYPES} /><span className={styles.providerTotal}>Provider totals sum to {formatStatTokens(total)}</span></PanelHeading>
      {providers.length === 0 ? <ChartEmpty>No verified usage</ChartEmpty> : (
        <div className={styles.providerRows}>
          {visibleProviders.map((provider) => <details className={styles.providerDetails} key={provider.provider}><summary><span className={styles.providerName}>{provider.provider}</span><span className={styles.providerTrack}>{TOKEN_TYPES.map((type) => <i key={type.key} style={{ background: type.color, width: `${maximum ? (provider[type.key] / maximum) * 100 : 0}%` }} title={`${type.label}: ${provider[type.key].toLocaleString()}`} />)}</span><strong>{formatStatTokens(provider.total)} · {total ? ((provider.total / total) * 100).toFixed(1) : "0.0"}%</strong></summary><div className={styles.providerBreakdown}>{TOKEN_TYPES.map((type) => <span key={type.key} style={{ color: type.color }}>{type.label} {provider[type.key].toLocaleString()}</span>)}</div></details>)}
          {providers.length > 5 && <button className={styles.showAllButton} type="button" onClick={onShowAll}>{showAll ? "Show first 5" : `Show all ${providers.length}`}</button>}
        </div>
      )}
    </section>
  );
}

function ActivityPanel({
  dailyBars,
  outcomes,
  jobs,
  formatterJobs,
  sessions,
  dailyDays,
  activeDate,
  onActiveDate,
}: {
  dailyBars: ReturnType<typeof mapDailyBars>;
  outcomes: StatsResponse["outcomes"];
  jobs: number;
  formatterJobs: number;
  sessions: ReturnType<typeof mapStatCards>["sessions"];
  dailyDays: "7" | "30";
  activeDate: string | null;
  onActiveDate: (date: string | null) => void;
}) {
  const activeDateAvailable = dailyBars.some((bar) => bar.date === activeDate);
  return (
    <section className={`${styles.panel} ${styles.activityPanel}`} aria-label="Activity">
      <div className={styles.activityTitle}><h2>Activity</h2><span>Daily tasks · {dailyDays} days</span></div>
      <div className={styles.activityBars}>{dailyBars.map((bar, index) => {
        const title = `${bar.date}: ${bar.count} tasks`;
        const active = activeDate === bar.date;
        return (
          <button
            type="button"
            className={active ? styles.activityBarActive : undefined}
            key={bar.date}
            tabIndex={!activeDateAvailable ? (index === 0 ? 0 : -1) : (active ? 0 : -1)}
            style={{ height: `${Math.max(2, bar.heightPct * 0.38)}px` }}
            title={title}
            aria-label={title}
            aria-current={active ? "date" : undefined}
            onFocus={() => onActiveDate(bar.date)}
            onKeyDown={(event) => moveChartFocus(event, index, dailyBars.length, () => onActiveDate(null))}
            onPointerEnter={(event) => {
              if (event.pointerType === "mouse") onActiveDate(bar.date);
            }}
            onPointerLeave={(event) => {
              if (event.pointerType === "mouse" && document.activeElement !== event.currentTarget) {
                onActiveDate(null);
              }
            }}
            onPointerUp={(event) => {
              if (event.pointerType !== "mouse") onActiveDate(active ? null : bar.date);
            }}
          >
            {active && <span className={styles.activityTooltip} role="status">{title}</span>}
          </button>
        );
      })}</div>
      <div className={styles.activityCopy}>
        <strong>{outcomes.map((outcome) => `${outcomeLabel(outcome.status)} ${outcome.count}`).join(" · ") || "No outcomes"}</strong>
        <span>Jobs {jobs} · {formatterJobs} formatter · Sessions now {sessions.total}</span>
        <DataTable label="Activity"><thead><tr><th>UTC date</th><th>Tasks</th></tr></thead><tbody>{dailyBars.map((bar) => <tr key={bar.date}><td>{bar.date}</td><td>{bar.count}</td></tr>)}</tbody></DataTable>
      </div>
      <span className={styles.liveStatus}>{sessions.active > 0 ? "Live" : "Idle"}</span>
    </section>
  );
}

function DataTable({ label, children }: { label: string; children: React.ReactNode }) {
  return <details className={styles.dataTable}><summary>{label} data</summary><div className={styles.tableWrap}><table>{children}</table></div></details>;
}

function ChartEmpty({ children }: { children: React.ReactNode }) {
  return <div className={styles.chartEmpty}>{children}</div>;
}
