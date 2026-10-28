import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams, useSearchParams } from "react-router";

import { Composer } from "../features/console/Composer";
import { EmptyState } from "../features/console/EmptyState";
import { SessionHeader } from "../features/console/SessionHeader";
import type { ConsoleFixture } from "../features/console/consoleFixture";
import { Timeline } from "../features/console/timeline/Timeline";
import { useTimelineStore } from "../features/console/timeline/store";
import { OfflineNotice } from "../features/settings/OfflineNotice";
import { useFileViewerStore } from "../stores/fileViewer";
import { useServersHealth } from "../features/settings/hooks";
import { getSession } from "../lib/api/sessions";
import type { ServerEntry } from "../lib/api/types";
import { useFixture } from "../lib/fixture";
import { queryKeys } from "../lib/query";
import { kickChannel, subscribeSession, type SessionChannel } from "../lib/ws/client";
import { DRAFT_KEY_BLANK, EMPTY_DRAFT, useDraftStore } from "../stores/draft";
import { useServersStore } from "../stores/servers";
import styles from "./SessionConsolePage.module.css";

// S2 任务执行台页面（两条路由共用）：
// - #/：S2.4 空白草稿空态（草稿在内存，未建会话）；
// - #/session/:sid?server=：历史会话直开（§3.3-②：server 参数解析归属服务器，
//   缺省取当前服务器；校验服务器存在且在线后取该服务器会话数据）。
// 会话数据通道（lib/ws/client）：五类业务帧 → 时间线 store（消息本体）；
// 任何业务帧到达同时作废该服务器的会话列表缓存（trailing 节流 2s）；
// 写操作（发送 / 排队动作 / 人工提交）完成后 kick 轮询通道（Basic 降级用）。

/** WS 帧失效的节流间隔：流式期间帧很密，失效 trailing 合并到 2s 一次。 */
const INVALIDATE_THROTTLE_MS = 2_000;

export function SessionConsolePage() {
  const { sid } = useParams();
  const [searchParams] = useSearchParams();
  const servers = useServersStore((s) => s.servers);
  const activeServerId = useServersStore((s) => s.activeServerId);
  const serverParam = searchParams.get("server");
  const serverId = serverParam ?? activeServerId;
  const server = servers.find((item) => item.id === serverId) ?? null;

  const fx = useFixture<ConsoleFixture>();
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;
  const health = useServersHealth(server ? [server] : [], fixtureHealth);
  const serverOnline = server ? health[0]?.kind === "ok" : false;

  const draftKey = sid ?? DRAFT_KEY_BLANK;
  const draft = useDraftStore((s) => s.drafts[draftKey]) ?? EMPTY_DRAFT;

  const queryClient = useQueryClient();
  const sessionQuery = useQuery({
    queryKey: queryKeys.session(serverId ?? "", sid ?? ""),
    // 离线不取数（§4.4 不展示过期数据）；fixture 态用固定数据（此处会话页不进 s2-4 目标）
    enabled: server !== null && sid !== undefined && serverOnline && fixtureHealth === null,
    queryFn: () => getSession(server as NonNullable<typeof server>, sid as string),
    retry: 0,
  });
  const session = sessionQuery.data ?? null;

  // ---------- 时间线 store：订阅 + fixture 种子 ----------
  const ingestFrame = useTimelineStore((s) => s.ingestFrame);
  const seedSession = useTimelineStore((s) => s.seedSession);
  const resetSession = useTimelineStore((s) => s.resetSession);
  const fixtureTimeline = fx.kind === "on" ? (fx.data.timeline ?? null) : null;
  const channelRef = useRef<SessionChannel | null>(null);

  // fixture 态：会话详情查询不发起，用侧栏数据构造同构的会话对象（标题 / workdir / 在途 turn）
  const fixtureSessions = fx.kind === "on" ? (fx.data.sessionsByServer ?? null) : null;
  const fixtureSessionItem =
    fixtureSessions && serverId && sid ? (fixtureSessions[serverId]?.find((item) => item.session_id === sid) ?? null) : null;
  const effectiveSession =
    session ??
    (fixtureSessionItem
      ? { ...fixtureSessionItem, queued_count: fixtureTimeline?.queue.length ?? 0 }
      : null);

  // fixture 态：把确定性数据种子进 store（幂等；StrictMode 双跑安全）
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

  // fixture 态：文件查看抽屉打开种子（?fixture=s2-6 / s2-8 的抽屉态）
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

  // WS 订阅：帧 → store + 会话列表缓存失效（trailing 节流）
  const throttleRef = useRef<number | null>(null);
  useEffect(() => {
    if (!server || !sid || !serverOnline || fixtureTimeline) {
      return;
    }
    const channel = subscribeSession(server, sid, (frame) => {
      ingestFrame(server, sid, frame);
      if (throttleRef.current !== null) {
        return;
      }
      throttleRef.current = window.setTimeout(() => {
        throttleRef.current = null;
        void queryClient.invalidateQueries({ queryKey: [server.id, "sessions"] });
        void queryClient.invalidateQueries({ queryKey: queryKeys.session(server.id, sid) });
      }, INVALIDATE_THROTTLE_MS);
    });
    channelRef.current = channel;
    return () => {
      channel.close();
      channelRef.current = null;
      resetSession(server.id, sid);
      if (throttleRef.current !== null) {
        window.clearTimeout(throttleRef.current);
        throttleRef.current = null;
      }
    };
  }, [server, sid, serverOnline, fixtureTimeline, ingestFrame, resetSession, queryClient]);

  // 写操作后的统一动作：kick 轮询通道 + 失效会话查询（排队动作 / 人工提交共用）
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
      <div className={styles.page}>
        <div className={styles.routeNotice} role="alert">
          unknown server · {serverParam ?? "current"} not in the server list
        </div>
      </div>
    );
  }

  const fixtureTemplateChip = fx.kind === "on" ? (fx.data.draftTemplateChip ?? null) : null;
  const showTimeline = sid !== undefined && (serverOnline || fixtureTimeline !== null);

  return (
    <div className={styles.page}>
      <SessionHeader
        server={server}
        session={effectiveSession}
        draftTemplate={fixtureTemplateChip ?? draft.template}
        draftWorkdir={draft.workdir}
      />
      {showTimeline ? (
        <TimelineView
          server={server}
          sessionId={sid as string}
          draftKey={draftKey}
          fixtureActive={fixtureTimeline !== null}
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
      <Composer server={server} session={effectiveSession} draftKey={draftKey} />
    </div>
  );
}

/** Timeline 的 store 订阅包装：fixture 未种子前不渲染（防空白闪烁进截图）。 */
function TimelineView({
  server,
  sessionId,
  draftKey,
  fixtureActive,
  onQueueChanged,
  onError,
  error,
}: {
  server: ServerEntry;
  sessionId: string;
  draftKey: string;
  fixtureActive: boolean;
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
        onQueueChanged={onQueueChanged}
        onError={onError}
      />
    </>
  );
}
