import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocation, useNavigate } from "react-router";

import { Button } from "../../components/Button";
import { Chip } from "../../components/Chip";
import { Icon } from "../../components/icons";
import { Modal } from "../../components/Modal";
import { Tabs } from "../../components/Tabs";
import { showToast } from "../../components/toastStore";
import type { FixtureHealth } from "../../features/settings/hooks";
import { useServersHealth } from "../../features/settings/hooks";
import { deleteSession, listSessions } from "../../lib/api/sessions";
import { listServerDirectories } from "../../lib/api/fs";
import type { ServerEntry, SessionItem } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { formatSessionTime } from "../../lib/format";
import { loadRecentWorkdirs, touchRecentWorkdir, type RecentWorkdir } from "../../lib/storage/recentWorkdirs";
import { closeInstance, currentInstanceFromLocation } from "../console/closeInstance";
import { DRAFT_KEY_BLANK, useDraftStore } from "../../stores/draft";
import { useOpenedSessionsStore } from "../../stores/openedSessions";
import { useServersStore } from "../../stores/servers";
import { useOpenSessionStore } from "../../stores/openSession";
import { MENU_PANEL_MAX_HEIGHT } from "../../components/menuPanel";
import { completionNote, filterRecents, joinDirPath, lastSegmentOf, parentDirectoryOf } from "./match";
import styles from "./OpenSessionModal.module.css";

// S1 打开会话弹窗（designs/web/screens/S1 / S1.1 / S1.2；2026-11-03 入口批改，见 navigation.md 变更记录）：
// - NEW BLANK：server chips（offline 不可选）+ workdir 输入行。CREATE 按钮就放在输入行内
//   （2026-11-03 用户定稿：补全浮层绝对定位在输入下方，底部按钮会被浮层盖住且点不到，
//   按钮移进输入行后浮层再也盖不住它）；点选浮层候选项 = 选中该目录并关掉浮层
//   （关掉后不再因候选重算复弹，直到输入内容变化或重新 BROWSE）；
// - OPEN HISTORY：server chips + 服务端全局搜索（GET /api/sessions?q=，全表过滤，
//   2026-11-03 用户定稿：搜索不做本地过滤）+ 最近会话行（最多 HISTORY_LIMIT 条，
//   更多靠搜索）；行尾 ✕ = 服务端物理删除（DELETE /api/sessions/{sid}，podium §4.4）。
//   2026-11-05 用户反馈：已打开的会话不再列出（侧栏已有入口，再列一次只是重复）——
//   搜索仍在服务端，本地按已打开清单过滤，拉取条数补足过滤量，列表只留未打开的。
//   本页签不出现 workdir 输入（打开历史会话用会话自身缺省值，不需要选目录）。

/** 历史页签默认列出的最多条数（更多的旧会话靠服务端搜索触达）。 */
const HISTORY_LIMIT = 5;

/** 搜索防抖（毫秒）：停顿后再发请求，避免每个键击一次往返。 */
const SEARCH_DEBOUNCE_MS = 250;

/** fixture 态（?fixture=s1 / s1-1 / s1-2）注入的弹窗数据。 */
export interface OpenSessionFixture {
  health: Record<string, FixtureHealth>;
  openSession?: {
    tab: "blank" | "history";
    serverId: string;
    workdir?: string;
    /** s1-2：补全浮层常开 + 输入值 "~/Proj"。 */
    completionOpen?: boolean;
    /** 走查批 G8：s1-2 的服务器目录候选（fixture 直接给最终过滤后的清单）。
     *  真实态走 GET /api/fs?path=（podium P3），按输入前缀父目录查询。 */
    serverDirs?: string[];
    /** s1-1：历史列表固定数据（按服务器 id）。 */
    sessionsByServer?: Record<string, SessionItem[]>;
  };
}

/** 防抖取值：value 稳定 delayMs 后才更新（搜索请求的触发口径）。 */
function useDebouncedValue<T>(value: T, delayMs: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delayMs);
    return () => window.clearTimeout(timer);
  }, [value, delayMs]);
  return debounced;
}

