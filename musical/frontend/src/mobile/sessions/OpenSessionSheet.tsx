import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { sessionMetaFirstLabel } from "../../features/console/sessionStatus";
import { useServersHealth } from "../../features/settings/hooks";
import { listServerDirectories } from "../../lib/api/fs";
import { deleteSession, listSessions } from "../../lib/api/sessions";
import { loadRecentWorkdirs, touchRecentWorkdir } from "../../lib/storage/recentWorkdirs";
import { DRAFT_KEY_BLANK, useDraftStore } from "../../stores/draft";
import { useOpenedSessionsStore } from "../../stores/openedSessions";
import { useOpenSessionStore } from "../../stores/openSession";
import type { OpenSessionTab } from "../../stores/openSession";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import styles from "./OpenSessionSheet.module.css";

export function OpenSessionSheet() {
  const open = useOpenSessionStore((state) => state.open);
  const tab = useOpenSessionStore((state) => state.tab);
  const setTab = useOpenSessionStore((state) => state.setTab);
  const closeModal = useOpenSessionStore((state) => state.closeModal);
  if (!open) return null;
  return (
    <div className={styles.scrim} onClick={closeModal}>
      <div className={styles.sheet} onClick={(event) => event.stopPropagation()}>
        <div className={styles.grabber} />
        <div className={styles.head}>
          <span className={styles.title}>OPEN SESSION</span>
          <button type="button" className={styles.closeBtn} aria-label="close" onClick={closeModal}>
            ×
          </button>
        </div>
        <div className={styles.tabs}>
          {(["blank", "history"] as OpenSessionTab[]).map((key) => (
            <button
              key={key}
              type="button"
              className={tab === key ? `${styles.tab} ${styles.tabActive}` : styles.tab}
              onClick={() => setTab(key)}
            >
              {key === "blank" ? "NEW BLANK" : "OPEN HISTORY"}
            </button>
          ))}
        </div>
        {tab === "blank" ? <BlankTab /> : <HistoryTab />}
      </div>
    </div>
  );
}

function BlankTab() {
  const navigate = useNavigate();
  const server = useServersStore(selectActiveServer);
  const updateDraft = useDraftStore((state) => state.updateDraft);
  const closeModal = useOpenSessionStore((state) => state.closeModal);
  const [workdir, setWorkdir] = useState("");
  const [completionOpen, setCompletionOpen] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const health = useServersHealth(server ? [server] : [], null);
  const online = health[0]?.kind === "ok";

  const parent = workdir.includes("/") ? workdir.slice(0, workdir.lastIndexOf("/")) : "";
  const dirsQuery = useQuery({
    queryKey: ["m-fs", server?.id ?? "", parent],
    enabled: server !== null && online && completionOpen && !dismissed,
    retry: 0,
    queryFn: () => listServerDirectories(server!, parent),
  });
  const recents = server
    ? loadRecentWorkdirs().filter((item) => item.serverId === server.id).slice(0, 3)
    : [];
  const dirCandidates = useMemo(() => {
    const entries = dirsQuery.data?.entries ?? [];
    return entries.filter((entry) => entry.type === "dir").map((entry) => `${parent ? `${parent}/` : ""}${entry.name}`);
  }, [dirsQuery.data, parent]);

  const pick = (dir: string) => {
    setWorkdir(dir);
    setDismissed(true);
  };
  const create = () => {
    if (!server) return;
    const dir = workdir.trim();
    if (dir) touchRecentWorkdir({ serverId: server.id, workdir: dir, usedAt: new Date().toISOString() });
    updateDraft(DRAFT_KEY_BLANK, { workdir: dir });
    closeModal();
    navigate("/m/console");
  };

  return (
    <div className={`${styles.tabBody} overlay-scroll`}>
      <div className={styles.fieldLabel}>WORKDIR · MUST EXIST ON THIS PODIUM</div>
      <div className={styles.workdirRow}>
        <span className={styles.workdirIcon}>{"{}"}</span>
        <input
          className={styles.workdirInput}
          value={workdir}
          placeholder="~/Projects/conductor"
          spellCheck={false}
          onChange={(event) => {
            setWorkdir(event.target.value);
            setCompletionOpen(true);
            setDismissed(false);
          }}
          onFocus={() => setCompletionOpen(true)}
        />
        <button type="button" className={styles.browseBtn} onClick={() => setDismissed(false)} aria-label="browse directory candidates">
          BROWSE
        </button>
        <button type="button" className={styles.createBtn} onClick={create} disabled={!online}>
          CREATE ↵
        </button>
      </div>
      {completionOpen && !dismissed ? (
        <div className={styles.completion}>
          {recents.length > 0 ? (
            <>
              <div className={styles.completionGroup}>RECENT</div>
              {recents.map((item) => (
                <button key={item.workdir} type="button" className={styles.completionRow} onClick={() => pick(item.workdir)}>
                  🕘 {item.workdir}
                </button>
              ))}
            </>
          ) : null}
          {dirCandidates.length > 0 ? (
            <>
              <div className={styles.completionGroup}>DIRECTORIES · {parent || "~"}</div>
              {dirCandidates.slice(0, 8).map((dir) => (
                <button key={dir} type="button" className={styles.completionRow} onClick={() => pick(dir)}>
                  ▸ {dir.split("/").pop()}
                </button>
              ))}
            </>
          ) : null}
          {recents.length === 0 && dirCandidates.length === 0 ? (
            <div className={styles.completionEmpty}>Type a path prefix to get directory candidates</div>
          ) : null}
        </div>
      ) : null}
      <div className={styles.sheetNote}>
        CREATE sits inside the input row: the completion popover opens below the input, so it can never cover the inline button
      </div>
    </div>
  );
}

