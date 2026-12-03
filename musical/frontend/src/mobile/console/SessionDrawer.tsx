import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { useQuery } from "@tanstack/react-query";

import { closeInstance } from "../../features/console/closeInstance";
import { sessionDot } from "../../features/console/sessionStatus";
import { listSessions } from "../../lib/api/sessions";
import type { SessionItem } from "../../lib/api/types";
import { formatRelativeDay, workdirName } from "../../lib/format";
import { queryKeys } from "../../lib/query";
import { useOpenedSessionsStore } from "../../stores/openedSessions";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import styles from "./MobileConsolePage.module.css";

export function SessionDrawer({
  open,
  onClose,
  onNewSession,
  currentSid,
  currentServerId,
}: {
  open: boolean;
  onClose: () => void;
  onNewSession: () => void;
  currentSid: string | null;
  currentServerId: string | null;
}) {
  const navigate = useNavigate();
  const server = useServersStore(selectActiveServer);
  const openedCount = useOpenedSessionsStore((state) =>
    server ? state.items.filter((item) => item.serverId === server.id).length : 0,
  );
  const [filter, setFilter] = useState("");
  const sessionsQuery = useQuery({
    queryKey: queryKeys.sessions(server?.id ?? ""),
    enabled: server !== null,
    retry: 0,
    refetchInterval: 15_000,
    queryFn: () => listSessions(server!),
  });
  const items = useMemo(() => {
    const sorted = (sessionsQuery.data?.items ?? [])
      .slice()
      .sort((a, b) => (a.updated_at < b.updated_at ? 1 : -1));
    if (!filter) return sorted;
    const needle = filter.toLowerCase();
    return sorted.filter((item) =>
      `${item.title} ${item.default_provider ?? ""} ${item.default_workdir ?? ""}`
        .toLowerCase()
        .includes(needle),
    );
  }, [filter, sessionsQuery.data]);

  if (!open) return null;

  const openItem = (item: SessionItem) => {
    if (!server) return;
    useOpenedSessionsStore.getState().register(server.id, item.session_id);
    navigate(`/m/console/${encodeURIComponent(item.session_id)}`);
    onClose();
  };

  const closeItem = (item: SessionItem) => {
    if (!server) return;
    closeInstance(
      { serverId: server.id, sessionId: item.session_id },
      currentServerId && currentSid ? { serverId: currentServerId, sessionId: currentSid } : null,
      () => navigate("/m/home"),
    );
  };

  return (
    <div className={styles.drawerScrim} onClick={onClose}>
      <div className={styles.drawer} onClick={(event) => event.stopPropagation()}>
        <div className={styles.drawerHead}>
          <span className={styles.drawerTitle}>SESSIONS · {openedCount}</span>
          <button type="button" className={styles.iconBtn} aria-label="close drawer" onClick={onClose}>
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
        <div className={`${styles.drawerList} overlay-scroll`}>
          {items.map((item) => {
            const isCurrent = currentServerId === server?.id && currentSid === item.session_id;
            const dot = sessionDot(item, false);
            const activeStatus = item.active_turn?.status ?? null;
            const waiting = activeStatus === "waiting_human" || item.waiting_human === true;
            return (
              <div
                key={item.session_id}
                className={`${styles.drawerItem} ${isCurrent ? styles.drawerItemActive : ""}`}
                role="button"
                tabIndex={-1}
                onClick={() => openItem(item)}
              >
                <span className={`${styles.drawerItemDot} ${styles[`drawerItemDot-${dot}`]}`} />
                <span className={styles.drawerItemBody}>
                  <span className={styles.drawerItemTitle}>{item.title}</span>
                  <span className={styles.drawerItemSub}>
                    {item.default_provider ?? "—"} · {item.default_workdir ? workdirName(item.default_workdir) : ""}
                  </span>
                  {item.active_turn ? (
                    <span
                      className={`${styles.drawerItemStatus} ${waiting ? styles.drawerItemStatusWait : ""}`}
                      style={waiting ? undefined : { color: activeStatus === "failed" ? "var(--err)" : "var(--accent)" }}
                    >
                      {waiting ? <span className={styles.statusWaitDot} aria-hidden="true" /> : null}
                      {waiting ? "WAITING HUMAN" : activeStatus === "failed" ? "FAILED" : "RUNNING"}
                    </span>
                  ) : null}
                </span>
                <span className={styles.drawerItemMeta}>
                  <span className={styles.drawerItemTime}>{formatRelativeDay(item.updated_at)}</span>
                  <button
                    type="button"
                    className={styles.drawerClose}
                    aria-label={`Close ${item.title}`}
                    onClick={(event) => {
                      event.stopPropagation();
                      closeItem(item);
                    }}
                  >
                    ×
                  </button>
                </span>
              </div>
            );
          })}
        </div>
        <div className={styles.drawerFoot}>HOME is only the launch container · × closes in the browser only</div>
      </div>
    </div>
  );
}