export function OpenSessionModal() {
  const open = useOpenSessionStore((s) => s.open);
  const tab = useOpenSessionStore((s) => s.tab);
  const setTab = useOpenSessionStore((s) => s.setTab);
  const closeModal = useOpenSessionStore((s) => s.closeModal);

  const servers = useServersStore((s) => s.servers);
  const activeServerId = useServersStore((s) => s.activeServerId);
  const setActiveServer = useServersStore((s) => s.setActiveServer);
  const updateDraft = useDraftStore((s) => s.updateDraft);
  const navigate = useNavigate();
  const location = useLocation();
  const queryClientHook = useQueryClient();

  const fx = useFixture<OpenSessionFixture>();
  const fixtureData = fx.kind === "on" ? (fx.data.openSession ?? null) : null;
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;
  const health = useServersHealth(servers, fixtureHealth);

  // ---- 表单状态（关掉弹窗再开 = 重置） ----
  const [serverId, setServerId] = useState<string | null>(null);
  const [workdir, setWorkdir] = useState("");
  const [browseOpen, setBrowseOpen] = useState(false);
  // 点选候选 / 重新聚焦输入前的“浮层已收起”标记：服务端目录候选会按新输入重算，
  // 点选后 workdir 变化会让候选立刻重算复弹（选中的目录还在新候选里）——
  // 没有这个标记，浮层永远关不掉，CREATE（曾在底部）就一直被盖住（2026-11-03 入口批改根因）。
  const [completionDismissed, setCompletionDismissed] = useState(false);
  const [search, setSearch] = useState("");
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(null);

  const effectiveServerId = serverId ?? activeServerId;
  const selectedServer: ServerEntry | null =
    servers.find((server) => server.id === effectiveServerId) ?? servers[0] ?? null;

  const [recents, setRecents] = useState<RecentWorkdir[]>([]);

  // 弹窗开关迁移时刷新本地状态（渲染期派生调整，React 官方模式）：
  // 打开 = 重读最近使用 workdir；关闭 = 重置表单（下次打开是全新状态）。
  const [wasOpen, setWasOpen] = useState(open);
  if (open !== wasOpen) {
    setWasOpen(open);
    if (open) {
      setRecents(loadRecentWorkdirs());
    } else {
      setServerId(null);
      setWorkdir("");
      setBrowseOpen(false);
      setCompletionDismissed(false);
      setSearch("");
      setSelectedSessionId(null);
      setRecents([]);
    }
  }

  // fixture 注入（s1 / s1-1 / s1-2 复刻设计稿示例内容；渲染期派生调整同上）
  const [seededFixture, setSeededFixture] = useState<unknown>(null);
  if (fixtureData !== seededFixture) {
    setSeededFixture(fixtureData);
    if (fixtureData) {
      setServerId(fixtureData.serverId);
      setWorkdir(fixtureData.workdir ?? "");
      setBrowseOpen(fixtureData.completionOpen ?? false);
      setTab(fixtureData.tab);
    }
  }

  const matches = useMemo(() => filterRecents(recents, workdir), [recents, workdir]);


  const serverById = (id: string): ServerEntry | null => servers.find((server) => server.id === id) ?? null;

  const pickRecent = (item: RecentWorkdir) => {
    setServerId(item.serverId);
    setWorkdir(item.workdir);
    setBrowseOpen(false);
    setCompletionDismissed(true);
  };

  const pickServerDir = (dir: string) => {
    setWorkdir(dir);
    setBrowseOpen(false);
    setCompletionDismissed(true);
  };

  const openBlank = () => {
    if (!selectedServer) return;
    const dir = workdir.trim();
    if (dir) {
      touchRecentWorkdir({ serverId: selectedServer.id, workdir: dir, usedAt: new Date().toISOString() });
    }
    // 草稿归属当前服务器：空白会话首次发送才建会话（S2.4，POST /api/sessions 在 U5 接线）
    setActiveServer(selectedServer.id);
    updateDraft(DRAFT_KEY_BLANK, { workdir: dir });
    closeModal();
    navigate("/");
  };

  const openSelected = (sid: string, server: ServerEntry) => {
    closeModal();
    navigate(`/session/${sid}?server=${server.id}`);
  };

  // 历史行 ✕：服务端物理删除（DELETE /api/sessions/{sid}，podium §4.4 级联硬删）。
  // 删的是当前打开的实例时 closeInstance 负责清草稿 / 抽屉 / 侧栏条目并导航离开；
  // 列表缓存按 [serverId, "sessions"] 前缀失效——侧栏与本弹窗历史列表一并刷新。
  const deleteMutation = useMutation({
    mutationFn: ({ sid, server }: { sid: string; server: ServerEntry }) => deleteSession(server, sid),
    onSuccess: (_result, { sid, server }) => {
      closeInstance(
        { serverId: server.id, sessionId: sid },
        currentInstanceFromLocation(location),
        (to) => void navigate(to),
      );
      if (selectedSessionId === sid) {
        setSelectedSessionId(null);
      }
    },
    onSettled: (_result, _error, { server }) => {
      void queryClientHook.invalidateQueries({ queryKey: [server.id, "sessions"] });
    },
    onError: (error) => {
      showToast(error instanceof Error ? error.message : "delete failed");
    },
  });

  // ⏎ = 主动作（CREATE / OPEN SELECTED 按钮上的 ↵）；历史页签按定稿图常显可用态：
  // 无显式选择时打开列表第一条（最近更新），有选择开所选。
  const handleEnter = () => {
    if (tab === "blank") {
      openBlank();
      return;
    }
    if (!selectedServer) return;
    const target = selectedSessionId ?? historyItems[0]?.session_id ?? null;
    if (target) {
      openSelected(target, selectedServer);
    }
  };

  const serverHealthIndex = (id: string) => servers.findIndex((server) => server.id === id);
  const serverOnline = (id: string): boolean => {
    const index = serverHealthIndex(id);
    const state = index >= 0 ? health[index] : undefined;
    return state?.kind === "ok";
  };

  // 走查批 G8：服务器目录候选（按输入前缀的父目录查列目录，只列目录）。
  // fixture 态直接用注入的清单；真实态走 GET /api/fs?path=（podium 已落地，
  // 归一化与会话创建的 workdir 处理同一套）；接口失败 → query 失败 →
  // 该组整体隐藏，浮层只剩本地最近组。
  const fixtureServerDirs = fixtureData?.serverDirs ?? null;
  const parentDir = parentDirectoryOf(workdir);
  const inputSegment = lastSegmentOf(workdir);
  const dirsQuery = useQuery({
    queryKey: [effectiveServerId ?? "", "server-fs-dirs", parentDir ?? ""],
    enabled:
      fixtureServerDirs === null &&
      open &&
      tab === "blank" &&
      parentDir !== null &&
      selectedServer !== null &&
      serverOnline(selectedServer.id),
    retry: 0,
    staleTime: 60_000,
    queryFn: () => listServerDirectories(selectedServer as ServerEntry, parentDir as string),
  });
  const serverDirs = useMemo((): string[] | null => {
    if (fixtureServerDirs !== null) return fixtureServerDirs;
    if (!dirsQuery.isSuccess) return null;
    return dirsQuery.data.entries
      .filter((entry) => entry.type === "dir")
      .filter((entry) => !inputSegment || entry.name.toLowerCase().startsWith(inputSegment))
      .map((entry) => joinDirPath(parentDir as string, entry.name));
  }, [fixtureServerDirs, dirsQuery.isSuccess, dirsQuery.data, inputSegment, parentDir]);

  const completionVisible =
    !completionDismissed &&
    (browseOpen || matches.length > 0 || (serverDirs !== null && serverDirs.length > 0));

  const blankDisabled = !selectedServer || !workdir.trim();
  const fixtureFocus = fixtureData?.tab === "blank";

  // 历史页签的会话列表：真实态 = GET /api/sessions 的服务端全局搜索（?q= 全表过滤，
  // 2026-11-03 用户定稿：搜索不做本地过滤），默认无搜索时只取最近 HISTORY_LIMIT 条；
  // 2026-11-05 起本地再过滤掉已打开的会话（侧栏已有入口，再列一次只是重复）——
  // 拉取条数按 HISTORY_LIMIT + 该服务器已打开数补足，过滤后仍尽量满 HISTORY_LIMIT 条；
  // openedCount 进 queryKey：打开 / 移除会话后拉取窗口随之变化，自动重查。
  // fixture 态（s1-1）无服务端可查，退回注入数据的本地过滤 + 截断，保持走查页可用
  // （fixture 不读已打开清单，行为与定稿图一致）。
  const historyServer = tab === "history" ? selectedServer : null;
  const historyOnline = historyServer ? serverOnline(historyServer.id) : false;
  const fixtureSessions = fixtureData?.sessionsByServer ?? null;
  const openedItems = useOpenedSessionsStore((s) => s.items);
  const historyServerId = historyServer?.id ?? null;
  const openedCount = historyServerId
    ? openedItems.filter((item) => item.serverId === historyServerId).length
    : 0;
  const openedSids = useMemo(() => {
    const sids = new Set<string>();
    if (historyServerId) {
      for (const item of openedItems) {
        if (item.serverId === historyServerId) {
          sids.add(item.sid);
        }
      }
    }
    return sids;
  }, [openedItems, historyServerId]);
  const trimmedSearch = search.trim();
  const debouncedSearch = useDebouncedValue(trimmedSearch, SEARCH_DEBOUNCE_MS);
  const historyQuery = useQuery({
    queryKey: [historyServer?.id ?? "", "sessions", "s1-history", debouncedSearch, openedCount],
    enabled: historyServer !== null && historyOnline && fixtureSessions === null,
    staleTime: 15_000,
    queryFn: () =>
      listSessions(historyServer as ServerEntry, {
        limit: HISTORY_LIMIT + openedCount,
        ...(debouncedSearch ? { q: debouncedSearch } : {}),
      }),
  });
  // 历史条目是 ≤5 条的廉价数组运算，不做手动 memo（React Compiler 对此处的
  // 手动 memo 无法保留，同原本地过滤口径直接算）
  const historyItems: SessionItem[] = (() => {
    if (fixtureSessions && historyServer) {
      const source = fixtureSessions[historyServer.id] ?? [];
      const query = trimmedSearch.toLowerCase();
      return (
        query
          ? source.filter(
              (item) =>
                item.title.toLowerCase().includes(query) || item.session_id.toLowerCase().includes(query),
            )
          : source
      ).slice(0, HISTORY_LIMIT);
    }
    return (historyQuery.data?.items ?? [])
      .filter((item) => !openedSids.has(item.session_id))
      .slice(0, HISTORY_LIMIT);
  })();
  const historyTotal = fixtureSessions ? null : (historyQuery.data?.total ?? null);
  const historySearching = debouncedSearch !== "";
  // 服务端有会话、没在搜索、行却全被过滤 → 空态说明「已全部打开」
  const allSessionsOpen =
    fixtureSessions === null && !historySearching && (historyTotal ?? 0) > 0 && historyItems.length === 0;

  return (
    <Modal
      open={open}
      onClose={closeModal}
      title="OPEN SESSION"
      hint="esc"
      className={styles.modal}
      footClassName={styles.foot}
      footer={
        tab === "blank" ? undefined : (
          <Button
            block
            className={styles.primaryAction}
            disabled={historyItems.length === 0}
            onClick={() => {
              if (!selectedServer) return;
              const target = selectedSessionId ?? historyItems[0]?.session_id;
              if (target) openSelected(target, selectedServer);
            }}
          >
            OPEN SELECTED ↵
          </Button>
        )
      }
    >
      <div onKeyDown={(event) => {
        if (event.key === "Enter" && (event.target as HTMLElement).tagName !== "TEXTAREA") {
          event.preventDefault();
          handleEnter();
        }
      }}>
        <Tabs
          fill
          className={styles.tabsWrap}
          tabs={[
            { key: "blank", label: "NEW BLANK" },
            { key: "history", label: "OPEN HISTORY" },
          ]}
          active={tab}
          onChange={(key) => setTab(key as "blank" | "history")}
        />

        {/* SERVER 字段行两个页签共用；WORKDIR 只属于 NEW BLANK（2026-11-03 入口批改：
            打开历史会话用会话自身缺省值，历史页签不再出现 workdir 输入） */}
        <div className={styles.labelRow}>
          <span className={styles.label}>SERVER</span>
          <span className={styles.labelNote}>· host of the workdir</span>
        </div>
        <div className={`${styles.chips} ${tab === "history" ? styles.chipsHistory : ""}`}>
          {servers.map((server) => {
            const index = serverHealthIndex(server.id);
            const state = index >= 0 ? health[index] : undefined;
            const offline = state?.kind === "fail";
            return (
              <Chip
                key={server.id}
                label={offline ? `${server.name.toLowerCase()} · offline` : server.name.toLowerCase()}
                selected={selectedServer?.id === server.id}
                disabled={offline}
                dot={state?.kind === "ok" ? "ok" : offline ? "err" : "none"}
                onClick={() => setServerId(server.id)}
              />
            );
          })}
        </div>

        {/* WORKDIR 输入行（NEW BLANK 专属）：CREATE 放在行内右侧——补全浮层
            绝对定位在输入下方，行内按钮永远不会被浮层盖住（2026-11-03 入口批改） */}
        {tab === "blank" && (
          <>
            <div className={styles.labelRow}>
              <span className={styles.label}>WORKDIR</span>
              <span className={styles.labelNote}>· must exist on the selected server</span>
            </div>
            <div className={styles.workdirWrap}>
              <div className={`${styles.workdirField} ${fixtureFocus ? styles.focused : ""}`}>
                <Icon name="folder" size={13} className={styles.workdirIcon} />
                <input
                  className={styles.workdirInput}
                  value={workdir}
                  placeholder=""
                  aria-label="workdir"
                  onChange={(event) => {
                    setWorkdir(event.target.value);
                    setBrowseOpen(false);
                    setCompletionDismissed(false);
                  }}
                  onFocus={() => setBrowseOpen(false)}
                />
                <button
                  type="button"
                  className={styles.browseButton}
                  onClick={() => {
                    setBrowseOpen((current) => {
                      if (!current) setCompletionDismissed(false);
                      return !current;
                    });
                  }}
                >
                  BROWSE
                </button>
                <Button
                  className={styles.createButton}
                  disabled={blankDisabled}
                  onClick={openBlank}
                >
                  CREATE ↵
                </Button>
              </div>
              {completionVisible && (
                <CompletionPanel
                  recents={browseOpen ? recents : matches}
                  serverDirs={serverDirs}
                  activeCount={matches.length}
                  browseMode={browseOpen}
                  serverOnline={selectedServer ? serverOnline(selectedServer.id) : false}
                  serverById={serverById}
                  onPick={pickRecent}
                  onPickDir={pickServerDir}
                />
              )}
            </div>

            <div className={`${styles.labelRow} ${styles.recentLabel}`}>
              <span className={styles.label}>RECENT</span>
            </div>
            <div className={styles.recentRows}>
              {recents.slice(0, 8).map((item) => (
                <button key={`${item.serverId}:${item.workdir}`} type="button" className={styles.recentRow} onClick={() => pickRecent(item)}>
                  <Icon name="folder" size={13} className={styles.folderIcon} />
                  <span className={styles.path}>{item.workdir}</span>
                  <span className={styles.serverTag}>{serverById(item.serverId)?.name.toLowerCase() ?? item.serverId}</span>
                </button>
              ))}
            </div>
          </>
        )}

        {tab === "history" && selectedServer && (
          <HistoryTab
            sessions={historyItems}
            total={historyTotal}
            searching={historySearching}
            allOpen={allSessionsOpen}
            online={serverOnline(selectedServer.id)}
            deleting={deleteMutation.isPending ? deleteMutation.variables?.sid ?? null : null}
            search={search}
            onSearchChange={setSearch}
            selectedSessionId={selectedSessionId}
            onSelectSession={setSelectedSessionId}
            onOpen={(sid) => openSelected(sid, selectedServer)}
            onDelete={(sid) => deleteMutation.mutate({ sid, server: selectedServer })}
          />
        )}
      </div>
    </Modal>
  );
}

