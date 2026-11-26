import { useEffect, useMemo, useState } from "react";
import { useQueries } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router";

import { IconButton } from "../../components/IconButton";
import { Icon } from "../../components/icons";
import { useServersHealth } from "../settings/hooks";
import { listSessions } from "../../lib/api/sessions";
import type { SessionItem as SessionItemData } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { queryKeys } from "../../lib/query";
import { DRAFT_KEY_BLANK, EMPTY_DRAFT, useDraftStore } from "../../stores/draft";
import { useOpenedSessionsStore } from "../../stores/openedSessions";
import { useServersStore } from "../../stores/servers";
import { usePanelsStore, selectPanels } from "../../stores/panels";
import { useOpenSessionStore } from "../../stores/openSession";
import { isUnread, unreadItemKey, useUnreadSessionsStore } from "../../stores/unreadSessions";
import type { UnreadSnapshotItem } from "../../stores/unreadSessions";
import { isBlankDraftVisible } from "./sendLogic";
import { closeInstance, currentInstanceFromLocation } from "./closeInstance";
import type { ConsoleFixture } from "./consoleFixture";
import { sortByLastInputDesc } from "./sidebarOrder";
import { SessionItem } from "./SessionItem";
import { sessionDot, sessionMetaFirstLabel } from "./sessionStatus";
import styles from "./Sidebar.module.css";

















//




function useOpenSessionRef(): { sid: string | null; serverId: string | null } {
  const location = useLocation();
  const match = /^\/session\/([^/]+)$/.exec(location.pathname);
  const serverId = new URLSearchParams(location.search).get("server");
  return { sid: match ? decodeURIComponent(match[1]) : null, serverId };
}

