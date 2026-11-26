import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router";

import { Icon } from "../../components/icons";
import { SessionConsolePage } from "../../pages/SessionConsolePage";
import { IconButton } from "../../components/IconButton";
import { ToastViewport } from "../../components/Toast";
import { useServersStore, selectActiveServer } from "../../stores/servers";
import { usePanelsStore, selectPanels } from "../../stores/panels";
import { useUiStore } from "../../stores/ui";
import { useFixture } from "../../lib/fixture";
import { FileViewerDrawer } from "../file-viewer/FileViewerDrawer";
import { Inspector } from "./Inspector";
import { Sidebar } from "./Sidebar";
import { TopBar } from "./TopBar";
import { TerminalDock } from "../terminal-dock/TerminalDock";
import { sessionFileRows } from "./timeline/model";
import { useTimelineStore } from "./timeline/store";
import type { ConsoleFixture } from "./consoleFixture";
import styles from "./ConsoleShell.module.css";





















function useHoverReveal(delayMs = 500): {
  revealed: boolean;
  suppress: () => void;
  bind: { onMouseEnter: () => void; onMouseMove: () => void; onMouseLeave: () => void };
} {
  const [revealed, setRevealed] = useState(false);
  const timerRef = useRef<number | null>(null);
  const suppressedRef = useRef(false);
  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);
  const clearTimer = () => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  };
  const start = () => {
    if (suppressedRef.current || timerRef.current !== null) {
      return;
    }
    timerRef.current = window.setTimeout(() => {
      timerRef.current = null;
      setRevealed(true);
    }, delayMs);
  };
  return {
    revealed,
    suppress: () => {
      clearTimer();
      suppressedRef.current = true;
      setRevealed(false);
    },
    bind: {
      onMouseEnter: start,
      onMouseMove: start,
      onMouseLeave: () => {
        clearTimer();
        suppressedRef.current = false;
        setRevealed(false);
      },
    },
  };
}








export function InspectorSlot() {
  const activeServerId = useServersStore((s) => s.activeServerId);
  const location = useLocation();
  const match = /^\/session\/([^/]+)$/.exec(location.pathname);
  const sid = match ? decodeURIComponent(match[1]) : null;
  const serverId = new URLSearchParams(location.search).get("server") ?? activeServerId;


  const collapsed = useUiStore((s) => s.inspectorCollapsed);
  const setInspectorCollapsed = useUiStore((s) => s.setInspectorCollapsed);
  const timeline = useTimelineStore((s) =>
    sid && serverId ? s.sessions[`${serverId}/${sid}`] : undefined,
  );
  const turnCount = timeline?.order.length ?? 0;
  const fileCount = timeline ? sessionFileRows(timeline).length : 0;
  const hover = useHoverReveal();

  if (collapsed) {
    return (
      <>
        {
}
        <div className={styles.inspectorSlot} aria-hidden />
        {







}
        <div
          className={`${styles.inspectorRail} ${hover.revealed ? styles.inspectorRailOpen : ""}`}
          data-layout="inspector-strip"
          {...hover.bind}
        >
          {hover.revealed ? (
            <Inspector onAfterCollapse={hover.suppress} />
          ) : (
            <>
              <div className={styles.railHead}>
                <IconButton
                  icon="chevrons-left"
                  size={13}
                  label="Expand panel"
                  onClick={() => {
                    setInspectorCollapsed(false);
                    hover.suppress();
                  }}
                />
              </div>
              {timeline && (
                <div className={styles.railStats}>
                  <span className={styles.railStat}>
                    <Icon name="activity" size={10} />
                    {turnCount}
                  </span>
                  <span className={styles.railStat}>
                    <Icon name="file-text" size={10} />
                    {fileCount}
                  </span>
                </div>
              )}
            </>
          )}
        </div>
      </>
    );
  }
  return (
    <div className={styles.inspector} data-layout="inspector">
      <Inspector onAfterCollapse={hover.suppress} />
    </div>
  );
}

export function ConsoleShell() {
  const activeServer = useServersStore(selectActiveServer);
  const activeServerId = activeServer?.id ?? null;
  const sidebarCollapsed = usePanelsStore((s) => selectPanels(s, activeServerId).sidebarCollapsed);
  const sidebarHover = useHoverReveal();

  const fx = useFixture<ConsoleFixture>();
  const pinnedToast = fx.kind === "on" ? (fx.data.toast ?? null) : null;

  return (
    <div className={styles.shell}>
      <TopBar />
      <div className={styles.body}>
        {
}
        {sidebarCollapsed && <div className={styles.sidebarSlot} aria-hidden />}
        <div
          className={`${styles.sidebar} ${sidebarCollapsed ? styles.sidebarRail : ""} ${
            sidebarCollapsed && sidebarHover.revealed ? styles.sidebarRailOpen : ""
          }`}
          data-layout="sidebar"
          {...(sidebarCollapsed ? sidebarHover.bind : {})}
        >
          {





}
          <Sidebar forceExpanded={sidebarHover.revealed} onAfterToggleCollapse={sidebarHover.suppress} />
        </div>
        {
}
        <main className={styles.main}>
          <SessionConsolePage />
        </main>
        <InspectorSlot />
      </div>
      <TerminalDock />
      {}
      <FileViewerDrawer />
      {}
      <ToastViewport pinned={pinnedToast} />
    </div>
  );
}
