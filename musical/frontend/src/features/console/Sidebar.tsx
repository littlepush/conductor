import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router";

import { IconButton } from "../../components/IconButton";
import { Icon } from "../../components/icons";
import { listSessions } from "../../lib/api/sessions";
import { useFixture } from "../../lib/fixture";
import { queryKeys } from "../../lib/query";
import { DRAFT_KEY_BLANK, EMPTY_DRAFT, useDraftStore } from "../../stores/draft";
import { useOpenedSessionsStore } from "../../stores/openedSessions";
import { useOpenSessionStore } from "../../stores/openSession";
import { usePanelsStore, selectPanels } from "../../stores/panels";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import { isUnread, unreadItemKey, useUnreadSessionsStore } from "../../stores/unreadSessions";
import type { UnreadSnapshotItem } from "../../stores/unreadSessions";
import { closeInstance, currentInstanceFromLocation } from "./closeInstance";
import type { ConsoleFixture } from "./consoleFixture";
import { isBlankDraftVisible } from "./sendLogic";
import { SessionItem } from "./SessionItem";
import { sessionDot, sessionMetaFirstLabel } from "./sessionStatus";
import { sortByLastInputDesc } from "./sidebarOrder";
import styles from "./Sidebar.module.css";

function useOpenSessionId(): string | null {
  const location = useLocation();
  const match = /^\/session\/([^/]+)$/.exec(location.pathname);
  return match ? decodeURIComponent(match[1]) : null;
}

export function Sidebar({
  forceExpanded = false,
  onAfterToggleCollapse,
}: {
  forceExpanded?: boolean;
  onAfterToggleCollapse?: () => void;
}) {
  const server = useServersStore(selectActiveServer);
  const serverId = server?.id ?? null;
  const sidebarCollapsed = usePanelsStore((state) => selectPanels(state, serverId).sidebarCollapsed);
  const collapsed = sidebarCollapsed && !forceExpanded;
  const toggleSidebar = usePanelsStore((state) => state.toggleSidebar);
  const openModal = useOpenSessionStore((state) => state.openModal);
  const navigate = useNavigate();
  const location = useLocation();
  const openSid = useOpenSessionId();

  const draft = useDraftStore((state) => state.drafts[DRAFT_KEY_BLANK]) ?? EMPTY_DRAFT;
  const updateDraft = useDraftStore((state) => state.updateDraft);

  const fixture = useFixture<ConsoleFixture>();
  const fixtureSessions = fixture.kind === "on" ? (fixture.data.sessionsByServer ?? null) : null;
  const sessionsQuery = useQuery({
    queryKey: queryKeys.sessions(serverId ?? ""),
    enabled: fixtureSessions === null && server !== null,
    retry: 0,
    refetchInterval: 15_000,
    queryFn: () => listSessions(server!),
  });
  const sessionMetadata = useMemo(
    () => (serverId ? (fixtureSessions?.[serverId] ?? sessionsQuery.data?.items ?? []) : []),
    [fixtureSessions, serverId, sessionsQuery.data?.items],
  );

  const openedItems = useOpenedSessionsStore((state) => state.items);
  const opened = useMemo(() => {
    if (!serverId) return [];
    if (fixtureSessions !== null) {
      return sessionMetadata.map((session) => ({
        serverId,
        sid: session.session_id,
        openedAt: session.updated_at,
      }));
    }
    return openedItems.filter((item) => item.serverId === serverId);
  }, [fixtureSessions, openedItems, serverId, sessionMetadata]);

  const seenAt = useUnreadSessionsStore((state) => state.seenAt);
  const syncUnread = useUnreadSessionsStore((state) => state.sync);
  const openKey = openSid !== null && serverId !== null ? unreadItemKey(serverId, openSid) : null;
  useEffect(() => {
    if (!serverId) return;
    const snapshots: Record<string, UnreadSnapshotItem[]> = {
      [serverId]: sessionMetadata.map((session) => ({
        sessionId: session.session_id,
        updatedAt: session.updated_at,
      })),
    };
    syncUnread(snapshots, openKey);
  }, [serverId, sessionMetadata, openKey, syncUnread]);

  const [searchOpen, setSearchOpen] = useState(false);
  const [search, setSearch] = useState("");
  const searchQuery = search.trim().toLowerCase();

  const items = useMemo(() => {
    const filtered = opened
      .map((entry) => ({
        entry,
        meta: sessionMetadata.find((session) => session.session_id === entry.sid) ?? null,
      }))
      .filter(({ entry, meta }) => {
        if (!searchQuery) return true;
        const title = meta?.title ?? entry.sid;
        return title.toLowerCase().includes(searchQuery) || entry.sid.toLowerCase().includes(searchQuery);
      });
    return fixtureSessions !== null ? filtered : sortByLastInputDesc(filtered);
  }, [fixtureSessions, opened, searchQuery, sessionMetadata]);

  const closeTab = (sid: string | null) => {
    if (!serverId) return;
    if (sid) {
      closeInstance({ serverId, sessionId: sid }, currentInstanceFromLocation(location), navigate);
      return;
    }
    updateDraft(DRAFT_KEY_BLANK, {
      text: "",
      attachments: [],
      workdir: "",
      provider: null,
      agent: null,
      thoughtLevel: null,
      template: null,
    });
    if (location.pathname === "/") navigate("/");
  };

  const toggle = () => {
    if (serverId) toggleSidebar(serverId);
    onAfterToggleCollapse?.();
  };

  if (collapsed) {
    return (
      <div className={styles.rail} data-layout="sidebar-rail">
        <div className={styles.railHead}>
          <IconButton icon="chevrons-right" size={14} label="Expand sidebar" onClick={toggle} />
        </div>
        <button type="button" className={styles.railNew} aria-label="New session" onClick={() => openModal()}>
          <Icon name="plus" size={14} />
        </button>
        <div className={styles.railGroups}>
          <span className={styles.railGroup} title={`${opened.length} open sessions`}>
            <span className={styles.railGroupCount}>{opened.length}</span>
          </span>
        </div>
      </div>
    );
  }

  const showDraft = isBlankDraftVisible(draft) && !searchQuery;
  const showEmpty = items.length === 0 && !showDraft && !searchQuery;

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
              <span className={styles.sessionsCount}>{opened.length}</span>
            </div>
            <div className={styles.headActions}>
              <IconButton icon="search" size={14} label="Filter sessions" onClick={() => setSearchOpen(true)} />
              <IconButton icon="chevrons-left" size={14} label="Collapse sidebar" onClick={toggle} />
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
            The sidebar lists only open sessions · click × to close one · see OPEN HISTORY for all sessions
          </div>
        </div>
      ) : (
        <div className={`${styles.groups} overlay-scroll`}>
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
                onClose={() => closeTab(null)}
              />
            )}
            {items.map(({ entry, meta }) => {
              const isOpen = openSid === entry.sid;
              const unread =
                serverId !== null &&
                meta !== null &&
                isUnread(seenAt, unreadItemKey(serverId, entry.sid), meta.updated_at);
              return (
                <SessionItem
                  key={entry.sid}
                  dot={sessionDot(meta, false, unread)}
                  title={meta?.title || entry.sid}
                  provider={sessionMetaFirstLabel(meta)}
                  workdir={meta?.default_workdir ?? ""}
                  updatedAt={meta?.updated_at ?? entry.openedAt}
                  selected={isOpen}
                  onClick={() => navigate(`/session/${encodeURIComponent(entry.sid)}`)}
                  onClose={() => closeTab(entry.sid)}
                />
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
