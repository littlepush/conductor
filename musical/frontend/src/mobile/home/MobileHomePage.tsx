import { useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { Icon } from "../../components/icons";
import { LogoMark17 } from "../../components/logo/LogoMark17";
import type { ConsoleFixture } from "../../features/console/consoleFixture";
import { sessionDot, sessionMetaFirstLabel } from "../../features/console/sessionStatus";
import { useServerStatus } from "../../features/settings/hooks";
import { listSessions } from "../../lib/api/sessions";
import type { SessionItem } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { formatRelativeDay, workdirName } from "../../lib/format";
import { queryKeys } from "../../lib/query";
import { useOpenedSessionsStore } from "../../stores/openedSessions";
import { useOpenSessionStore } from "../../stores/openSession";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import { applySkin, SKINS, useUiStore } from "../../stores/ui";
import styles from "./MobileHomePage.module.css";

function statusLine(session: SessionItem): { text: string; color: string; wait: boolean } | null {
  const status = session.active_turn?.status ?? null;
  if (status === "running" || status === "pending") {
    return { text: "RUNNING", color: "var(--accent)", wait: false };
  }
  if (status === "waiting_human" || session.waiting_human) {
    return { text: "WAITING HUMAN", color: "var(--warn)", wait: true };
  }
  return null;
}

const STATUS_LABELS = {
  online: "ONLINE",
  reconnecting: "RECONNECTING",
  offline: "OFFLINE",
};

export function MobileHomePage() {
  const navigate = useNavigate();
  const server = useServersStore(selectActiveServer);
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [skinOpen, setSkinOpen] = useState(false);
  const skinAnchorRef = useRef<HTMLDivElement>(null);

  const fixture = useFixture<ConsoleFixture>("m-home");
  const fixtureSessions = fixture.kind === "on" ? (fixture.data.sessionsByServer ?? null) : null;
  const fixtureHealth = fixture.kind === "on" ? (fixture.data.health ?? null) : null;
  const state = useServerStatus(server ? [server] : [], fixtureHealth)[0]?.kind ?? "offline";
  const sessionsQuery = useQuery({
    queryKey: queryKeys.sessions(server?.id ?? ""),
    enabled: fixtureSessions === null && server !== null,
    retry: 0,
    refetchInterval: 15_000,
    queryFn: () => listSessions(server!),
  });

  const sessions = useMemo(() => {
    if (!server) return [];
    const items = (fixtureSessions?.[server.id] ?? sessionsQuery.data?.items ?? [])
      .slice()
      .sort((a, b) => (a.updated_at < b.updated_at ? 1 : -1));
    if (!search) return items;
    const needle = search.toLowerCase();
    return items.filter((item) =>
      `${item.title} ${item.default_provider ?? ""} ${item.default_workdir ?? ""}`
        .toLowerCase()
        .includes(needle),
    );
  }, [fixtureSessions, search, server, sessionsQuery.data]);

  const openedItems = useOpenedSessionsStore((store) => store.items);
  const activeSid = server
    ? (openedItems.find((item) => item.serverId === server.id)?.sid ?? null)
    : null;

  const refresh = () => {
    if (server) void queryClient.invalidateQueries({ queryKey: queryKeys.sessions(server.id) });
  };

  return (
    <div className={styles.page}>
      <header className={styles.topbar}>
        <div className={styles.logoGroup}>
          <LogoMark17 />
          <span className={styles.logoText}>
            <span className={styles.logoTitle}>CONDUCTOR</span>
            <span className={styles.logoSub}>/ podium v0.1.0</span>
          </span>
        </div>
        <span className={styles.spacer} />
        <span className={styles.onlineBadge} role="status">
          <span
            className={
              state === "online"
                ? styles.segOnline
                : state === "reconnecting"
                  ? styles.segReconnecting
                  : styles.segOffline
            }
          >
            {STATUS_LABELS[state]}
          </span>
        </span>
        <div className={styles.skinMenuAnchor} ref={skinAnchorRef}>
          <button type="button" className={styles.iconBtn} aria-label="skin" onClick={() => setSkinOpen((value) => !value)}>
            <Icon name="palette" size={15} />
          </button>
          {skinOpen ? <SkinMenu onClose={() => setSkinOpen(false)} /> : null}
        </div>
        <button type="button" className={styles.iconBtn} aria-label="refresh session list" onClick={refresh}>
          <Icon name="refresh-cw" size={14} />
        </button>
        <button type="button" className={styles.iconBtn} aria-label="settings" onClick={() => navigate("/m/settings")}>
          <Icon name="settings" size={15} />
        </button>
      </header>

      <div className={styles.searchRow}>
        <label className={styles.searchBox}>
          <Icon name="search" size={12} />
          <input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="search sessions…"
            spellCheck={false}
          />
        </label>
        <button type="button" className={styles.newBtn} onClick={() => useOpenSessionStore.getState().openModal("blank")}>
          <Icon name="plus" size={11} />
          NEW SESSION
        </button>
      </div>

      {sessions.length === 0 ? (
        <div className={styles.empty}>
          <Icon name="activity" size={40} />
          <span className={styles.emptyTitle}>NO SESSIONS</span>
          <span className={styles.emptyDesc}>
            No sessions yet
            <br />
            Create a blank session to get started
          </span>
        </div>
      ) : (
        <div className={`${styles.list} overlay-scroll`}>
          {state !== "offline" && server
            ? sessions.map((item) => (
                <HomeSessionRow
                  key={item.session_id}
                  item={item}
                  active={item.session_id === activeSid}
                  serverId={server.id}
                />
              ))
            : null}
        </div>
      )}
    </div>
  );
}

function HomeSessionRow({
  item,
  active,
  serverId,
}: {
  item: SessionItem;
  active: boolean;
  serverId: string;
}) {
  const navigate = useNavigate();
  const status = statusLine(item);
  const dot = sessionDot(item, false);
  const sub = [
    sessionMetaFirstLabel(item),
    item.default_workdir ? workdirName(item.default_workdir) : null,
    formatRelativeDay(item.updated_at),
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <div
      className={active ? `${styles.item} ${styles.itemActive}` : styles.item}
      role="button"
      tabIndex={-1}
      onClick={() => {
        useOpenedSessionsStore.getState().register(serverId, item.session_id);
        navigate(`/m/console/${encodeURIComponent(item.session_id)}`);
      }}
    >
      <div className={styles.itemTitleRow}>
        <span className={`${styles.itemDot} ${styles[`itemDot-${dot}`]}`} />
        <span className={styles.itemTitle}>{item.title}</span>
        <span className={styles.itemTime}>{formatRelativeDay(item.updated_at)}</span>
      </div>
      <div className={styles.itemSub}>{sub}</div>
      {status ? (
        <div className={styles.itemStatus} style={{ color: status.color }}>
          {status.wait ? <span className={styles.statusWaitDot} aria-hidden="true" /> : null}
          {status.text}
        </div>
      ) : null}
    </div>
  );
}

function SkinMenu({ onClose }: { onClose: () => void }) {
  const skin = useUiStore((state) => state.skin);
  return (
    <div className={styles.skinMenu} onClick={onClose}>
      {SKINS.map((option) => (
        <button
          key={option}
          type="button"
          className={option === skin ? `${styles.skinItem} ${styles.skinItemActive}` : styles.skinItem}
          onClick={() => applySkin(option)}
        >
          {option}
        </button>
      ))}
    </div>
  );
}