/** S1.2 补全浮层（走查批 G8 定稿）：绝对定位在 workdir 输入下方，不挤压布局。
 *  两组候选：RECENT · local（置顶）+ SERVER DIRS（接口可用时）。
 *  点选任一候选 = 选中并收起浮层（由父组件的 completionDismissed 保证不再复弹）。 */
function CompletionPanel({
  recents,
  serverDirs,
  activeCount,
  browseMode,
  serverOnline,
  serverById,
  onPick,
  onPickDir,
}: {
  recents: RecentWorkdir[];
  serverDirs: string[] | null;
  activeCount: number;
  browseMode: boolean;
  serverOnline: boolean;
  serverById: (id: string) => ServerEntry | null;
  onPick: (item: RecentWorkdir) => void;
  onPickDir: (dir: string) => void;
}) {
  const dirsAvailable = serverDirs !== null && serverOnline;
  return (
    <div className={styles.completion} role="listbox">
      <div className={`${styles.completionScroll} overlay-scroll`} style={{ maxHeight: MENU_PANEL_MAX_HEIGHT }}>
        {(recents.length > 0 || !dirsAvailable) && (
          <div className={styles.completionGroupHead}>RECENT · local · pinned</div>
        )}
        {recents.map((item, index) => (
          <button
            key={`${item.serverId}:${item.workdir}`}
            type="button"
            role="option"
            aria-selected={index === 0}
            className={`${styles.completionRow} ${index === 0 ? styles.active : ""}`}
            onClick={() => onPick(item)}
          >
            <Icon name="folder" size={13} className={styles.folderIcon} />
            {item.workdir}
            <span className={styles.serverTag}>{serverById(item.serverId)?.name.toLowerCase() ?? item.serverId}</span>
          </button>
        ))}
        {dirsAvailable && serverDirs.length > 0 && (
          <>
            <div className={styles.completionGroupHead}>SERVER DIRS · dirs only</div>
            {serverDirs.map((dir, index) => (
              <button
                key={dir}
                type="button"
                role="option"
                aria-selected={recents.length === 0 && index === 0}
                className={`${styles.completionRow} ${recents.length === 0 && index === 0 ? styles.active : ""}`}
                onClick={() => onPickDir(dir)}
              >
                <Icon name="folder" size={13} className={styles.folderIcon} />
                {dir}
                <span className={styles.serverTag}>dir</span>
              </button>
            ))}
          </>
        )}
      </div>
      <div className={styles.completionNote}>
        {browseMode
          ? `${recents.length} local recents${dirsAvailable ? ` · ${serverDirs.length} server dirs` : ""}`
          : completionNote(activeCount, dirsAvailable)}
      </div>
    </div>
  );
}

