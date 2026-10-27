import { useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams, useSearchParams } from "react-router";

import { Composer } from "../features/console/Composer";
import { EmptyState } from "../features/console/EmptyState";
import { SessionHeader } from "../features/console/SessionHeader";
import type { ConsoleFixture } from "../features/console/consoleFixture";
import { OfflineNotice } from "../features/settings/OfflineNotice";
import { useServersHealth } from "../features/settings/hooks";
import { getSession } from "../lib/api/sessions";
import { useFixture } from "../lib/fixture";
import { queryKeys } from "../lib/query";
import { subscribeSession } from "../lib/ws/client";
import { DRAFT_KEY_BLANK, EMPTY_DRAFT, useDraftStore } from "../stores/draft";
import { useServersStore } from "../stores/servers";
import styles from "./SessionConsolePage.module.css";

// S2 任务执行台页面（两条路由共用）：
// - #/：S2.4 空白草稿空态（草稿在内存，未建会话）；
// - #/session/:sid?server=：历史会话直开（§3.3-②：server 参数解析归属服务器，
//   缺省取当前服务器；校验服务器存在且在线后取该服务器会话数据）。
// 会话列表的 WS 帧触发失效在这里接线：打开会话即订阅数据通道，
// 任何业务帧到达都作废该服务器的会话列表缓存（时间线本体消费帧是 U6）；
// 15s 轮询兜底在侧栏的查询上。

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

  // WS 订阅：帧到达 → 会话列表缓存失效（trailing 节流）
  const throttleRef = useRef<number | null>(null);
  useEffect(() => {
    if (!server || !sid || !serverOnline) {
      return;
    }
    const channel = subscribeSession(server, sid, () => {
      if (throttleRef.current !== null) {
        return;
      }
      throttleRef.current = window.setTimeout(() => {
        throttleRef.current = null;
        void queryClient.invalidateQueries({ queryKey: [server.id, "sessions"] });
        void queryClient.invalidateQueries({ queryKey: queryKeys.session(server.id, sid) });
      }, INVALIDATE_THROTTLE_MS);
    });
    return () => {
      channel.close();
      if (throttleRef.current !== null) {
        window.clearTimeout(throttleRef.current);
        throttleRef.current = null;
      }
    };
  }, [server, sid, serverOnline, queryClient]);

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

  return (
    <div className={styles.page}>
      <SessionHeader
        server={server}
        session={session}
        draftTemplate={fixtureTemplateChip ?? draft.template}
        draftWorkdir={draft.workdir}
      />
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
      <Composer server={server} session={session} draftKey={draftKey} />
    </div>
  );
}
