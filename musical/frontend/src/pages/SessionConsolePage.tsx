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

// S2 任务执行台页面（控制台通配路由 * 的唯一元素，控制台内部导航不卸载）：
// - #/：S2.4 空白草稿空态（草稿在内存，未建会话）；
// - #/session/:sid?server=：历史会话直开（§3.3-②：server 参数解析归属服务器，
//   缺省取当前服务器；校验服务器存在且在线后取该服务器会话数据）。
// 会话数据通道（lib/ws/client）：五类业务帧 → 时间线 store（消息本体）；
// 任何业务帧到达同时作废该服务器的会话列表缓存（trailing 节流 2s）；
// 写操作（发送 / 排队动作 / 人工提交）完成后 kick 轮询通道（Basic 降级用）。
//
// 会话页多实例（正式方案 §4.2/§4.3）：内容区按 服务器/会话 多实例常驻挂载，
// 切换会话 / 草稿只是显隐（display:none），每实例保留各自的滚动位置、
// 展开 turn、选中态与输入区内联状态；实例注册表（stores/sessionInstances.ts）
// 由路由订阅在渲染前同步 touch（app/sessionRouteSync.ts），上限 8（LRU，
// 超出卸载最久没看的，草稿保留）；× 关闭走统一关闭函数（features/console/
// closeInstance.ts），清草稿 + 抽屉归属清理 + 切到最近使用的剩余实例。
// 实例组件卸载时无差别执行组件卸载层清理（WS 退订 + resetSession 清时间线
// 数据）；服务器闪断只退订、保留数据，恢复在线自动重订阅补拉。

/** WS 帧失效的节流间隔：流式期间帧很密，失效 trailing 合并到 2s 一次。 */
const INVALIDATE_THROTTLE_MS = 2_000;

export function SessionConsolePage() {
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const serverParam = searchParams.get("server");
  const activeServerId = useServersStore((s) => s.activeServerId);
  const serverId = serverParam ?? activeServerId;

  // 路由指到 #/session/:sid 时打开对应实例；其它路径（空白草稿 / 未知路径）
  // 只显示空白草稿实例（会话实例保持挂载隐藏）
  const match = /^\/session\/([^/]+)$/.exec(location.pathname);
  const sid = match ? decodeURIComponent(match[1]) : null;

  return (
    <div className={styles.page}>
      <SessionConsoleInstance serverId={serverId} sid={null} visible={sid === null} />
      <SessionInstances serverId={serverId} sid={sid} />
    </div>
  );
}

/** 多实例容器：路由指向的会话保持挂载，之前看过的会话实例常驻、隐藏保留状态。 */
function SessionInstances({ serverId, sid }: { serverId: string | null; sid: string | null }) {
  const servers = useServersStore((s) => s.servers);
  const server = servers.find((item) => item.id === serverId) ?? null;
  const instances = useSessionInstancesStore((s) => s.instances);

  // 路由指向的会话归属服务器不存在：整组实例卸载（极端情况，服务器已删），
  // 路由级提示；草稿页（sid=null）的未知服务器提示由草稿实例自己渲染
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

/** 单个会话页实例：身份（serverId/sid）由 props 固定，不随路由变化。 */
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

  // 切回自动恢复输入焦点（方案 §4.5 / G13）：实例隐藏前焦点在输入区的
  // （Composer 持续记录进 instanceUi），转显示时把焦点送回输入框。
  // useLayoutEffect 与显示切换同一帧执行，用户无感知不闪。
  // 切回同时做一次队列快照对账（2026-11-03 用户反馈：切走再切回后排队面板
  // 丢失——订阅期间的快照重建若一次性失败过，队列就一直是空的）：按
  // serverId / sessionId 向 WS 层发起快照对账，把丢掉的排队项补回（不在组
  // 件内读通道句柄——react-hooks/immutability 约束；轮询通道每轮全量比对
  // 自带对账，无需此处触发）。
  useLayoutEffect(() => {
    if (!visible || serverId === null || sid === null) {
      return;
    }
    resyncQueueForSession(serverId, sid);
    const key = instanceUiKey(serverId, sid);
    if (!selectInstanceUi(useInstanceUiStore.getState(), key).composerFocused) {
      return;
    }
    // v2 输入框是 contenteditable 富文本载体（行内技能节点的宿主），不再是
    // textarea——按 data-composer-input 定位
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
    // 离线不取数（§4.4 不展示过期数据）；fixture 态用固定数据（此处会话页不进 s2-4 目标）
    enabled: server !== null && sid !== null && serverOnline && fixtureHealth === null,
    queryFn: () => getSessionWithWaitObservation(
      server as NonNullable<typeof server>,
      sid as string,
    ),
    retry: 0,
  });
  const session = sessionQuery.data ?? null;

  // ---------- 时间线 store：订阅 + fixture 种子 ----------
  const ingestFrame = useTimelineStore((s) => s.ingestFrame);
  const ingestFrames = useTimelineStore((s) => s.ingestFrames);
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
  const visualInput = useVisualInputState(visualTimeline, effectiveSession);
  useVisualWaitJobRefresh(
    server,
    sid,
    visualTimeline,
    effectiveSession,
    visible && viewMode === "visual" && fixtureTimeline === null,
  );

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

  // WS 订阅：帧 → store + 会话列表缓存失效（trailing 节流）。
  // 实例隐藏（切换走别的会话）时订阅保持：数据继续增量更新，切回不重拉全量。
  // 依赖 serverOnline：离线不订阅（既有离线态呈现），恢复在线 effect 重跑自动
  // 重订阅补拉——离线打开与闪断恢复同一条规则（方案 §4.3 规则表「服务器闪断」行）。
  // 清理只退订（channel.close），不动时间线数据：闪断期间数据保留在 store 里。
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
          // agent 侧标题更新：即时补丁列表与详情缓存（帧只在标题实际变更时
          // 发，不进时间线归约，也不必再触发失效刷新）
          patchSessionTitle(queryClient, server.id, sid, frame.title);
          return;
        }
        ingestFrame(server, sid, frame);
        invalidateSoon();
      },
      {},
      (frames) => {
        // 历史装载批量帧：整批一次提交（避免逐帧全量重渲染）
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

  // 实例卸载清理（组件卸载层，方案 §4.3）：× 关闭 / LRU 淘汰 / 进设置中心 /
  // 刷新导致实例组件真正卸载时，整组时间线数据 + 补拉缓存 + 实例界面状态一起清掉。
  // 实例身份（serverId/sid）由 key 固定，组件生命周期内不变，清理只在卸载时执行。
  useEffect(() => {
    return () => {
      if (serverId && sid) {
        resetSession(serverId, sid);
      }
      // instanceUi 随实例生命周期：卸载即清（含丢弃挂起中的滚动写入）
      useInstanceUiStore.getState().clear(instanceUiKey(serverId, sid));
      if (throttleRef.current !== null) {
        window.clearTimeout(throttleRef.current);
        throttleRef.current = null;
      }
    };
  }, [serverId, sid, resetSession]);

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

/** Timeline 的 store 订阅包装：fixture 未种子前不渲染（防空白闪烁进截图）。 */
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