/** OPEN HISTORY 页签：服务端搜索 + 会话行（行尾 ✕ 物理删除；数据由父组件拉好传进来）。 */
function HistoryTab({
  sessions,
  total,
  searching,
  allOpen,
  online,
  deleting,
  search,
  onSearchChange,
  selectedSessionId,
  onSelectSession,
  onOpen,
  onDelete,
}: {
  sessions: SessionItem[];
  /** 服务端命中总数（列表只展示最多 HISTORY_LIMIT 条；fixture 态为 null 不展示）。 */
  total: number | null;
  searching: boolean;
  /** 服务端有会话但全在已打开清单（行被过滤空）：空态说明「已全部打开」。 */
  allOpen: boolean;
  online: boolean;
  /** 正在删除的 session_id（行内 ✕ 转删除中态）。 */
  deleting: string | null;
  search: string;
  onSearchChange: (value: string) => void;
  selectedSessionId: string | null;
  onSelectSession: (sid: string) => void;
  onOpen: (sid: string) => void;
  onDelete: (sid: string) => void;
}) {
  return (
    <>
      <div className={styles.searchField}>
        <Icon name="search" size={13} className={styles.searchIcon} />
        <input
          className={styles.searchInput}
          value={search}
          placeholder="Search title / session_id…"
          aria-label="Search sessions"
          onChange={(event) => onSearchChange(event.target.value)}
        />
      </div>
      <div className={styles.historyRows}>
        {sessions.map((session) => (
          <div
            key={session.session_id}
            role="button"
            tabIndex={0}
            className={`${styles.historyRow} ${selectedSessionId === session.session_id ? styles.selected : ""}`}
            onClick={() => onSelectSession(session.session_id)}
            onDoubleClick={() => onOpen(session.session_id)}
          >
            <span className={styles.sessionTitle}>{session.title}</span>
            <span className={styles.sessionTime}>{formatSessionTime(session.updated_at)}</span>
            <button
              type="button"
              className={styles.historyDelete}
              aria-label={`Delete session ${session.title}`}
              disabled={deleting !== null}
              onClick={(event) => {
                // 行本身有点选动作：删除点击不冒泡成“选中该行”
                event.stopPropagation();
                onDelete(session.session_id);
              }}
            >
              <Icon name="x" size={11} />
            </button>
          </div>
        ))}
        {sessions.length === 0 && (
          <div className={styles.historyNote}>
            {online ? (searching ? "no matches" : allOpen ? "all sessions are open" : "no sessions") : "offline = unavailable"}
          </div>
        )}
      </div>
      <div className={styles.historyNote}>
        {online
          ? searching
            ? `${total ?? sessions.length} match${(total ?? sessions.length) === 1 ? "" : "es"} · search runs on the server`
            : `latest ${sessions.length}${total !== null ? ` of ${total}` : ""} sessions · search the server for more`
          : "offline = unavailable"}
      </div>
    </>
  );
}
