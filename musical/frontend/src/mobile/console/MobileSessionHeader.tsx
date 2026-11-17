import { useFixture } from "../../lib/fixture";
import { workdirName } from "../../lib/format";
import { useElapsed } from "../../features/console/timeline/useElapsed";
import { formatElapsed } from "../../lib/format";
import type { ConsoleFixture } from "../../features/console/consoleFixture";
import type { ServerEntry, SessionDetail } from "../../lib/api/types";

import styles from "./MobileConsolePage.module.css";

// 执行台顶栏 + 上下文 chips 行（mobile 方案 M2，定稿图 M2 基准）。
// - 行 1（高 48）：≡（M3 会话抽屉）· 标题/状态副标 · ▤（M4 TURN/FILES）·
//   >_（M4 终端）· ⋯（M3 会话菜单）——本阶段三个入口先占位禁用；
// - 行 2：workdir chip（图标+短名，点击文件查看 M4 实装）· server tag ·
//   template chip；
// - 副标状态口径同 web SessionHeader：cs 短格式 + WAITING HUMAN / RUNNING
//   走时 / COMPLETED · 耗时 / FAILED（+编排 STEP n/m）。
export function MobileSessionHeader({
  server,
  session,
  draftTemplate,
  draftWorkdir,
  onDrawer,
  onMenu,
  onTurnFiles,
  onTerminal,
  terminalActive,
  viewMode,
  onViewModeChange,
}: {
  server: ServerEntry;
  session: SessionDetail | null;
  draftTemplate: string | null;
  draftWorkdir: string;
  onDrawer: () => void;
  onMenu: () => void;
  onTurnFiles: () => void;
  onTerminal: () => void;
  terminalActive: boolean;
  viewMode: "message" | "visual";
  onViewModeChange: (mode: "message" | "visual") => void;
}) {
  const fx = useFixture<ConsoleFixture>();
  const fixtureTemplateChip = fx.kind === "on" ? (fx.data.draftTemplateChip ?? null) : null;
  const templateChip = session ? session.active_turn?.template_name : (fixtureTemplateChip ?? draftTemplate);

  const workdir = session?.default_workdir ?? draftWorkdir;
  const title = session?.title ?? "(blank draft)";

  return (
    <header className={styles.header}>
      <div className={styles.headerRow1}>
        <button type="button" className={styles.iconBtn} aria-label="session drawer" onClick={onDrawer}>
          ≡
        </button>
        <div className={styles.headerTitle}>
          <div className={styles.title}>{title}</div>
          <div className={styles.sub}>
            <StatusText server={server} session={session} />
          </div>
        </div>
        <button type="button" className={styles.iconBtn} aria-label="TURN/FILES" onClick={onTurnFiles}>
          ▤
        </button>
        <button
          type="button"
          className={styles.iconBtn}
          aria-label="terminal"
          onClick={onTerminal}
          style={terminalActive ? { color: "var(--accent)" } : undefined}
        >
          &gt;_
        </button>
        <button type="button" className={styles.iconBtn} aria-label="session menu" onClick={onMenu}>
          ⋯
        </button>
      </div>
      <div className={`${styles.headerRow2} overlay-scroll`}>
        {session ? (
          <span className={styles.mobileViewSwitch} aria-label="Console view">
            <button
              type="button"
              className={viewMode === "message" ? styles.mobileViewActive : ""}
              aria-pressed={viewMode === "message"}
              onClick={() => onViewModeChange("message")}
            >
              MSG
            </button>
            <button
              type="button"
              className={viewMode === "visual" ? styles.mobileViewActive : ""}
              aria-pressed={viewMode === "visual"}
              onClick={() => onViewModeChange("visual")}
            >
              VIS
            </button>
          </span>
        ) : null}
        <span className={styles.ctxChip}>{} {workdir ? workdirName(workdir) : "—"}</span>
        <span className={styles.ctxChip}>● {server.name}</span>
        {templateChip ? <span className={styles.ctxChipTemplate}>🔧 {templateChip}</span> : null}
      </div>
    </header>
  );
}

/** 状态副标：cs 短格式 + 在途/终态（编排 turn 带 STEP n/m） */
function StatusText({ session }: { server: ServerEntry; session: SessionDetail | null }) {
  const activeTurn = session?.active_turn ?? null;
  const inFlight = activeTurn !== null && (activeTurn.status === "running" || activeTurn.status === "pending" || activeTurn.status === "waiting_human");
  const now = useElapsed(inFlight);
  const elapsedMs = activeTurn?.started_at
    ? Math.max(0, now - new Date(activeTurn.started_at).getTime())
    : 0;
  if (!session) {
    return <span className={styles.subDim}>cs_draft · NOT STARTED</span>;
  }
  // cs 短格式：前缀 + 8 位（同 web SessionHeader 口径，如 cs_01J9X4KM）
  const shortId = session.session_id.slice(0, 11);
  const active = session.active_turn;
  if (!active) {
    return <span>{shortId}</span>;
  }
  if (active.status === "running" || active.status === "pending") {
    return <span className={styles.subRun}>· RUNNING {formatElapsed(elapsedMs ?? 0)}</span>;
  }
  // 等待读数：快照 status 或 waiting_human 字段（turn 行在等待期间保持 running，
  // 状态列读不出等待，api.md §4.3）
  if (active.status === "waiting_human" || session.waiting_human === true) {
    return (
      <span className={styles.subWarn}>
        <span className={styles.statusWaitDot} aria-hidden="true" />· WAITING HUMAN {formatElapsed(elapsedMs ?? 0)}
      </span>
    );
  }
  if (active.status === "failed") {
    return <span className={styles.subErr}>· FAILED</span>;
  }
  return <span className={styles.subOk}>· COMPLETED {active.duration_ms ? formatElapsed(active.duration_ms) : ""}</span>;
}
