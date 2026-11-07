import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { useQueries } from "@tanstack/react-query";

import { sessionDot } from "../../features/console/sessionStatus";
import { closeInstance } from "../../features/console/closeInstance";
import { useServerStatus } from "../../features/settings/hooks";
import { formatRelativeDay, workdirName } from "../../lib/format";
import { listSessions } from "../../lib/api/sessions";
import type { ServerEntry, SessionItem } from "../../lib/api/types";
import { queryKeys } from "../../lib/query";
import { useOpenedSessionsStore } from "../../stores/openedSessions";
import { useServersStore } from "../../stores/servers";

import styles from "./MobileConsolePage.module.css";

// 会话抽屉（mobile 方案 M3，定稿图 M2.7）：执行台左缘滑出 = web 侧栏等价物。
// - 全量会话按服务器分组（同 HOME 数据源；web 侧栏只列已打开，mobile 按
//   定稿 M2.7 画全量 + × 关闭实例）；
// - 条目 × = closeInstance（纯浏览器侧，服务端会话保留；关当前会话 →
//   回 HOME，mobile 无侧栏切换链）；
// - NEW SESSION → 打开会话 sheet（M3b 实装，先回调占位）。

const DOT_COLOR: Record<string, string> = {
  ok: "var(--ok)",
  warn: "var(--warn)",
  err: "var(--err)",
  dim: "var(--text-dim)",
  // info 蓝 = 有更新未读；未读差分目前只在桌面侧栏接入（stores/unreadSessions.ts），
  // 移动端暂不产生该值，这里补项保持色表完整
  info: "var(--info)",
};

export function SessionDrawer({
  open,
  onClose,
  onNewSession,
  currentSid,
  currentServerId,
}: {
  open: boolean;
  onClose: () => void;
  /** NEW SESSION 入口（M3b：打开会话 bottom sheet） */
  onNewSession: () => void;
  currentSid: string | null;
  currentServerId: string | null;
}) {
  const navigate = useNavigate();
  const servers = useServersStore((s) => s.servers);
  const openedCount = useOpenedSessionsStore((s) => s.items.length);
  const [filter, setFilter] = useState("");

  const sessionsQueries = useQueries({
    queries: servers.map((server) => ({
      queryKey: queryKeys.sessions(server.id),
      retry: 0,
      refetchInterval: 15_000,
      queryFn: () => listSessions(server),
    })),
  });

  const groups = useMemo(() => {
    return servers.map((server, index) => {
      const items = (sessionsQueries[index]?.data?.items ?? [])
        .slice()
        .sort((a, b) => (a.updated_at < b.updated_at ? 1 : -1));
      const filtered = filter
        ? items.filter((item) =>
            `${item.title} ${item.default_provider ?? ""} ${item.default_workdir ?? ""}`
              .toLowerCase()
              .includes(filter.toLowerCase()),
          )
        : items;
      return { server, items: filtered, total: items.length };
    });
  }, [servers, sessionsQueries, filter]);

  if (!open) {
    return null;
  }

  return (
    <div className={styles.drawerScrim} onClick={onClose}>
      <div className={styles.drawer} onClick={(event) => event.stopPropagation()}>
        <div className={styles.drawerHead}>
          <span className={styles.drawerTitle}>SESSIONS · {openedCount}</span>
          <button type="button" className={styles.iconBtn} aria-label="关闭抽屉" onClick={onClose}>
            ×
          </button>
        </div>
        <input
          className={styles.drawerFilter}
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
          placeholder="filter_"
          spellCheck={false}
        />
        <button type="button" className={styles.drawerNewBtn} onClick={onNewSession}>
          + NEW SESSION ⏎
        </button>
        <div className={styles.drawerList}>
          {groups.map((group) => (
            <DrawerGroup
              key={group.server.id}
              group={group}
              currentSid={currentSid}
              currentServerId={currentServerId}
              onOpen={(server, item) => {
                useOpenedSessionsStore.getState().register(server.id, item.session_id);
                navigate(`/m/console/${encodeURIComponent(item.session_id)}?server=${server.id}`);
                onClose();
              }}
              onCloseItem={(server, item) => {
                // 关闭实例（纯浏览器侧）；关的是当前会话 → 回 HOME（mobile 无
                // 侧栏链，web 的「切到最近实例」在 mobile 由 HOME 承担）
                closeInstance(
                  { serverId: server.id, sessionId: item.session_id },
                  currentServerId && currentSid ? { serverId: currentServerId, sessionId: currentSid } : null,
                  () => navigate("/m/home"),
                );
              }}
            />
          ))}
        </div>
        <div className={styles.drawerFoot}>HOME 仅作为启动容器 · × 关闭 = 纯浏览器侧</div>
      </div>
    </div>
  );
}

