import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router";

import { IconButton } from "../../components/IconButton";
import { Icon } from "../../components/icons";
import { showToast } from "../../components/toastStore";
import { useFileViewerStore } from "../../stores/fileViewer";
import { useServersHealth } from "../settings/hooks";
import { deleteSession, renameSession } from "../../lib/api/sessions";
import type { ServerEntry, SessionDetail } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { queryKeys } from "../../lib/query";
import { useServersStore } from "../../stores/servers";
import type { ConsoleFixture } from "./consoleFixture";
import { stepProgress, buildTranscript, type TurnTimeline } from "./timeline/model";
import { useTimelineStore, timelineNow } from "./timeline/store";
import styles from "./SessionHeader.module.css";














interface SessionHeaderProps {
  server: ServerEntry;

  session: SessionDetail | null;
  draftTemplate: string | null;

  draftWorkdir?: string;

  draftTitle?: string;
  viewMode?: "message" | "visual";
  onViewModeChange?: (mode: "message" | "visual") => void;
}


function useRouteSession(): { sid: string | null; serverId: string | null } {
  const location = useLocation();
  const match = /^\/session\/([^/]+)$/.exec(location.pathname);
  const serverId = new URLSearchParams(location.search).get("server");
  return { sid: match ? decodeURIComponent(match[1]) : null, serverId };
}

const TERMINAL = new Set(["completed", "failed", "cancelled", "error"]);

