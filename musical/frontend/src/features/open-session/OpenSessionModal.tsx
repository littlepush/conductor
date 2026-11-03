import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router";

import { Button } from "../../components/Button";
import { Chip } from "../../components/Chip";
import { Icon } from "../../components/icons";
import { Modal } from "../../components/Modal";
import { Tabs } from "../../components/Tabs";
import type { FixtureHealth } from "../../features/settings/hooks";
import { useServersHealth } from "../../features/settings/hooks";
import { listSessions } from "../../lib/api/sessions";
import { listServerDirectories } from "../../lib/api/fs";
import type { ServerEntry, SessionItem } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { formatSessionTime } from "../../lib/format";
import { queryKeys } from "../../lib/query";
import { loadRecentWorkdirs, touchRecentWorkdir, type RecentWorkdir } from "../../lib/storage/recentWorkdirs";
import { DRAFT_KEY_BLANK, useDraftStore } from "../../stores/draft";
import { useServersStore } from "../../stores/servers";
import { useOpenSessionStore } from "../../stores/openSession";
import { MENU_PANEL_MAX_HEIGHT } from "../../components/menuPanel";
import { completionNote, filterRecents, joinDirPath, lastSegmentOf, parentDirectoryOf } from "./match";
import styles from "./OpenSessionModal.module.css";

// S1 打开会话弹窗（designs/web/screens/S1 / S1.1 / S1.2 定稿；navigation.md「S1 打开会话弹窗」）：
// - NEW BLANK：server chips（offline 不可选）+ workdir 输入（S1.2 边输边出补全浮层，
//   来源 = 本地最近记录；BROWSE 按 §4.6 降级为同一浮层的全量列表）+ RECENT 行
//   （点选同时设定 server + workdir）；OPEN BLANK SESSION ⏎ 进 S2.4 草稿态，不建会话；
// - OPEN HISTORY：server chips 单服务器聚焦过滤 + 搜索 + GET /api/sessions 列表，
//   OPEN SELECTED ⏎ 跳 #/session/:sid?server=<serverId>（server 参数路由改造在 U5，
//   本期只生成定稿格式的 URL）。
// 入口：S2 侧栏 NEW SESSION（U5）；本期 AppShell 占位顶栏有临时 NEW SESSION 按钮。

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

  const fx = useFixture<OpenSessionFixture>();
  const fixtureData = fx.kind === "on" ? (fx.data.openSession ?? null) : null;
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;
  const health = useServersHealth(servers, fixtureHealth);

  // ---- 表单状态（关掉弹窗再开 = 重置） ----
  const [serverId, setServerId] = useState<string | null>(null);
  const [workdir, setWorkdir] = useState("");
  const [browseOpen, setBrowseOpen] = useState(false);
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

  // ⏎ = 主动作（设计稿按钮上的 ↵）；历史页签按定稿图常显可用态：
  // 无显式选择时打开列表第一条（最近更新），有选择开所选。
  const handleEnter = () => {
    if (tab === "blank") {
      openBlank();
      return;
    }
    if (!selectedServer) return;
    const target = selectedSessionId ?? filteredSessions[0]?.session_id ?? null;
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
    browseOpen || matches.length > 0 || (serverDirs !== null && serverDirs.length > 0);

  const blankDisabled = !selectedServer || !workdir.trim();
  const fixtureFocus = fixtureData?.tab === "blank";

  // 历史页签的会话列表（数据源：选中服务器的 GET /api/sessions；fixture 态用固定数据）
  const historyServer = tab === "history" ? selectedServer : null;
  const historyOnline = historyServer ? serverOnline(historyServer.id) : false;
  const fixtureSessions = fixtureData?.sessionsByServer ?? null;
  const historyQuery = useQuery({
    queryKey: queryKeys.sessions(historyServer?.id ?? ""),
    enabled: historyServer !== null && historyOnline && fixtureSessions === null,
    staleTime: 15_000,
    queryFn: () => listSessions(historyServer as ServerEntry),
  });
  const historySessions = useMemo((): SessionItem[] => {
    if (fixtureSessions && historyServer) {
      return fixtureSessions[historyServer.id] ?? [];
    }
    return historyQuery.data?.items ?? [];
  }, [fixtureSessions, historyServer, historyQuery.data]);
  // 过滤是廉价的数组扫描，不做手动 memo（React Compiler 对此处的手动 memo 无法保留）
  const searchQuery = search.trim().toLowerCase();
  const filteredSessions = searchQuery
    ? historySessions.filter(
        (item) => item.title.toLowerCase().includes(searchQuery) || item.session_id.toLowerCase().includes(searchQuery),
      )
    : historySessions;

  return (
    <Modal
      open={open}
      onClose={closeModal}
      title="OPEN SESSION"
      hint="esc"
      className={styles.modal}
      footClassName={styles.foot}
      footer={
        tab === "blank" ? (
          <Button block className={styles.primaryAction} disabled={blankDisabled} onClick={openBlank}>
            OPEN BLANK SESSION ↵
          </Button>
        ) : (
          <Button
            block
            className={styles.primaryAction}
            disabled={filteredSessions.length === 0}
            onClick={() => {
              if (!selectedServer) return;
              const target = selectedSessionId ?? filteredSessions[0]?.session_id;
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

        {/* 走查批 G9 统一框架：SERVER / WORKDIR 字段行两个页签共用，
            切换页签只有内容区不同，不再有布局跳变 */}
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

        {/* WORKDIR 字段：两页签共用（G9 统一框架），补全浮层挂在字段下方 */}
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
              }}
              onFocus={() => setBrowseOpen(false)}
            />
            <button
              type="button"
              className={styles.browseButton}
              onClick={() => setBrowseOpen((current) => !current)}
            >
              BROWSE
            </button>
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
              onPickDir={(dir) => {
                setWorkdir(dir);
                setBrowseOpen(false);
              }}
            />
          )}
        </div>

        {tab === "blank" ? (
          <>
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
        ) : (
          <HistoryTab
            sessions={filteredSessions}
            online={selectedServer ? serverOnline(selectedServer.id) : false}
            search={search}
            onSearchChange={setSearch}
            selectedSessionId={selectedSessionId}
            onSelectSession={setSelectedSessionId}
            onOpen={(sid) => selectedServer && openSelected(sid, selectedServer)}
          />
        )}
      </div>
    </Modal>
  );
}