function HistoryTab() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const server = useServersStore(selectActiveServer);
  const opened = useOpenedSessionsStore((state) => state.items);
  const closeModal = useOpenSessionStore((state) => state.closeModal);
  const [query, setQuery] = useState("");
  const [confirmingDelete, setConfirmingDelete] = useState<string | null>(null);
  const sessionsQuery = useQuery({
    queryKey: [server?.id ?? "", "sessions", query],
    enabled: server !== null,
    retry: 0,
    queryFn: () => listSessions(server!, { q: query || undefined, limit: 5 }),
  });
  const items = (sessionsQuery.data?.items ?? [])
    .filter((item) => !opened.some((openedItem) => openedItem.serverId === server?.id && openedItem.sid === item.session_id))
    .slice(0, 5);

  const openSelected = (sid: string) => {
    if (!server) return;
    useOpenedSessionsStore.getState().register(server.id, sid);
    closeModal();
    navigate(`/m/console/${encodeURIComponent(sid)}`);
  };
  const removeMutation = useMutation({
    mutationFn: (sid: string) => {
      if (!server) throw new Error("Podium unavailable");
      return deleteSession(server, sid);
    },
    onSuccess: () => {
      if (server) void queryClient.invalidateQueries({ queryKey: [server.id, "sessions"] });
      setConfirmingDelete(null);
    },
  });

  return (
    <div className={`${styles.tabBody} overlay-scroll`}>
      <input
        className={styles.searchInput}
        value={query}
        placeholder="search sessions… · ?q= debounced 250ms"
        spellCheck={false}
        onChange={(event) => setQuery(event.target.value)}
      />
      <div className={styles.historyHead}>
        <span>HISTORY · GET /API/SESSIONS</span>
        <span>RECENT 5</span>
      </div>
      <div className={styles.historyList}>
        {items.map((item) => (
          <div key={item.session_id} className={styles.historyRow}>
            <button type="button" className={styles.historyRowMain} onClick={() => openSelected(item.session_id)}>
              <span className={styles.historyTitle}>{item.title}</span>
              <span className={styles.historyMeta}>
                {sessionMetaFirstLabel(item)} · {item.active_turn ? "…" : ""}
              </span>
            </button>
            <button
              type="button"
              className={styles.historyDelete}
              aria-label={`Delete ${item.title}`}
              onClick={() => setConfirmingDelete(confirmingDelete === item.session_id ? null : item.session_id)}
            >
              ✕
            </button>
            {confirmingDelete === item.session_id ? (
              <div className={styles.historyConfirm}>
                Delete permanently?
                <button type="button" className={styles.historyConfirmYes} onClick={() => removeMutation.mutate(item.session_id)}>
                  DELETE
                </button>
                <button type="button" className={styles.historyConfirmNo} onClick={() => setConfirmingDelete(null)}>
                  cancel
                </button>
              </div>
            ) : null}
          </div>
        ))}
      </div>
      <button type="button" className={styles.openSelectedBtn} disabled={items.length === 0} onClick={() => items[0] && openSelected(items[0].session_id)}>
        OPEN SELECTED ⏎
      </button>
      <div className={styles.sheetNote}>✕ deletes permanently (409 if a turn is running) · sessions already open are not listed</div>
    </div>
  );
}