function formatClock(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  const mm = String(Math.floor(s / 60)).padStart(2, "0");
  const ss = String(s % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}

interface StatusRender {
  text: string;
  tone: "ok" | "warn" | "err" | "dim" | "accent";
  live: boolean;

  wait: boolean;
}


export function shortId(id: string): string {
  const underscore = id.indexOf("_");
  return underscore >= 0 ? id.slice(0, underscore + 1 + 8) : id.slice(0, 11);
}


export function turnStatusRender(entry: TurnTimeline | null, now: number, sessionId: string): StatusRender | null {
  if (!entry) {
    return null;
  }
  const turn = entry.turn;
  const id = shortId(sessionId);
  const elapsed = turn.started_at
    ? formatClock(((turn.finished_at ? new Date(turn.finished_at).getTime() : now) - new Date(turn.started_at).getTime()) / 1000)
    : null;
  const duration =
    turn.duration_ms != null ? formatClock(turn.duration_ms / 1000) : elapsed;
  const step =
    turn.steps_total > 1
      ? ` · STEP ${stepProgress(turn, entry.jobs).n}/${turn.steps_total}`
      : "";

  if (turn.wait_kind || turn.waiting_request) {
    return { text: `${id} · WAITING HUMAN ${elapsed ?? ""}${step}`, tone: "warn", live: true, wait: true };
  }
  switch (turn.status) {
    case "running":
    case "pending":
      return { text: `${id} · RUNNING ${elapsed ?? ""}${step}`, tone: "accent", live: true, wait: false };
    case "completed":
      return { text: `${id} · COMPLETED · ${duration ?? "–"}${step}`, tone: "ok", live: false, wait: false };
    case "failed":
    case "error":
      return { text: `${id} · FAILED${step}`, tone: "err", live: false, wait: false };
    case "cancelled":
      return { text: `${id} · CANCELLED${step}`, tone: "dim", live: false, wait: false };
    default:
      return TERMINAL.has(turn.status)
        ? { text: `${id} · ${turn.status.toUpperCase()}${step}`, tone: "dim", live: false, wait: false }
        : { text: `${id} · ${turn.status.toUpperCase()} ${elapsed ?? ""}${step}`, tone: "accent", live: true, wait: false };
  }
}

export function SessionHeader({
  server,
  session,
  draftTemplate,
  draftWorkdir = "",
  draftTitle,
  viewMode = "message",
  onViewModeChange,
}: SessionHeaderProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const route = useRouteSession();
  const menuHint = useTimelineStore((s) => s.uiHints.menuOpen);
  const [menuOpenState, setMenuOpen] = useState<boolean | null>(null);
  const menuOpen = menuOpenState ?? menuHint;
  const [renaming, setRenaming] = useState(false);
  const [renameValue, setRenameValue] = useState("");
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [menuError, setMenuError] = useState<string | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  const fx = useFixture<ConsoleFixture>();
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;
  const health = useServersHealth([server], fixtureHealth);
  const online = health[0]?.kind === "ok";



  const now = useTimelineStore((s) => timelineNow(s));
  const activeServerIdForRoute = useServersStore((s) => s.activeServerId);
  const timelineServerId = route.serverId ?? activeServerIdForRoute;
  const timeline = useTimelineStore((s) =>
    route.sid && timelineServerId ? s.sessions[`${timelineServerId}/${route.sid}`] : undefined,
  );
  const latestTurnId = timeline?.order[timeline.order.length - 1] ?? null;
  const latestEntry = latestTurnId ? (timeline?.turns[latestTurnId] ?? null) : null;
  const status = turnStatusRender(latestEntry, now, session?.session_id ?? route.sid ?? "");


  useEffect(() => {
    if (!status?.live) {
      return;
    }
    const timer = window.setInterval(() => {
      useTimelineStore.setState({ clock: Date.now() });
    }, 1000);
    return () => window.clearInterval(timer);
  }, [status?.live]);

  const closeMenu = () => {
    setMenuOpen(false);
    setRenaming(false);
    setConfirmingDelete(false);
    setMenuError(null);
  };

  useEffect(() => {
    if (!menuOpen) {
      return;
    }
    const onPointerDown = (event: PointerEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        closeMenu();
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [menuOpen]);

  const workdir = session?.default_workdir ?? draftWorkdir;
  const title = session ? session.title || "(untitled)" : (draftTitle ?? "blank session · draft");


  const templateName =
    latestEntry?.turn.template_name ?? session?.active_turn?.template_name ?? draftTemplate;
  const templateVersion =
    latestEntry?.turn.template_name != null
      ? latestEntry.turn.template_version
      : session?.active_turn?.template_name != null
        ? session.active_turn.template_version
        : null;
  const templateLabel = templateName
    ? templateVersion != null
      ? `${templateName} v${templateVersion}`
      : templateName
    : null;




  const copyWorkdir = () => {
    if (!workdir) {
      return;
    }
    void navigator.clipboard?.writeText(workdir).then(() => showToast("copied"));
    setMenuOpen(false);
  };




  const openWorkdirDrawer = () => {
    if (!workdir) {
      return;
    }
    useFileViewerStore.getState().open({
      kind: "path",
      serverId: server.id,
      sessionId: session?.session_id ?? route.sid ?? null,
      path: "",
      workdir,
      diff: null,
    });
  };

  const invalidateSession = () => {
    if (route.serverId && route.sid) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.session(route.serverId, route.sid) });
    }
    void queryClient.invalidateQueries({ queryKey: [server.id, "sessions"] });
  };

  const renameMutation = useMutation({
    mutationFn: (value: string) => renameSession(server, session?.session_id ?? "", value),
    onSuccess: () => {
      setRenaming(false);
      setMenuOpen(false);
      invalidateSession();
    },
    onError: (error) => setMenuError(error instanceof Error ? error.message : String(error)),
  });

  const deleteMutation = useMutation({
    mutationFn: () => deleteSession(server, session?.session_id ?? ""),
    onSuccess: () => {
      setMenuOpen(false);
      invalidateSession();
      navigate("/");
    },
    onError: (error) => setMenuError(error instanceof Error ? error.message : String(error)),
  });

  const exportTranscript = () => {
    if (!timeline) {
      return;
    }
    const markdown = buildTranscript(title, timeline);
    const blob = new Blob([markdown], { type: "text/markdown" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${session?.session_id ?? "session"}-transcript.md`;
    anchor.click();
    URL.revokeObjectURL(url);
    setMenuOpen(false);
  };

  const statusClass = useMemo(() => {
    switch (status?.tone) {
      case "warn":
        return styles.statusTextWarn;
      case "err":
        return styles.statusTextErr;
      case "ok":
      case "accent":
        return styles.statusTextRunning;
      default:
        return "";
    }
  }, [status?.tone]);

  return (
    <div className={styles.header}>
      <span className={`${styles.title} ${session ? "" : styles.titleDraft}`}>{title}</span>

      <span className={styles.serverTag}>
        <Icon name="server" size={12} />
        {server.name.toLowerCase()}
      </span>

      {
}
      <button
        type="button"
        className={styles.workdirChip}
        title={workdir ?? "no workdir"}
        disabled={!workdir}
        onClick={openWorkdirDrawer}
      >
        <Icon name="folder" size={12} />
      </button>

      {templateLabel && (
        <button
          type="button"
          className={`${styles.templateChip} ${!session ? styles.templateChipActive : ""}`}
          title={`Open template ${templateName}`}
          onClick={() =>
            navigate(`/settings/templates/${encodeURIComponent(templateName as string)}?server=${server.id}`)
          }
        >
          <Icon name="workflow" size={12} />
          <span className={styles.templateChipLabel}>{templateLabel}</span>
        </button>
      )}

      <div className={styles.right}>
        {session && onViewModeChange ? (
          <div className={styles.viewSwitch} aria-label="Console view">
            <button
              type="button"
              className={viewMode === "message" ? styles.viewSwitchActive : ""}
              aria-pressed={viewMode === "message"}
              onClick={() => onViewModeChange("message")}
            >
              MESSAGE
            </button>
            <button
              type="button"
              className={viewMode === "visual" ? styles.viewSwitchActive : ""}
              aria-pressed={viewMode === "visual"}
              onClick={() => onViewModeChange("visual")}
            >
              VISUAL
            </button>
          </div>
        ) : null}
        {!session ? (
          <span className={styles.statusText}>draft · not created</span>
        ) : (
          <span className={`${styles.statusText} ${statusClass}`}>
            {status?.wait ? <span className={styles.statusWaitDot} aria-hidden="true" /> : null}
            {status?.text ?? "idle"}
            {!online ? " · server offline" : ""}
          </span>
        )}
        <div className={styles.menuTrigger} ref={menuRef}>
          <IconButton
            icon="ellipsis"
            size={15}
            label="Session menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((v) => !v)}
          />
          {menuOpen && (
            <div className={styles.menu}>
              {menuError && (
                <div className={styles.menuError} role="alert">
                  ✕ {menuError}
                </div>
              )}
              {renaming ? (
                <div className={styles.renameRow}>
                  <input
                    className={styles.renameInput}
                    autoFocus
                    value={renameValue}
                    maxLength={100}
                    aria-label="New session title"
                    onChange={(event) => setRenameValue(event.target.value)}
                    onKeyDown={(event) => {



                      if (event.nativeEvent.isComposing) {
                        return;
                      }
                      if (event.key === "Enter" && renameValue.trim()) {
                        renameMutation.mutate(renameValue.trim());
                      }
                      if (event.key === "Escape") {
                        setRenaming(false);
                      }
                    }}
                  />
                  <button
                    type="button"
                    className={styles.renameSave}
                    disabled={!renameValue.trim() || renameMutation.isPending}
                    onClick={() => renameMutation.mutate(renameValue.trim())}
                  >
                    SAVE
                  </button>
                </div>
              ) : confirmingDelete ? (
                <div className={styles.confirmRow} role="alertdialog" aria-label="Confirm delete session">
                  <span className={styles.confirmText}>delete this session?</span>
                  <button
                    type="button"
                    className={styles.confirmYes}
                    disabled={deleteMutation.isPending}
                    onClick={() => deleteMutation.mutate()}
                  >
                    yes
                  </button>
                  <button type="button" className={styles.confirmNo} onClick={() => setConfirmingDelete(false)}>
                    no
                  </button>
                </div>
              ) : (
                <>
                  <div className={`${styles.menuHint} text-note`}>session actions</div>
                  <button
                    type="button"
                    className={styles.menuItem}
                    onClick={() => {
                      setRenameValue(session?.title ?? "");
                      setRenaming(true);
                    }}
                  >
                    <Icon name="pencil" size={12} />
                    Rename
                  </button>
                  <button
                    type="button"
                    className={styles.menuItem}
                    onClick={() => {
                      void navigator.clipboard?.writeText(session?.session_id ?? "").then(() => showToast("copied"));
                      setMenuOpen(false);
                    }}
                  >
                    <Icon name="copy" size={12} />
                    Copy session_id
                  </button>
                  {}
                  <button
                    type="button"
                    className={styles.menuItem}
                    disabled={!workdir}
                    onClick={copyWorkdir}
                  >
                    <Icon name="folder" size={12} />
                    Copy workdir path
                  </button>
                  <button
                    type="button"
                    className={styles.menuItem}
                    disabled={!timeline}
                    onClick={exportTranscript}
                  >
                    <Icon name="download" size={12} />
                    Export transcript (markdown)
                  </button>
                  <button
                    type="button"
                    className={`${styles.menuItem} ${styles.menuItemDanger}`}
                    onClick={() => setConfirmingDelete(true)}
                  >
                    <Icon name="trash-2" size={12} />
                    Delete session
                  </button>
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
