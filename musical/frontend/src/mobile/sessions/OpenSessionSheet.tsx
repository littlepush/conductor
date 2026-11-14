import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";

import { deleteSession, listSessions } from "../../lib/api/sessions";
import { listServerDirectories } from "../../lib/api/fs";
import { loadRecentWorkdirs, touchRecentWorkdir } from "../../lib/storage/recentWorkdirs";
import { useServersHealth } from "../../features/settings/hooks";
import { sessionMetaFirstLabel } from "../../features/console/sessionStatus";
import { useOpenedSessionsStore } from "../../stores/openedSessions";
import { useServersStore } from "../../stores/servers";
import { useOpenSessionStore } from "../../stores/openSession";
import { useDraftStore, DRAFT_KEY_BLANK } from "../../stores/draft";
import type { OpenSessionTab } from "../../stores/openSession";

import styles from "./OpenSessionSheet.module.css";

// 打开会话 bottom sheet（mobile 方案 M3b，定稿图 M1 / M1.1 / M1.2 / M1.3）。
// 与 web OpenSessionModal 同一数据链路，仅外壳换 bottom sheet：
// - NEW BLANK：server chips（offline 不可选）+ workdir 输入行，CREATE 在行内
//   右侧（补全浮层在输入下方，行内按钮永远盖不住，web 2026-11-03 入口批改）；
//   补全 = 本地最近（本服务器）置顶 + GET /api/fs 服务器目录候选；点选候选
//   = 选中并收起；CREATE → 写空白草稿（首次发送才建会话）进 /m/console；
// - OPEN HISTORY：server chips（all/各服务器）+ 服务端全局搜索（?q= 防抖）+
//   默认 5 条 + 行尾 ✕ 物理删除 + OPEN SELECTED；已打开的会话不再列出
//   （web 2026-11-04 口径）。