/** S1.2 补全浮层（走查批 G8 定稿）：绝对定位在 workdir 输入下方，不挤压布局。
 *  两组候选：RECENT · local（置顶）+ SERVER DIRS（接口可用时）。 */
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

/** OPEN HISTORY 页签：搜索 + 会话行（数据由父组件拉好传进来）。 */
function HistoryTab({
  sessions,
  online,
  search,
  onSearchChange,
  selectedSessionId,
  onSelectSession,
  onOpen,
}: {
  sessions: SessionItem[];
  online: boolean;
  search: string;
  onSearchChange: (value: string) => void;
  selectedSessionId: string | null;
  onSelectSession: (sid: string) => void;
  onOpen: (sid: string) => void;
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
          <button
            key={session.session_id}
            type="button"
            className={`${styles.historyRow} ${selectedSessionId === session.session_id ? styles.selected : ""}`}
            onClick={() => onSelectSession(session.session_id)}
            onDoubleClick={() => onOpen(session.session_id)}
          >
            <span className={styles.sessionTitle}>{session.title}</span>
            <span className={styles.sessionTime}>{formatSessionTime(session.updated_at)}</span>
          </button>
        ))}
        {sessions.length === 0 && (
          <div className={styles.historyNote}>{online ? "no sessions" : "offline = unavailable"}</div>
        )}
      </div>
      <div className={styles.historyNote}>all sessions on the selected server · offline = unavailable</div>
    </>
  );
}
