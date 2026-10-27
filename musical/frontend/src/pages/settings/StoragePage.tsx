import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { Button } from "../../components/Button";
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
import {
  loadRecentWorkdirs,
  saveRecentWorkdirs,
} from "../../lib/storage/recentWorkdirs";
import { clearPanelStates } from "../../lib/storage/panels";
import { ACTIVE_SERVER_KEY, SERVERS_KEY } from "../../lib/storage/keys";
import { initServers, selectActiveServer, useServersStore } from "../../stores/servers";
import { initUiPrefs, useUiStore } from "../../stores/ui";
import styles from "./StoragePage.module.css";

// S3.5 设置 - Storage（designs/web/screens/S3.5-设置-Storage.png）：
// 上半 BROWSER · LOCALSTORAGE：浏览器本地各键位分区清理（服务器清单 / 外观偏好 /
// 面板折叠状态 / 最近 workdir），数据全部读真实 localStorage，CLEAR 单独清该分区；
// 下半 SERVER · STATS & STORAGE：当前服务器 GET /api/stats 七组指标
// （api.md §14，daily_days 只作用 DAILY TURNS），tokens available=false 时该卡隐藏。

interface StorageFixture {
  health: Record<string, import("../../features/settings/hooks").FixtureHealth>;
  statsByDays: Record<"7" | "30", StatsResponse>;
}

const DAILY_TABS = [
  { key: "7", label: "7d" },
  { key: "30", label: "30d" },
];

const SHARE_COLORS = ["var(--ok)", "var(--info)", "var(--warn)"] as const;

export function StoragePage() {
  const servers = useServersStore((s) => s.servers);
  const activeServer = useServersStore(selectActiveServer);
  const setActiveServer = useServersStore((s) => s.setActiveServer);
  const fx = useFixture<StorageFixture>("storage");
  if (fx.kind === "loading") return null;
  const fixtureData = fx.kind === "on" ? fx.data : null;

  return (
    <StorageBody
      servers={servers}
      activeServerId={activeServer?.id ?? null}
      setActiveServer={setActiveServer}
      fixtureData={fixtureData}
    />
  );
}