export function OpenSessionSheet() {
  const open = useOpenSessionStore((s) => s.open);
  const tab = useOpenSessionStore((s) => s.tab);
  const setTab = useOpenSessionStore((s) => s.setTab);
  const closeModal = useOpenSessionStore((s) => s.closeModal);
  if (!open) {
    return null;
  }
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

/** NEW BLANK：server chips + workdir 输入行（CREATE 行内）+ 补全浮层 */
function BlankTab() {
  const navigate = useNavigate();
  const servers = useServersStore((s) => s.servers);
  const activeServerIdNow = useServersStore((s) => s.activeServerId);
  const setActiveServer = useServersStore((s) => s.setActiveServer);
  const updateDraft = useDraftStore((s) => s.updateDraft);
  const closeModal = useOpenSessionStore((s) => s.closeModal);
  const [serverId, setServerId] = useState(activeServerIdNow);
  const [workdir, setWorkdir] = useState("");
  const [completionOpen, setCompletionOpen] = useState(false);
  const [dismissed, setDismissed] = useState(false);

  const server = servers.find((s) => s.id === serverId) ?? null;
  const health = useServersHealth(server ? [server] : [], null);
  const online = health[0]?.kind === "ok";

  // 补全：本地最近（本服务器）置顶 + 服务器目录候选（GET /api/fs 按父目录）
  const parent = workdir.includes("/") ? workdir.slice(0, workdir.lastIndexOf("/")) : "";
  const dirsQuery = useQuery({
    queryKey: ["m-fs", serverId, parent],
    enabled: server !== null && online && completionOpen && !dismissed,
    retry: 0,
    queryFn: () => listServerDirectories(server as NonNullable<typeof server>, parent),
  });
  // 最近记录在 localStorage（不响应式）：不 useMemo，每次渲染直接读
  //（浮层重开 / 换服务器时自然重读最新值，量小无性能问题）
  const recents = loadRecentWorkdirs().filter((r) => r.serverId === serverId).slice(0, 3);
  const dirCandidates = useMemo(() => {
    const entries = dirsQuery.data?.entries ?? [];
    return entries.filter((e) => e.type === "dir").map((e) => `${parent ? parent + "/" : ""}${e.name}`);
  }, [dirsQuery.data, parent]);

  const showCompletion = completionOpen && !dismissed;

  const pick = (dir: string) => {
    setWorkdir(dir);
    setDismissed(true);
  };

  const create = () => {
    if (!server) {
      return;
    }
    const dir = workdir.trim();
    if (dir) {
      touchRecentWorkdir({ serverId: server.id, workdir: dir, usedAt: new Date().toISOString() });
    }
    setActiveServer(server.id);
    updateDraft(DRAFT_KEY_BLANK, { workdir: dir });
    closeModal();
    navigate("/m/console");
  };

  return (
    <div className={`${styles.tabBody} overlay-scroll`}>
      <div className={styles.fieldLabel}>SERVER · HOST OF THE WORKDIR</div>
      <div className={styles.chipRow}>
        {servers.map((s) => {
          const onlineChip = s.id === serverId ? online : null;
          return (
            <button
              key={s.id}
              type="button"
              className={s.id === serverId ? `${styles.chip} ${styles.chipActive}` : styles.chip}
              disabled={onlineChip === false}
              onClick={() => {
                setServerId(s.id);
                setDismissed(false);
              }}
            >
              {s.name}
            </button>
          );
        })}
      </div>
      <div className={styles.fieldLabel}>WORKDIR · MUST EXIST ON THE SELECTED SERVER</div>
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
        <button
          type="button"
          className={styles.browseBtn}
          onClick={() => setDismissed(false)}
          aria-label="browse directory candidates"
        >
          BROWSE
        </button>
        <button type="button" className={styles.createBtn} onClick={create} disabled={!online}>
          CREATE ↵
        </button>
      </div>
      {showCompletion ? (
        <div className={styles.completion}>
          {recents.length > 0 ? (
            <>
              <div className={styles.completionGroup}>RECENT · THIS SERVER</div>
              {recents.map((r) => (
                <button key={r.workdir} type="button" className={styles.completionRow} onClick={() => pick(r.workdir)}>
                  🕘 {r.workdir}
                </button>
              ))}
            </>
          ) : null}
          {dirCandidates.length > 0 ? (
            <>
              <div className={styles.completionGroup}>DIRS · {server?.name}:{parent || "~"}</div>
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

/** OPEN HISTORY：server chips + 服务端搜索 + 列表 + ✕ 删除 + OPEN SELECTED */
function HistoryTab() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const servers = useServersStore((s) => s.servers);
  const opened = useOpenedSessionsStore((s) => s.items);
  const closeModal = useOpenSessionStore((s) => s.closeModal);
  const [filterServer, setFilterServer] = useState<string>("all");
  const [q, setQ] = useState("");
  const [confirmingDelete, setConfirmingDelete] = useState<string | null>(null);

  const targetServers = filterServer === "all" ? servers : servers.filter((s) => s.id === filterServer);
  const queries = useQueriesWrapper(targetServers, q);

  const openSelected = (sid: string, serverId: string) => {
    useOpenedSessionsStore.getState().register(serverId, sid);
    closeModal();
    navigate(`/m/console/${encodeURIComponent(sid)}?server=${serverId}`);
  };

  const removeMutation = useMutation({
    mutationFn: ({ serverId, sid }: { serverId: string; sid: string }) => {
      const server = servers.find((s) => s.id === serverId);
      if (!server) {
        throw new Error("unknown server");
      }
      return deleteSession(server, sid);
    },
    onSuccess: (_data, vars) => {
      void queryClient.invalidateQueries({ queryKey: [vars.serverId, "sessions"] });
      setConfirmingDelete(null);
    },
  });

  return (
    <div className={`${styles.tabBody} overlay-scroll`}>
      <div className={styles.fieldLabel}>SERVER</div>
      <div className={styles.chipRow}>
        <button
          type="button"
          className={filterServer === "all" ? `${styles.chip} ${styles.chipActive}` : styles.chip}
          onClick={() => setFilterServer("all")}
        >
          all
        </button>
        {servers.map((s) => (
          <button
            key={s.id}
            type="button"
            className={filterServer === s.id ? `${styles.chip} ${styles.chipActive}` : styles.chip}
            onClick={() => setFilterServer(s.id)}
          >
            {s.name}
          </button>
        ))}
      </div>
      <input
        className={styles.searchInput}
        value={q}
        placeholder="search all sessions… · ?q= debounced 250ms"
        spellCheck={false}
        onChange={(event) => setQ(event.target.value)}
      />
      <div className={styles.historyHead}>
        <span>HISTORY · GET /API/SESSIONS</span>
        <span>RECENT 5</span>
      </div>
      <div className={styles.historyList}>
        {queries.map(({ server, items }) =>
          items
            .filter((item) => !opened.some((o) => o.serverId === server.id && o.sid === item.session_id))
            .slice(0, 5)
            .map((item) => (
              <div key={`${server.id}/${item.session_id}`} className={styles.historyRow}>
                <button
                  type="button"
                  className={styles.historyRowMain}
                  onClick={() => openSelected(item.session_id, server.id)}
                >
                  <span className={styles.historyTitle}>{item.title}</span>
                  <span className={styles.historyMeta}>
                    {/* 首段文案口径见 sessionMetaFirstLabel（模板会话回退首个模板名，Issue #115） */}
                    {server.name} · {sessionMetaFirstLabel(item)} · {item.active_turn ? "…" : ""}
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
                    Delete permanently on the server?
                    <button
                      type="button"
                      className={styles.historyConfirmYes}
                      onClick={() => removeMutation.mutate({ serverId: server.id, sid: item.session_id })}
                    >
                      DELETE
                    </button>
                    <button type="button" className={styles.historyConfirmNo} onClick={() => setConfirmingDelete(null)}>
                      cancel
                    </button>
                  </div>
                ) : null}
              </div>
            )),
        )}
      </div>
      <button
        type="button"
        className={styles.openSelectedBtn}
        onClick={() => {
          const first = queries.find((query) => query.items.length > 0);
          if (first) {
            openSelected(first.items[0].session_id, first.server.id);
          }
        }}
      >
        OPEN SELECTED ⏎
      </button>
      <div className={styles.sheetNote}>✕ deletes permanently on the server (409 if a turn is running) · sessions already open are not listed</div>
    </div>
  );
}

/** 历史列表查询（各服务器 ?q= 全局搜索，防抖由 staleTime + 手动触发近似） */
function useQueriesWrapper(
  servers: ReturnType<typeof useServersStore.getState>["servers"],
  q: string,
): { server: (typeof servers)[number]; items: ReturnType<typeof listSessions> extends Promise<{ items: infer T }> ? T : never }[] {
  const queries = useQueries({
    queries: servers.map((server) => ({
      queryKey: [server.id, "sessions", q],
      retry: 0,
      queryFn: () => listSessions(server, { q: q || undefined, limit: 5 }),
    })),
  });
  return servers.map((server, index) => ({
    server,
    items: (queries[index]?.data?.items ?? []) as never,
  }));
}
