import { useState } from "react";

import { Button } from "../../components/Button";
import {
  loadRecentWorkdirs,
  saveRecentWorkdirs,
} from "../../lib/storage/recentWorkdirs";
import { clearPanelStates } from "../../lib/storage/panels";
import { initServers } from "../../stores/servers";
import { initUiPrefs, useUiStore } from "../../stores/ui";
import { useFixture } from "../../lib/fixture";
import styles from "./StoragePage.module.css";








interface StorageFixture {
  health: Record<string, import("../../features/settings/hooks").FixtureHealth>;
  statsByDays: Record<"7" | "30", import("../../lib/api/types").StatsResponse>;
}

export function StoragePage() {
  const fx = useFixture<StorageFixture>("storage");

  if (fx.kind === "loading") return null;

  return <StorageBody />;
}

function StorageBody() {
  const skin = useUiStore((s) => s.skin);
  const resetAppearance = useUiStore((s) => s.resetAppearance);


  const [localTick, setLocalTick] = useState(0);
  const refreshLocalCounts = () => setLocalTick((tick) => tick + 1);
  void localTick;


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

      <div className={styles.sectionTitle}>BROWSER · LOCALSTORAGE</div>
      <div className={styles.localRows}>
        <LocalRow
          name="Appearance prefs"
          desc={`skin=${skin}`}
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
