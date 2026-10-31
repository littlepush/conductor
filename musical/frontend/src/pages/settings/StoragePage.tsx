import { useState } from "react";

import { Button } from "../../components/Button";
import {
  loadRecentWorkdirs,
  saveRecentWorkdirs,
} from "../../lib/storage/recentWorkdirs";
import { clearPanelStates } from "../../lib/storage/panels";
import { ACTIVE_SERVER_KEY, SERVERS_KEY } from "../../lib/storage/keys";
import { initServers, useServersStore } from "../../stores/servers";
import { initUiPrefs, useUiStore } from "../../stores/ui";
import { useFixture } from "../../lib/fixture";
import styles from "./StoragePage.module.css";

// S3.5 设置 - Storage（designs/web/screens/S3.5-设置-Storage.png，走查批 G18 改版）：
// 只保留 BROWSER · LOCALSTORAGE 半区：浏览器本地各键位分区清理（服务器清单 /
// 外观偏好 / 面板折叠状态 / 最近 workdir），数据全部读真实 localStorage，CLEAR
// 单独清该分区。服务器侧统计自本批拆到 STATISTICS 页（S3.7）。
// fixture 态（?fixture=storage）仍用于截图确定性：种子注入服务器清单，
// 让「Server List」行显示与定稿图一致的计数。

interface StorageFixture {
  health: Record<string, import("../../features/settings/hooks").FixtureHealth>;
  statsByDays: Record<"7" | "30", import("../../lib/api/types").StatsResponse>;
}

export function StoragePage() {
  const servers = useServersStore((s) => s.servers);
  const fx = useFixture<StorageFixture>("storage");
  // fixture 加载期间不渲染：种子（服务器清单）没进 store 前计数会闪
  if (fx.kind === "loading") return null;

  return <StorageBody servers={servers} />;
}

function StorageBody({ servers }: { servers: ReturnType<typeof useServersStore.getState>["servers"] }) {
  const skin = useUiStore((s) => s.skin);
  const density = useUiStore((s) => s.density);
  const resetAppearance = useUiStore((s) => s.resetAppearance);

  // 本地分区清理后的计数刷新（recentWorkdirs 不走 store）
  const [localTick, setLocalTick] = useState(0);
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

  const recentCount = loadRecentWorkdirs().length;

  return (
    <div className={styles.page}>
      <div className={styles.title}>STORAGE</div>
      <div className={styles.note}>browser localStorage · server-side metrics live in STATISTICS</div>

      <div className={styles.sectionTitle}>BROWSER · LOCALSTORAGE</div>
      <div className={styles.localRows}>
        <LocalRow
          name="Server list"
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
