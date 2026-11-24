import { useState } from "react";

import { FilesList, TurnAccordion } from "../../features/console/Inspector";
import { DrawerBody } from "../../features/file-viewer/FileViewerDrawer";
import { TerminalDock } from "../../features/terminal-dock/TerminalDock";
import { useTimelineStore } from "../../features/console/timeline/store";
import { useFileViewerStore } from "../../stores/fileViewer";

import styles from "./MobileConsolePage.module.css";

// Mobile console overlays:
// - TurnFilesSheet uses the lower 58% of the screen and reuses the web
//   inspector's TurnAccordion and FilesList.
// - MobileFileViewer reuses DrawerBody for the file tree and source, diff,
//   and preview modes.
// - TerminalDock reuses the server-level web terminal and is toggled from
//   the console header.

export function TurnFilesSheet({
  open,
  onClose,
  serverId,
  sessionId,
}: {
  open: boolean;
  onClose: () => void;
  serverId: string;
  sessionId: string;
}) {
  const [tab, setTab] = useState<"turn" | "files">("turn");
  const timeline = useTimelineStore((s) => s.sessions[`${serverId}/${sessionId}`]);
  if (!open || !timeline) {
    return null;
  }
  return (
    <div className={styles.overlayScrim} onClick={onClose}>
      <div className={styles.turnFilesSheet} onClick={(event) => event.stopPropagation()}>
        <div className={styles.turnFilesHead}>
          <span className={styles.turnFilesTitle}>TURN INSPECTOR</span>
          <div className={styles.turnFilesTabs}>
            <button
              type="button"
              className={tab === "turn" ? `${styles.turnFilesTab} ${styles.turnFilesTabActive}` : styles.turnFilesTab}
              onClick={() => setTab("turn")}
            >
              TURN
            </button>
            <button
              type="button"
              className={tab === "files" ? `${styles.turnFilesTab} ${styles.turnFilesTabActive}` : styles.turnFilesTab}
              onClick={() => setTab("files")}
            >
              FILES
            </button>
          </div>
          <button type="button" className={styles.iconBtn} aria-label="close" onClick={onClose}>
            ×
          </button>
        </div>
        <div className={`${styles.turnFilesBody} overlay-scroll`}>
          {tab === "turn" ? (
            <TurnAccordion timeline={timeline} serverId={serverId} sessionId={sessionId} />
          ) : (
            <FilesList timeline={timeline} serverId={serverId} sessionId={sessionId} />
          )}
        </div>
        <div className={styles.turnFilesFoot}>Tap a turn row to locate and highlight it in the timeline (read-only) · FILES = file changes across the whole session</div>
      </div>
    </div>
  );
}

export function MobileFileViewer() {
  const target = useFileViewerStore((s) => s.target);
  const close = useFileViewerStore((s) => s.close);
  if (!target) {
    return null;
  }
  return (
    <div className={styles.fileViewerFull}>
      <div className={styles.fileViewerBar}>
        <span className={styles.fileViewerTitle}>
          {target.kind === "path" ? target.path : target.name}
        </span>
        <button type="button" className={styles.iconBtn} aria-label="close file viewer" onClick={close}>
          ×
        </button>
      </div>
      <div className={`${styles.fileViewerBody} overlay-scroll`}>
        <DrawerBody
          key={`${target.kind}:${target.kind === "path" ? target.path : target.name}:${target.sessionId}`}
          target={target}
          serverName={target.serverId}
          fixtureFs={null}
        />
      </div>
    </div>
  );
}

/** 终端面板：web TerminalDock 整体复用（xterm + /ws/terminal，服务器级共享） */
export function MobileTerminalDock() {
  return <TerminalDock />;
}
