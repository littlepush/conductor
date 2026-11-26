import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation, useSearchParams } from "react-router";

import { Composer } from "../features/console/Composer";
import { EmptyState } from "../features/console/EmptyState";
import { SessionHeader } from "../features/console/SessionHeader";
import type { ConsoleFixture } from "../features/console/consoleFixture";
import { Timeline } from "../features/console/timeline/Timeline";
import { timelineNow, useTimelineStore } from "../features/console/timeline/store";
import { getSessionWithWaitObservation } from "../features/console/timeline/waitOrdering";
import { VisualMode } from "../features/visual/VisualMode";
import { useVisualInputState } from "../features/visual/useVisualInputState";
import { useVisualWaitJobRefresh } from "../features/visual/useVisualWaitJobRefresh";
import { OfflineNotice } from "../features/settings/OfflineNotice";
import { useFileViewerStore } from "../stores/fileViewer";
import { useServerStatus } from "../features/settings/hooks";
import type { ServerEntry } from "../lib/api/types";
import { useFixture } from "../lib/fixture";
import { queryKeys } from "../lib/query";
import { patchSessionTitle } from "../lib/sessionTitle";
import {
  kickChannel,
  resyncQueueForSession,
  subscribeSession,
  type SessionChannel,
} from "../lib/ws/client";
import { DRAFT_KEY_BLANK, EMPTY_DRAFT, useDraftStore } from "../stores/draft";
import { instanceUiKey, selectInstanceUi, useInstanceUiStore } from "../stores/instanceUi";
import { useServersStore } from "../stores/servers";
import { useSessionInstancesStore } from "../stores/sessionInstances";
import styles from "./SessionConsolePage.module.css";








//










const INVALIDATE_THROTTLE_MS = 2_000;

export function SessionConsolePage() {
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const serverParam = searchParams.get("server");
  const activeServerId = useServersStore((s) => s.activeServerId);
  const serverId = serverParam ?? activeServerId;



  const match = /^\/session\/([^/]+)$/.exec(location.pathname);
  const sid = match ? decodeURIComponent(match[1]) : null;

  return (
    <div className={styles.page}>
      <SessionConsoleInstance serverId={serverId} sid={null} visible={sid === null} />
      <SessionInstances serverId={serverId} sid={sid} />
    </div>
  );
}


function SessionInstances({ serverId, sid }: { serverId: string | null; sid: string | null }) {
  const servers = useServersStore((s) => s.servers);
  const server = servers.find((item) => item.id === serverId) ?? null;
  const instances = useSessionInstancesStore((s) => s.instances);



  if (!server && sid !== null) {
    return (
      <div className={`${styles.instance} ${styles.instanceHidden}`}>
        <div className={styles.routeNotice} role="alert">
          unknown server · {serverId ?? "current"} not in the server list
        </div>
      </div>
    );
  }

  const currentKey = server && sid ? `${server.id}/${sid}` : null;

  return (
    <>
      {instances.map((ref) => {
        const key = `${ref.serverId}/${ref.sessionId}`;
        return (
          <SessionConsoleInstance
            key={key}
            serverId={ref.serverId}
            sid={ref.sessionId}
            visible={key === currentKey}
          />
        );
      })}
    </>
  );
}