function DrawerGroup({
  group,
  currentSid,
  currentServerId,
  onOpen,
  onCloseItem,
}: {
  group: { server: ServerEntry; items: SessionItem[]; total: number };
  currentSid: string | null;
  currentServerId: string | null;
  onOpen: (server: ServerEntry, item: SessionItem) => void;
  onCloseItem: (server: ServerEntry, item: SessionItem) => void;
}) {
  const status = useServerStatus([group.server], null);
  const state = status[0]?.kind ?? "offline";
  const listable = state !== "offline";
  if (group.items.length === 0 && group.total === 0) {
    return null;
  }
  return (
    <section>
      <div className={listable ? styles.drawerGroupHead : `${styles.drawerGroupHead} ${styles.drawerGroupOffline}`}>
        <span
          className={styles.drawerDot}
          style={{
            background:
              state === "online" ? "var(--ok)" : state === "reconnecting" ? "var(--warn)" : "var(--err)",
          }}
        />
        {group.server.name}
        <span className={styles.drawerCount}>· {group.total}</span>
        {state === "reconnecting" ? <span className={styles.drawerCount}>reconnecting</span> : null}
        {state === "offline" ? <span className={styles.drawerCount}>offline</span> : null}
      </div>
      {/* offline 组收起；reconnecting 服务端可达，列表照常展开（2026-11-07 重设计） */}
      {listable
        ? group.items.map((item) => {
            const isCurrent = currentServerId === group.server.id && currentSid === item.session_id;
            return (
              <div
                key={item.session_id}
                className={`${styles.drawerItem} ${isCurrent ? styles.drawerItemActive : ""}`}
                role="button"
                tabIndex={-1}
                onClick={() => onOpen(group.server, item)}
              >
                <span className={styles.drawerItemDot} style={{ background: DOT_COLOR[sessionDot(item, false)] }} />
                <span className={styles.drawerItemBody}>
                  <span className={styles.drawerItemTitle}>{item.title}</span>
                  <span className={styles.drawerItemSub}>
                    {item.default_provider ?? "—"} · {item.default_workdir ? workdirName(item.default_workdir) : ""}
                  </span>
                  {item.active_turn ? (
                    <span
                      className={styles.drawerItemStatus}
                      style={{
                        color:
                          item.active_turn.status === "waiting_human"
                            ? "var(--warn)"
                            : item.active_turn.status === "failed"
                              ? "var(--err)"
                              : "var(--accent)",
                      }}
                    >
                      {item.active_turn.status === "waiting_human"
                        ? "WAITING HUMAN"
                        : item.active_turn.status === "failed"
                          ? "FAILED"
                          : "RUNNING"}
                    </span>
                  ) : null}
                </span>
                <span className={styles.drawerItemMeta}>
                  <span className={styles.drawerItemTime}>{formatRelativeDay(item.updated_at)}</span>
                  <button
                    type="button"
                    className={styles.drawerClose}
                    aria-label={`关闭 ${item.title}`}
                    onClick={(event) => {
                      event.stopPropagation();
                      onCloseItem(group.server, item);
                    }}
                  >
                    ×
                  </button>
                </span>
              </div>
            );
          })
        : null}
    </section>
  );
}
