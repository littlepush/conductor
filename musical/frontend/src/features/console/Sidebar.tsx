import { useMemo, useState } from "react";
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
import { useServersStore } from "../../stores/servers";
import { usePanelsStore, selectPanels } from "../../stores/panels";
import { useSessionInstancesStore } from "../../stores/sessionInstances";
import type { ConsoleFixture } from "./consoleFixture";
import { SessionItem } from "./SessionItem";
import { sessionDot } from "./sessionStatus";
import { useOpenSessionStore } from "../../stores/openSession";
import styles from "./Sidebar.module.css";

// S2 侧栏（navigation.md「S2 侧栏」）：
// - SESSIONS 头：全部服务器会话总数 + search 过滤（点图标就地变输入框）+ « 收起；
// - NEW SESSION：弹 S1 打开会话弹窗；
// - 服务器分组树：在线分组默认展开、离线分组默认收起（展开可见置灰的最近缓存条目，
//   分组本身不自动隐藏，§4.4 离线回退规则）；
// - 空白草稿条目：有草稿内容时挂在当前服务器分组顶部（"(blank draft)" 斜体）；
// - 会话列表刷新：WS 帧触发失效（打开会话的数据通道，见 SessionConsolePage）
//   + 15s 轮询兜底，数据全部走 TanStack Query 缓存（离线服务器保留最近成功数据）。
//
// × 关闭页签是纯浏览器侧动作（navigation.md）：清掉该页签的草稿；
// 关的是当前打开的会话时同时退回空白草稿页。服务端会话保留，删除走会话头 ⋯ 菜单（U6）。

/** 从当前 URL 取打开的会话标识（侧栏与会话页共用同一 hash 路由）。 */
function useOpenSessionRef(): { sid: string | null; serverId: string | null } {
  const location = useLocation();
  const match = /^\/session\/([^/]+)$/.exec(location.pathname);
  const serverId = new URLSearchParams(location.search).get("server");
  return { sid: match ? decodeURIComponent(match[1]) : null, serverId };
}

export function Sidebar() {
  const servers = useServersStore((s) => s.servers);
  const activeServerId = useServersStore((s) => s.activeServerId);
  const sidebarCollapsed = usePanelsStore((s) => selectPanels(s, activeServerId).sidebarCollapsed);
  const toggleSidebar = usePanelsStore((s) => s.toggleSidebar);
  const openModal = useOpenSessionStore((s) => s.openModal);
  const navigate = useNavigate();
  const location = useLocation();
  const openRef = useOpenSessionRef();

  const draft = useDraftStore((s) => s.drafts[DRAFT_KEY_BLANK]) ?? EMPTY_DRAFT;
  const updateDraft = useDraftStore((s) => s.updateDraft);
  const clearDraft = useDraftStore((s) => s.clearDraft);

  const fx = useFixture<ConsoleFixture>();
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;
  const fixtureSessions = fx.kind === "on" ? (fx.data.sessionsByServer ?? null) : null;
  const health = useServersHealth(servers, fixtureHealth);

  // 会话列表：每台服务器一个查询；轮询兜底（WS 帧失效在会话页通道里触发）。
  // fixture 态用固定数据，一个请求都不发。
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

  const totalSessions = servers.reduce((sum, server) => sum + (sessionsByServer[server.id]?.length ?? 0), 0);

  // search：点图标就地变输入框（设计稿只给了图标，没有独立搜索区，这是最小落地形态）
  const [searchOpen, setSearchOpen] = useState(false);
  const [search, setSearch] = useState("");
  const searchQuery = search.trim().toLowerCase();
  const matchesSearch = (item: SessionItemData) =>
    !searchQuery ||
    item.title.toLowerCase().includes(searchQuery) ||
    item.session_id.toLowerCase().includes(searchQuery);

  // 分组展开状态：在线默认展开、离线默认收起（S2.4 定稿图形态）；用户操作记忆在组件内
  const [expandOverride, setExpandOverride] = useState<Record<string, boolean>>({});
  const isExpanded = (index: number) => {
    const server = servers[index];
    const online = health[index]?.kind === "ok";
    return expandOverride[server.id] ?? online;
  };

  const closeTab = (_serverId: string, sid: string | null) => {
    if (sid) {
      clearDraft(sid);
      // 页签 × = 立即卸载该会话页实例（它卸载时的 cleanup 会关 WS 通道并清时间线数据）
      useSessionInstancesStore.getState().evict({ serverId: _serverId, sessionId: sid });
    } else {
      updateDraft(DRAFT_KEY_BLANK, { text: "", attachments: [], workdir: "", provider: null, agent: null, thoughtLevel: null, template: null });
    }
    if (openRef.sid === sid || (sid === null && location.pathname === "/")) {
      navigate("/");
    }
  };

  if (sidebarCollapsed) {
    return (
      <div className={styles.rail} data-layout="sidebar-rail">
        <div className={styles.railHead}>
          <IconButton
            icon="chevrons-right"
            size={14}
            label="Expand sidebar"
            onClick={() => activeServerId && toggleSidebar(activeServerId)}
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
            const count = sessionsByServer[server.id]?.length ?? 0;
            return (
              <span
                key={server.id}
                className={`${styles.railGroup} ${online ? "" : styles.railGroupOffline}`}
                title={`${server.name} · ${count} sessions`}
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
    serverId === activeServerId &&
    (draft.workdir.trim() !== "" || draft.text.trim() !== "" || draft.attachments.length > 0);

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
              <span className={styles.sessionsCount}>{totalSessions}</span>
            </div>
            <div className={styles.headActions}>
              <IconButton icon="search" size={14} label="Filter sessions" onClick={() => setSearchOpen(true)} />
              <IconButton
                icon="chevrons-left"
                size={14}
                label="Collapse sidebar"
                onClick={() => activeServerId && toggleSidebar(activeServerId)}
              />
            </div>
          </>
        )}
      </div>

      <button type="button" className={styles.newSession} onClick={() => openModal()}>
        <Icon name="plus" size={12} />
        NEW SESSION
      </button>

      <div className={`${styles.groups} overlay-scroll`}>
        {servers.map((server, index) => {
          const state = health[index];
          const online = state?.kind === "ok";
          const expanded = isExpanded(index);
          const items = (sessionsByServer[server.id] ?? []).filter(matchesSearch);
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
                {items.map((item) => {
                  const isOpen =
                    openRef.sid === item.session_id &&
                    (openRef.serverId ?? activeServerId) === server.id;
                  return (
                    <SessionItem
                      key={item.session_id}
                      dot={sessionDot(item, false)}
                      title={item.title || "(untitled)"}
                      provider={item.default_provider ?? "—"}
                      workdir={item.default_workdir ?? ""}
                      updatedAt={item.updated_at}
                      selected={isOpen}
                      offline={!online}
                      onClick={() => navigate(`/session/${encodeURIComponent(item.session_id)}?server=${server.id}`)}
                      onClose={() => closeTab(server.id, item.session_id)}
                    />
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