function SessionConsoleInstance({
  serverId,
  sid,
  visible,
}: {
  serverId: string | null;
  sid: string | null;
  visible: boolean;
}) {
  const servers = useServersStore((s) => s.servers);
  const server = servers.find((item) => item.id === serverId) ?? null;
  const instanceRootRef = useRef<HTMLDivElement>(null);
  const uiKey = instanceUiKey(serverId, sid);
  const viewMode = useInstanceUiStore((s) => selectInstanceUi(s, uiKey).viewMode);
  const saveInstanceUi = useInstanceUiStore((s) => s.save);
  const visualTimeline = useTimelineStore((s) =>
    serverId && sid ? s.sessions[`${serverId}/${sid}`] : undefined,
  );
  const visualNow = useTimelineStore((s) => timelineNow(s));

  useEffect(() => {
    if (visible && sid && new URLSearchParams(window.location.search).get("view") === "visual") {
      saveInstanceUi(uiKey, { viewMode: "visual" });
    }
  }, [saveInstanceUi, sid, uiKey, visible]);









  useLayoutEffect(() => {
    if (!visible || serverId === null || sid === null) {
      return;
    }
    resyncQueueForSession(serverId, sid);
    const key = instanceUiKey(serverId, sid);
    if (!selectInstanceUi(useInstanceUiStore.getState(), key).composerFocused) {
      return;
    }


    const editor = instanceRootRef.current?.querySelector("[data-composer-input]");
    if (editor instanceof HTMLElement) {
      editor.focus();
    }
  }, [visible, serverId, sid]);

  const fx = useFixture<ConsoleFixture>();
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;
  const statuses = useServerStatus(server ? [server] : [], fixtureHealth);
  const serverStatus = server ? (statuses[0]?.kind ?? "online") : "offline";
  const serverOnline = serverStatus !== "offline";

  const draftKey = sid ?? DRAFT_KEY_BLANK;
  const draft = useDraftStore((s) => s.drafts[draftKey]) ?? EMPTY_DRAFT;

  const queryClient = useQueryClient();
  const sessionQuery = useQuery({
    queryKey: queryKeys.session(serverId ?? "", sid ?? ""),

    enabled: server !== null && sid !== null && serverOnline && fixtureHealth === null,
    queryFn: () => getSessionWithWaitObservation(
      server as NonNullable<typeof server>,
      sid as string,
    ),
    retry: 0,
  });
  const session = sessionQuery.data ?? null;


  const ingestFrame = useTimelineStore((s) => s.ingestFrame);
  const ingestFrames = useTimelineStore((s) => s.ingestFrames);
  const seedSession = useTimelineStore((s) => s.seedSession);
  const resetSession = useTimelineStore((s) => s.resetSession);
  const fixtureTimeline = fx.kind === "on" ? (fx.data.timeline ?? null) : null;
  const channelRef = useRef<SessionChannel | null>(null);


  const fixtureSessions = fx.kind === "on" ? (fx.data.sessionsByServer ?? null) : null;
  const fixtureSessionItem =
    fixtureSessions && serverId && sid ? (fixtureSessions[serverId]?.find((item) => item.session_id === sid) ?? null) : null;
  const effectiveSession =
    session ??
    (fixtureSessionItem
      ? { ...fixtureSessionItem, queued_count: fixtureTimeline?.queue.length ?? 0 }
      : null);
  const visualInput = useVisualInputState(visualTimeline, effectiveSession);
  useVisualWaitJobRefresh(
    server,
    sid,
    visualTimeline,
    effectiveSession,
    visible,
  );


  useEffect(() => {
    if (fx.kind !== "on" || !fixtureTimeline || !server || !sid) {
      return;
    }
    seedSession(
      server.id,
      fixtureTimeline.sessionId,
      fixtureTimeline.turns,
      fixtureTimeline.queue,
      fixtureTimeline.hints,
    );
    if (fixtureTimeline.now) {
      useTimelineStore.getState().setNowOverride(new Date(fixtureTimeline.now).getTime());
    }
  }, [fx.kind, fixtureTimeline, server, sid, seedSession]);


  const fixtureFileViewer = fx.kind === "on" ? (fx.data.fileViewer ?? null) : null;
  useEffect(() => {
    if (fx.kind !== "on" || !fixtureFileViewer || !server || !sid) {
      return;
    }
    useFileViewerStore.getState().open({
      kind: "path",
      serverId: server.id,
      sessionId: sid,
      path: fixtureFileViewer.path,
      workdir: fixtureFileViewer.workdir,
      diff: null,
    });
    return () => {
      useFileViewerStore.getState().close();
    };
  }, [fx.kind, fixtureFileViewer, server, sid]);






  const throttleRef = useRef<number | null>(null);
  useEffect(() => {
    if (!server || !sid || !serverOnline || fixtureTimeline) {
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




  useEffect(() => {
    return () => {
      if (serverId && sid) {
        resetSession(serverId, sid);
      }

      useInstanceUiStore.getState().clear(instanceUiKey(serverId, sid));
      if (throttleRef.current !== null) {
        window.clearTimeout(throttleRef.current);
        throttleRef.current = null;
      }
    };
  }, [serverId, sid, resetSession]);


  const afterWrite = useCallback(() => {
    if (channelRef.current) {
      kickChannel(channelRef.current);
    }
    if (server && sid) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.session(server.id, sid) });
      void queryClient.invalidateQueries({ queryKey: [server.id, "sessions"] });
    }
  }, [server, sid, queryClient]);

  const [timelineError, setTimelineError] = useState<string | null>(null);

  if (!server) {
    return (
      <div className={`${styles.instance} ${visible ? "" : styles.instanceHidden}`}>
        <div className={styles.routeNotice} role="alert">
          unknown server · {serverId ?? "current"} not in the server list
        </div>
      </div>
    );
  }

  const fixtureTemplateChip = fx.kind === "on" ? (fx.data.draftTemplateChip ?? null) : null;
  const showTimeline = sid !== null && (
    serverOnline
    || fixtureTimeline !== null
    || (viewMode === "visual" && visualTimeline !== undefined)
  );
  const setViewMode = (mode: "message" | "visual") => saveInstanceUi(uiKey, { viewMode: mode });
  const openWaitingMessage = () => {
    setViewMode("message");
    window.requestAnimationFrame(() => {
      instanceRootRef.current?.querySelector<HTMLElement>("[data-human-wait]")?.focus();
    });
  };

  return (
    <div ref={instanceRootRef} className={`${styles.instance} ${visible ? "" : styles.instanceHidden}`}>
      <SessionHeader
        server={server}
        session={effectiveSession}
        draftTemplate={fixtureTemplateChip ?? draft.template}
        draftWorkdir={draft.workdir}
        viewMode={viewMode}
        onViewModeChange={sid ? setViewMode : undefined}
      />
      {showTimeline && viewMode === "visual" ? (
        <div className={styles.visualStage}>
          <VisualMode
            timeline={visualTimeline}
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
              <Composer server={server} session={effectiveSession} draftKey={draftKey} />
            </div>
          ) : null}
        </div>
      ) : showTimeline ? (
        <TimelineView
          server={server}
          sessionId={sid as string}
          draftKey={draftKey}
          visible={visible}
          fixtureActive={fixtureTimeline !== null}
          waitingDetailsPending={visualInput.waitingDetailsPending}
          onQueueChanged={afterWrite}
          onError={setTimelineError}
          error={timelineError}
        />
      ) : (
        <div className={`${styles.timeline} overlay-scroll`}>
          <div className={styles.contentCol}>
            {!sid ? (
              <EmptyState />
            ) : !serverOnline && fixtureHealth === null ? (
              <OfflineNotice
                serverName={server.name}
                onRetry={() => {
                  void queryClient.invalidateQueries({ queryKey: queryKeys.health(server.id) });
                  void sessionQuery.refetch();
                }}
              />
            ) : null}
          </div>
        </div>
      )}
      {(viewMode !== "visual" || !showTimeline) && !visualInput.waitingDetailsPending ? (
        <Composer server={server} session={effectiveSession} draftKey={draftKey} />
      ) : null}
    </div>
  );
}


function TimelineView({
  server,
  sessionId,
  draftKey,
  visible,
  fixtureActive,
  waitingDetailsPending,
  onQueueChanged,
  onError,
  error,
}: {
  server: ServerEntry;
  sessionId: string;
  draftKey: string;
  visible: boolean;
  fixtureActive: boolean;
  waitingDetailsPending: boolean;
  onQueueChanged: () => void;
  onError: (message: string) => void;
  error: string | null;
}) {
  const timeline = useTimelineStore((s) => s.sessions[`${server.id}/${sessionId}`]);
  if (fixtureActive && !timeline) {
    return null;
  }
  return (
    <>
      {error && (
        <div className={styles.routeNotice} role="alert">
          ✕ {error}
        </div>
      )}
      <Timeline
        server={server}
        sessionId={sessionId}
        timeline={timeline ?? { turns: {}, order: [], queue: [] }}
        draftKey={draftKey}
        visible={visible}
        waitingDetailsPending={waitingDetailsPending}
        onQueueChanged={onQueueChanged}
        onError={onError}
      />
    </>
  );
}