export function Sidebar({
  forceExpanded = false,
  onAfterToggleCollapse,
}: {
  forceExpanded?: boolean;


  onAfterToggleCollapse?: () => void;
}) {
  const servers = useServersStore((s) => s.servers);
  const activeServerId = useServersStore((s) => s.activeServerId);
  const sidebarCollapsed = usePanelsStore((s) => selectPanels(s, activeServerId).sidebarCollapsed);



  const collapsed = sidebarCollapsed && !forceExpanded;
  const toggleSidebar = usePanelsStore((s) => s.toggleSidebar);
  const openModal = useOpenSessionStore((s) => s.openModal);
  const navigate = useNavigate();
  const location = useLocation();
  const openRef = useOpenSessionRef();

  const draft = useDraftStore((s) => s.drafts[DRAFT_KEY_BLANK]) ?? EMPTY_DRAFT;
  const updateDraft = useDraftStore((s) => s.updateDraft);

  const fx = useFixture<ConsoleFixture>();
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;
  const fixtureSessions = fx.kind === "on" ? (fx.data.sessionsByServer ?? null) : null;
  const health = useServersHealth(servers, fixtureHealth);








  const openedItems = useOpenedSessionsStore((s) => s.items);
  const opened = useMemo(() => {
    if (fixtureSessions !== null) {
      const flattened: { serverId: string; sid: string; openedAt: string }[] = [];
      for (const [serverId, sessions] of Object.entries(fixtureSessions)) {
        for (const session of sessions) {
          flattened.push({ serverId, sid: session.session_id, openedAt: session.updated_at });
        }
      }
      return flattened;
    }
    return openedItems.map((item) => ({ serverId: item.serverId, sid: item.sid, openedAt: item.openedAt }));
  }, [fixtureSessions, openedItems]);



  const sessionsQueries = useQueries({
    queries: servers.map((server) => ({
      queryKey: queryKeys.sessions(server.id),
      enabled: fixtureSessions === null,
      retry: 0,
      refetchInterval: 15_000,
      queryFn: () => listSessions(server),
    })),
  });

  const sessionsByServer = useMemo(() => {
    const map: Record<string, SessionItemData[]> = {};
    servers.forEach((server, index) => {
      map[server.id] =
        fixtureSessions?.[server.id] ?? sessionsQueries[index]?.data?.items ?? [];
    });
    return map;
  }, [servers, fixtureSessions, sessionsQueries]);






  const seenAt = useUnreadSessionsStore((s) => s.seenAt);
  const syncUnread = useUnreadSessionsStore((s) => s.sync);
  const openServerId = openRef.serverId ?? activeServerId;
  const openKey =
    openRef.sid !== null && openServerId !== null
      ? unreadItemKey(openServerId, openRef.sid)
      : null;
  useEffect(() => {
    const snapshots: Record<string, UnreadSnapshotItem[]> = {};
    for (const [serverId, sessions] of Object.entries(sessionsByServer)) {
      snapshots[serverId] = sessions.map((session) => ({
        sessionId: session.session_id,
        updatedAt: session.updated_at,
      }));
    }
    syncUnread(snapshots, openKey);
  }, [sessionsByServer, openKey, syncUnread]);


  const [searchOpen, setSearchOpen] = useState(false);
  const [search, setSearch] = useState("");
  const searchQuery = search.trim().toLowerCase();


  const [expandOverride, setExpandOverride] = useState<Record<string, boolean>>({});
  const isExpanded = (index: number) => {
    const server = servers[index];
    const online = health[index]?.kind === "ok";
    return expandOverride[server.id] ?? online;
  };

  const closeTab = (serverId: string, sid: string | null) => {
    if (sid) {



      closeInstance({ serverId, sessionId: sid }, currentInstanceFromLocation(location), navigate);
    } else {
      updateDraft(DRAFT_KEY_BLANK, { text: "", attachments: [], workdir: "", provider: null, agent: null, thoughtLevel: null, template: null });
      if (location.pathname === "/") {
        navigate("/");
      }
    }
  };






  const itemsOf = (serverId: string) => {
    const metadata = sessionsByServer[serverId] ?? [];
    const filtered = opened
      .filter((item) => item.serverId === serverId)
      .map((item) => ({
        entry: item,
        meta: metadata.find((session) => session.session_id === item.sid) ?? null,
      }))
      .filter(({ entry, meta }) => {
        if (!searchQuery) return true;
        const title = meta?.title ?? entry.sid;
        return title.toLowerCase().includes(searchQuery) || entry.sid.toLowerCase().includes(searchQuery);
      });
    return fixtureSessions !== null ? filtered : sortByLastInputDesc(filtered);
  };

  if (collapsed) {
    return (
      <div className={styles.rail} data-layout="sidebar-rail">
        <div className={styles.railHead}>
          <IconButton
            icon="chevrons-right"
            size={14}
            label="Expand sidebar"
            onClick={() => {
              if (activeServerId) {
                toggleSidebar(activeServerId);
              }
              onAfterToggleCollapse?.();
            }}
          />
        </div>
        <button
          type="button"
          className={styles.railNew}
          aria-label="New session"
          onClick={() => openModal()}
        >
          <Icon name="plus" size={14} />
        </button>
        <div className={styles.railGroups}>
          {servers.map((server, index) => {
            const online = health[index]?.kind === "ok";
            const count = itemsOf(server.id).length;
            return (
              <span
                key={server.id}
                className={`${styles.railGroup} ${online ? "" : styles.railGroupOffline}`}
                title={`${server.name} · ${count} open sessions`}
              >
                <span className={`${styles.railGroupDot} ${online ? "" : styles.railGroupDotOffline}`} />
                <span className={styles.railGroupCount}>{count}</span>
              </span>
            );
          })}
        </div>
      </div>
    );
  }

  const blankOnTop = (serverId: string) =>
    serverId === activeServerId && isBlankDraftVisible(draft);


  const totalOpened = opened.length;
  const anyDraft = servers.some((server) => blankOnTop(server.id));
  const showEmpty = totalOpened === 0 && !anyDraft && !searchQuery;

  return (
    <div className={styles.side}>
      <div className={styles.head}>
        {searchOpen ? (
          <>
            <Icon name="search" size={13} className={styles.chevron} />
            <input
              className={styles.searchInput}
              autoFocus
              value={search}
              placeholder="Filter sessions…"
              aria-label="Filter sessions"
              onChange={(event) => setSearch(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Escape") {
                  setSearch("");
                  setSearchOpen(false);
                }
              }}
            />
            <IconButton
              icon="x"
              size={13}
              label="Close search"
              onClick={() => {
                setSearch("");
                setSearchOpen(false);
              }}
            />
          </>
        ) : (
          <>
            <div className={styles.headTitle}>
              <span className={styles.sessionsLabel}>SESSIONS</span>
              <span className={styles.sessionsCount}>{totalOpened}</span>
            </div>
            <div className={styles.headActions}>
              <IconButton icon="search" size={14} label="Filter sessions" onClick={() => setSearchOpen(true)} />
              <IconButton
                icon="chevrons-left"
                size={14}
                label="Collapse sidebar"
                onClick={() => {
                  if (activeServerId) {
                    toggleSidebar(activeServerId);
                  }
                  onAfterToggleCollapse?.();
                }}
              />
            </div>
          </>
        )}
      </div>

      <button type="button" className={styles.newSession} onClick={() => openModal()}>
        <Icon name="plus" size={12} />
        NEW SESSION
      </button>

      {showEmpty ? (
        <div className={styles.emptyState} data-layout="sidebar-empty">
          <Icon name="folder-open" size={28} className={styles.emptyIcon} />
          <div className={styles.emptyTitle}>NO OPEN SESSIONS</div>
          <div className={styles.emptyNote}>
            The sidebar lists only open sessions (kept on the server · survive refresh or switching devices) · click × to remove one from the list · see OPEN HISTORY for all sessions on the server
          </div>
        </div>
      ) : (
        <div className={`${styles.groups} overlay-scroll`}>
          {servers.map((server, index) => {
            const state = health[index];
            const online = state?.kind === "ok";
            const expanded = isExpanded(index);
            const items = itemsOf(server.id);
            const showDraft = blankOnTop(server.id) && !searchQuery;
            if (!expanded) {
              return (
                <div className={styles.group} key={server.id}>
                  <button
                    type="button"
                    className={`${styles.groupHead} ${online ? "" : styles.offlineGroup}`}
                    onClick={() => setExpandOverride((v) => ({ ...v, [server.id]: true }))}
                  >
                    <span className={styles.chevron}>
                      <Icon name="chevron-right" size={12} />
                    </span>
                    <span className={styles.serverIcon}>
                      <Icon name="server" size={14} />
                    </span>
                    <span className={styles.groupName}>{server.name.toLowerCase()}</span>
                    <span className={`${styles.groupDot} ${online ? "" : styles.offline}`} />
                    <span className={styles.groupCount}>{items.length}</span>
                    <span className={`${styles.groupMeta} ${online ? "" : styles.offline}`}>
                      {online ? `${state.latencyMs}ms` : "offline"}
                    </span>
                  </button>
                </div>
              );
            }
            return (
              <div className={styles.group} key={server.id}>
                <button
                  type="button"
                  className={`${styles.groupHead} ${online ? "" : styles.offlineGroup}`}
                  onClick={() => setExpandOverride((v) => ({ ...v, [server.id]: false }))}
                >
                  <span className={styles.chevron}>
                    <Icon name="chevron-down" size={12} />
                  </span>
                  <span className={styles.serverIcon}>
                    <Icon name="server" size={14} />
                  </span>
                  <span className={styles.groupName}>{server.name.toLowerCase()}</span>
                  <span className={`${styles.groupDot} ${online ? "" : styles.offline}`} />
                  <span className={styles.groupCount}>{items.length}</span>
                  <span className={`${styles.groupMeta} ${online ? "" : styles.offline}`}>
                    {online ? `${state.latencyMs}ms` : "offline"}
                  </span>
                </button>
                <div className={styles.items}>
                  {showDraft && (
                    <SessionItem
                      dot={sessionDot(null, true)}
                      title="(blank draft)"
                      provider="draft"
                      workdir={draft.workdir}
                      updatedAt={new Date(draft.updatedAt).toISOString()}
                      selected={location.pathname === "/"}
                      draft
                      onClick={() => navigate("/")}
                      onClose={() => closeTab(server.id, null)}
                    />
                  )}
                  {items.map(({ entry, meta }) => {
                    const isOpen =
                      openRef.sid === entry.sid &&
                      (openRef.serverId ?? activeServerId) === server.id;

                    const unread =
                      meta !== null &&
                      isUnread(seenAt, unreadItemKey(server.id, entry.sid), meta.updated_at);
                    return (
                      <SessionItem
                        key={entry.sid}
                        dot={sessionDot(meta, false, unread)}
                        title={meta?.title || entry.sid}

                        provider={sessionMetaFirstLabel(meta)}
                        workdir={meta?.default_workdir ?? ""}
                        updatedAt={meta?.updated_at ?? entry.openedAt}
                        selected={isOpen}
                        offline={!online}
                        onClick={() => navigate(`/session/${encodeURIComponent(entry.sid)}?server=${server.id}`)}
                        onClose={() => closeTab(server.id, entry.sid)}
                      />
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
