import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { Timeline } from "../../features/console/timeline/Timeline";
import type { ConsoleFixture } from "../../features/console/consoleFixture";
import { getSessionWithWaitObservation } from "../../features/console/timeline/waitOrdering";
import { subscribeSession, kickChannel, resyncQueueForSession } from "../../lib/ws/client";
import type { SessionChannel } from "../../lib/ws/client";
import { useFixture } from "../../lib/fixture";
import { queryKeys } from "../../lib/query";
import { patchSessionTitle } from "../../lib/sessionTitle";
import { useServerStatus } from "../../features/settings/hooks";
import { timelineNow, useTimelineStore } from "../../features/console/timeline/store";
import { VisualMode } from "../../features/visual/VisualMode";
import { useVisualInputState } from "../../features/visual/useVisualInputState";
import { useVisualWaitJobRefresh } from "../../features/visual/useVisualWaitJobRefresh";
import { DRAFT_KEY_BLANK, EMPTY_DRAFT, useDraftStore } from "../../stores/draft";
import type { ServerEntry } from "../../lib/api/types";
import { useServersStore } from "../../stores/servers";
import { useOpenSessionStore } from "../../stores/openSession";
import { useTerminalSessionsStore } from "../../stores/terminalSessions";
import { instanceUiKey, selectInstanceUi, useInstanceUiStore } from "../../stores/instanceUi";

import { MobileComposer } from "./MobileComposer";
import { MobileSessionHeader } from "./MobileSessionHeader";
import { SessionDrawer } from "./SessionDrawer";
import { SessionMenu } from "./SessionMenu";
import { MobileFileViewer, MobileTerminalDock, TurnFilesSheet } from "./MobileOverlays";
import styles from "./MobileConsolePage.module.css";

// Mobile session console at /m/console/:sid.
// - Each route mounts one session because mobile has no persistent sidebar.
// - The timeline store, WebSocket subscription, and query cache are shared
//   with the web console, while this component owns the subscription lifetime.
// - timeline cache survives unmount: switching away no longer clears the
//   session timeline or history-load cache (coming back shows previously
//   loaded content immediately and restores the reading position, Issue #277
//   item 5 — a short outage no longer blanks the page); only the oldest other
//   session is evicted when the cache exceeds the limit, and deleting a
//   session clears its cache explicitly;
// - The layout contains MobileSessionHeader, the shared Timeline, and
//   MobileComposer.

const INVALIDATE_THROTTLE_MS = 2_000;
/** Mobile timeline cache size limit (including the current session): the
 *  most recent sessions reopen with content already loaded; the oldest is
 *  evicted past the limit so memory cannot grow without bound. */
const TIMELINE_CACHE_LIMIT = 5;

export function MobileConsolePage() {
  const { sid: sidParam } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  const serverParam = searchParams.get("server");
  const activeServerId = useServersStore((s) => s.activeServerId);
  const serverId = serverParam ?? activeServerId;
  const sid = sidParam ? decodeURIComponent(sidParam) : null;

  // 路由指到 /m/console（无 sid）= 空白草稿
  const servers = useServersStore((s) => s.servers);
  const server = servers.find((item) => item.id === serverId) ?? null;

  if (!server) {
    return (
      <div className={styles.notice} role="alert">
        unknown server · {serverId ?? "current"}
        <button type="button" className={styles.noticeBack} onClick={() => navigate("/m/home")}>
          back to HOME
        </button>
      </div>
    );
  }
  return <MobileConsoleInstance key={`${server.id}/${sid ?? "draft"}`} server={server} sid={sid} locationKey={location.key} />;
}