function StorageBody({
  servers,
  activeServerId,
  setActiveServer,
  fixtureData,
}: {
  servers: ReturnType<typeof useServersStore.getState>["servers"];
  activeServerId: string | null;
  setActiveServer: (id: string) => void;
  fixtureData: StorageFixture | null;
}) {
  const queryClient = useQueryClient();
  const skin = useUiStore((s) => s.skin);
  const density = useUiStore((s) => s.density);
  const resetAppearance = useUiStore((s) => s.resetAppearance);

  const [dailyDays, setDailyDays] = useState<"7" | "30">("7");
  // 本地分区清理后的计数刷新（recentWorkdirs 不走 store）
  const [localTick, setLocalTick] = useState(0);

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

  const refreshLocalCounts = () => setLocalTick((tick) => tick + 1);
  void localTick;

  /** 清服务器清单：清空键位后按 §3.3-① 重建同源 LOCAL 并设为当前。 */
  const clearServers = () => {
    localStorage.removeItem(SERVERS_KEY);
    localStorage.removeItem(ACTIVE_SERVER_KEY);
    initServers(window.location.origin);
    refreshLocalCounts();
  };

  /** 清全部本地数据：所有 conductor.* 键，然后重建默认项（LOCAL + terminal/standard）。 */
  const clearAllLocalData = () => {
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith("conductor.")) {
        localStorage.removeItem(key);
      }
    }
    initServers(window.location.origin);
    initUiPrefs();
    refreshLocalCounts();
  };

  const handleRetry = () => {
    void queryClient.invalidateQueries({ queryKey: [activeServerId ?? "", "health"] });
  };

  const recentCount = loadRecentWorkdirs().length;

  return (
    <div className={styles.page}>
      <div className={styles.title}>STORAGE</div>
      <div className={styles.note}>browser localStorage vs server SQLite · cleared separately</div>

      <div className={styles.sectionTitle}>BROWSER · LOCALSTORAGE</div>
      <div className={styles.localRows}>
        <LocalRow
          name="Server List"
          desc={`${servers.length} servers · incl. address & key`}
          clearClass={styles.localClear}
          onClear={clearServers}
        />
        <LocalRow
          name="Appearance prefs"
          desc={`skin=${skin} · density=${density}`}
          clearClass={styles.localClear}
          onClear={resetAppearance}
        />
        <LocalRow
          name="Panel states"
          desc="sidebar / inspector collapse states"
          clearClass={styles.localClear}
          onClear={clearPanelStates}
        />
        <LocalRow
          name="Recent workdirs"
          desc={`${recentCount} entries · power S1 autocomplete & shortcuts`}
          clearClass={styles.localClear}
          onClear={() => {
            saveRecentWorkdirs([]);
            refreshLocalCounts();
          }}
        />
      </div>
      <div className={styles.dangerZone}>
        <Button variant="danger" className={styles.dangerAll} onClick={clearAllLocalData}>
          CLEAR ALL LOCAL DATA
        </Button>
      </div>

      <div className={styles.sectionTitle}>SERVER · STATS & STORAGE</div>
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

function LocalRow({
  name,
  desc,
  clearClass,
  onClear,
}: {
  name: string;
  desc: string;
  clearClass?: string;
  onClear: () => void;
}) {
  return (
    <div className={styles.localRow}>
      <span className={styles.localName}>{name}</span>
      <span className={styles.localDesc}>{desc}</span>
      <Button variant="ghost" className={clearClass} onClick={onClear}>
        CLEAR
      </Button>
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
  const shareBars = mapShareBars(stats.provider_share_30d);
  const outcomeSegments = mapOutcomeSegments(stats.outcomes_30d);

  return (
    <>
      <div className={styles.cards}>
        <div className={styles.statCard}>
          <span className={styles.statLabel}>TURNS · 7d</span>
          <span className={styles.statValue}>{cards.turns.count}</span>
          {cards.turns.delta !== null && (
            <span className={styles.statSub}>↑ {cards.turns.delta}% vs prev 7d</span>
          )}
        </div>
        {stats.tokens_30d.available && (
          <div className={styles.statCard}>
            <span className={styles.statLabel}>TOKENS · 30d</span>
            <span className={styles.statValue}>{cards.tokens.total}</span>
            <span className={styles.statSub}>
              in {cards.tokens.input} · out {cards.tokens.output}
            </span>
          </div>
        )}
        <div className={styles.statCard}>
          <span className={styles.statLabel}>JOBS · 7d</span>
          <span className={styles.statValue}>{cards.jobs.count}</span>
          <span className={styles.statSub}>incl. {cards.jobs.formatterCount} formatter</span>
        </div>
        <div className={styles.statCard}>
          <span className={styles.statLabel}>SESSIONS</span>
          <span className={styles.statValue}>{cards.sessions.total}</span>
          <span className={styles.statSub}>
            active {cards.sessions.active} · waiting {cards.sessions.waiting}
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
          <span className={styles.panelLabel}>PROVIDER SHARE · tokens 30d</span>
        </div>
        <div className={styles.shareRows}>
          {shareBars.map((share) => (
            <div className={styles.shareRow} key={share.provider}>
              <span className={styles.shareName}>{share.provider}</span>
              <span className={styles.shareTrack}>
                {/* 设计稿填充条宽 = 百分比 × 660px 固定参考宽（非轨道比例） */}
                <span
                  className={styles.shareFill}
                  style={{ width: `${Math.round(share.pct * 6.6)}px`, background: SHARE_COLORS[share.colorIndex] }}
                />
              </span>
              <span className={styles.sharePct}>{share.pct}%</span>
            </div>
          ))}
        </div>
      </div>

      <div className={`${styles.panel} ${styles.outcomesPanel}`}>
        <div className={styles.panelHead}>
          <span className={styles.panelLabel}>TURN OUTCOMES · 30d</span>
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