function MobileConsoleInstance({ server, sid }: { server: ServerEntry; sid: string | null; locationKey: string }) {
  const uiKey = instanceUiKey(server.id, sid);
  const viewMode = useInstanceUiStore((state) => selectInstanceUi(state, uiKey).viewMode);
  const saveInstanceUi = useInstanceUiStore((state) => state.save);
  const setViewMode = (mode: "message" | "visual") => saveInstanceUi(uiKey, { viewMode: mode });
  const openWaitingMessage = () => {
    setViewMode("message");
    window.requestAnimationFrame(() => {
      document.querySelector<HTMLElement>("[data-human-wait]")?.focus();
    });
  };

  useEffect(() => {
    if (sid && new URLSearchParams(window.location.search).get("view") === "visual") {
      saveInstanceUi(uiKey, { viewMode: "visual" });
    }
  }, [saveInstanceUi, sid, uiKey]);
  const fx = useFixture<ConsoleFixture>();
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;
  const serverStatus = useServerStatus([server], fixtureHealth)[0]?.kind ?? "online";
  const serverOnline = serverStatus !== "offline";

  const queryClient = useQueryClient();
  const sessionQuery = useQuery({
    queryKey: queryKeys.session(server.id, sid ?? ""),
    enabled: serverOnline && sid !== null && fixtureHealth === null,
    queryFn: () => getSessionWithWaitObservation(server, sid as string),
    retry: 0,
  });

  const fixtureTimeline = fx.kind === "on" ? (fx.data.timeline ?? null) : null;
  const fixtureSessions = fx.kind === "on" ? (fx.data.sessionsByServer ?? null) : null;
  const fixtureSessionItem =
    fixtureSessions && sid ? (fixtureSessions[server.id]?.find((item) => item.session_id === sid) ?? null) : null;
  const session =
    sessionQuery.data ??
    (fixtureSessionItem ? { ...fixtureSessionItem, queued_count: fixtureTimeline?.queue.length ?? 0 } : null);

  const draftKey = sid ?? DRAFT_KEY_BLANK;
  const draft = useDraftStore((s) => s.drafts[draftKey]) ?? EMPTY_DRAFT;

  // fixture 态：种子时间线（幂等）
  const seedSession = useTimelineStore((s) => s.seedSession);
  useEffect(() => {
    if (fx.kind !== "on" || !fixtureTimeline || !sid) {
      return;
    }
    seedSession(server.id, fixtureTimeline.sessionId, fixtureTimeline.turns, fixtureTimeline.queue, fixtureTimeline.hints);
    if (fixtureTimeline.now) {
      useTimelineStore.getState().setNowOverride(new Date(fixtureTimeline.now).getTime());
    }
  }, [fx.kind, fixtureTimeline, server, sid, seedSession]);

  // WS 订阅：帧 → timeline store + 会话缓存失效（trailing 节流，同 web 口径）
  const ingestFrame = useTimelineStore((s) => s.ingestFrame);
  const ingestFrames = useTimelineStore((s) => s.ingestFrames);
  const throttleRef = useRef<number | null>(null);
  const channelRef = useRef<SessionChannel | null>(null);
  useEffect(() => {
    if (!sid || !serverOnline || fixtureTimeline) {
      return;
    }
    const invalidateSoon = () => {
      if (throttleRef.current !== null) {
        return;
      }
      throttleRef.current = window.setTimeout(() => {
        throttleRef.current = null;
        void queryClient.invalidateQueries({ queryKey: [server.id, "sessions"] });
        void queryClient.invalidateQueries({ queryKey: queryKeys.session(server.id, sid) });
      }, INVALIDATE_THROTTLE_MS);
    };
    const channel = subscribeSession(
      server,
      sid,
      (frame) => {
        if (frame.frame === "session_title") {
          // agent 侧标题更新：即时补丁列表与详情缓存（不进时间线归约）
          patchSessionTitle(queryClient, server.id, sid, frame.title);
          return;
        }
        ingestFrame(server, sid, frame);
        invalidateSoon();
      },
      {},
      (frames) => {
        ingestFrames(server, sid, frames);
        invalidateSoon();
      },
    );
    channelRef.current = channel;
    return () => {
      channel.close();
      channelRef.current = null;
    };
  }, [server, sid, serverOnline, fixtureTimeline, ingestFrame, ingestFrames, queryClient]);

  // Unmount cleanup (mobile single instance: unmount means "switched away",
  // not "session closed"). Keep this session's timeline cache: coming back
  // shows content immediately (no blank page even when the history reload
  // fails); the reading position is restored by instanceUi + Timeline. Only
  // the oldest other session is evicted when the cache exceeds the limit;
  // SessionMenu clears the cache explicitly when a session is deleted.
  const resetSession = useTimelineStore((s) => s.resetSession);
  useEffect(() => {
    return () => {
      const state = useTimelineStore.getState();
      const keys = Object.keys(state.sessions);
      if (keys.length > TIMELINE_CACHE_LIMIT) {
        const current = `${server.id}/${sid ?? ""}`;
        const victim = keys.find((key) => key !== current);
        if (victim) {
          const slash = victim.indexOf("/");
          if (slash > 0) {
            resetSession(victim.slice(0, slash), victim.slice(slash + 1));
          }
        }
      }
      if (throttleRef.current !== null) {
        window.clearTimeout(throttleRef.current);
        throttleRef.current = null;
      }
    };
  }, [server.id, sid, resetSession]);

  // 写操作后：kick 轮询 + 失效
  const afterWrite = useCallback(() => {
    if (channelRef.current) {
      kickChannel(channelRef.current);
    }
    if (sid) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.session(server.id, sid) });
      void queryClient.invalidateQueries({ queryKey: [server.id, "sessions"] });
    }
  }, [server.id, sid, queryClient]);

  // 挂载时队列快照对账（同 web 实例）
  useEffect(() => {
    if (sid) {
      resyncQueueForSession(server.id, sid);
    }
  }, [server.id, sid]);

  const [timelineError, setTimelineError] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [turnFilesOpen, setTurnFilesOpen] = useState(false);
  const terminalOpen = useTerminalSessionsStore((s) => s.open);
  const setTerminalOpen = useTerminalSessionsStore((s) => s.setOpen);
  const timeline = useTimelineStore((s) => (sid ? s.sessions[`${server.id}/${sid}`] : undefined));
  const visualNow = useTimelineStore((s) => timelineNow(s));
  const showTimeline = sid !== null && (
    serverOnline
    || fixtureTimeline !== null
    || (viewMode === "visual" && timeline !== undefined)
  );
  const visualInput = useVisualInputState(timeline, session);
  useVisualWaitJobRefresh(
    server,
    sid,
    timeline,
    session,
  );

  return (
    <div className={styles.page}>
      <MobileSessionHeader
        server={server}
        session={session}
        draftTemplate={draft.template}
        draftWorkdir={draft.workdir}
        onDrawer={() => setDrawerOpen(true)}
        onMenu={() => setMenuOpen(true)}
        onTurnFiles={() => setTurnFilesOpen(true)}
        onTerminal={() => setTerminalOpen(!terminalOpen)}
        terminalActive={terminalOpen}
        viewMode={viewMode}
        onViewModeChange={setViewMode}
      />
      <SessionDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        onNewSession={() => {
          setDrawerOpen(false);
          useOpenSessionStore.getState().openModal("blank");
        }}
        currentSid={sid}
        currentServerId={server.id}
      />
      <SessionMenu
        open={menuOpen}
        onClose={() => setMenuOpen(false)}
        server={server}
        session={session}
        workdir={session?.default_workdir ?? draft.workdir}
      />
      <TurnFilesSheet
        open={turnFilesOpen}
        onClose={() => setTurnFilesOpen(false)}
        serverId={server.id}
        sessionId={sid ?? ""}
      />
      <MobileFileViewer />
      {terminalOpen ? <MobileTerminalDock /> : null}
      {showTimeline && viewMode === "visual" ? (
        <div className={styles.visualStage}>
          <VisualMode
            timeline={timeline}
            now={visualNow}
            onOpenMessage={openWaitingMessage}
            server={server}
            sessionId={sid as string}
            instanceKey={uiKey}
            enableHistoryLoad={fixtureTimeline === null}
            connectionState={fixtureTimeline === null ? serverStatus : "online"}
            waitingRequestCount={visualInput.waitingRequestCount}
          />
          {visualInput.composerVisible ? (
            <div className={styles.visualComposer} data-visual-overlay>
              <MobileComposer server={server} session={session} draftKey={draftKey} />
            </div>
          ) : null}
        </div>
      ) : showTimeline ? (
        <div className={`${styles.timeline} overlay-scroll`}>
          <div className={styles.contentCol}>
            {timelineError ? (
              <div className={styles.notice} role="alert">
                ✕ {timelineError}
              </div>
            ) : null}
            <Timeline
              server={server}
              sessionId={sid as string}
              timeline={timeline ?? { turns: {}, order: [], queue: [] }}
              draftKey={draftKey}
              visible
              waitingDetailsPending={visualInput.waitingDetailsPending}
              onQueueChanged={afterWrite}
              onError={setTimelineError}
            />
          </div>
        </div>
      ) : (
        <div className={`${styles.timeline} overlay-scroll`}>
          <div className={styles.emptyDraft}>
            {!sid ? (
              <>
                <div className={styles.emptyReady}>READY</div>
                <div className={styles.emptyHint}>The session is created on first send (POST /api/sessions)</div>
                <div className={styles.emptyWorkdir}>WORKDIR · {draft.workdir || "—"}</div>
              </>
            ) : (
              <div className={styles.emptyHint}>offline · {server.name} unreachable</div>
            )}
          </div>
        </div>
      )}
      {(viewMode !== "visual" || !showTimeline) && !visualInput.waitingDetailsPending ? (
        <MobileComposer server={server} session={session} draftKey={draftKey} />
      ) : null}
    </div>
  );
}
