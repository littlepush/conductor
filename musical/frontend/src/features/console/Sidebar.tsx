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

// S2 侧栏（navigation.md「S2 侧栏」，走查批 G3 数据源改版）：
// - 只列「已打开的会话」（openedSessions store，清单跟服务端走 api.md §4.6，
//   刷新 / 换电脑不丢）；
//   服务端全部会话的浏览与打开入口 = S1 弹窗 OPEN HISTORY 页签；
// - × = 从已打开列表移除（closeInstance：清草稿 + 卸载实例 + 移出清单，
//   服务端会话保留）；SESSIONS 计数 = 已打开数（空白草稿条目不计数）；
// - 空清单态：S2.9 定稿（NO OPEN SESSIONS + 说明文）；
// - 条目元数据（标题 / 服务商 / workdir / 状态点）：真实态取服务器会话查询缓存
//   （重命名后随失效刷新；离线服务器保留最近成功数据，条目置灰）——查询在这
//   只当元数据源，不再驱动列表；fixture 态直接把 sessionsByServer 当已打开
//   清单（像素对比的确定性状态）；
// - 状态点的未读蓝点（2026-11-06 用户需求）：turn 在后台收工但没看过时，
//   绿点换蓝点。已读差分在 stores/unreadSessions.ts，元数据快照 + 路由变化
//   时调用 sync 重算；映射规则见 sessionStatus.ts（只覆盖绿色收工态）；
// - NEW SESSION：弹 S1 打开会话弹窗；空白草稿条目逻辑不变；
// - × 关闭页签是纯浏览器侧动作：× 走统一关闭函数 closeInstance（D1 页签式语义）。
//
// 服务端会话列表查询保留为元数据源：每台服务器一个查询；轮询兜底（WS 帧失效
// 在会话页通道里触发）。fixture 态一个请求都不发。

/** 从当前 URL 取打开的会话标识（侧栏与会话页共用同一 hash 路由）。 */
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
  /** 收起 / 展开按钮点击后回调（外壳用：抑制悬停浮出计时，指针还在栏上时
      不能刚收起又在原地浮回来，2026-11-04 用户反馈） */
  onAfterToggleCollapse?: () => void;
}) {
  const servers = useServersStore((s) => s.servers);
  const activeServerId = useServersStore((s) => s.activeServerId);
  const sidebarCollapsed = usePanelsStore((s) => selectPanels(s, activeServerId).sidebarCollapsed);
  // 悬停浮出用：外壳想看展开形态的内容，但持久化状态仍是收起（浮出只是
  // 临场查看 / 切换会话，不挤压消息区——收起态是外壳的 absolute 覆盖层，
  // 见 ConsoleShell 的 sidebarRail）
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

  // 走查批 G3：已打开清单（持久化）；fixture 态用固定数据充当已打开集合。
  // 顺序口径差异：真实清单展示顺序 = 最后输入时间倒排（itemsOf 里
  // sortByLastInputDesc，2026-11-06 用户反馈定稿，取代 2026-11-04 打开时间
  // 倒排口径——只有新输入把会话排到最前，turn 结束与切换都不改变位置；
  // openedSessions store 本身仍按 openedAt 倒排存登记顺序）；fixture 保持
  // 定稿图数组顺序不动（不参与排序）——像素基线的侧栏顺序以定稿图为准，
  // 真实排序改版不回流的定稿待改稿后重导出。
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

  // 元数据源：每台服务器一个会话查询（标题 / 服务商 / workdir / 状态点 / 时间）；
  // 打开清单变化不再触发列表重查——这里只服务已打开条目的展示刷新。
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

  // 未读差分（stores/unreadSessions.ts，2026-11-06 用户需求）：turn 在后台收工
  // 但没看过时圆点给蓝点。当前路由所指的会话恒为已读（键的拼法与条目 isOpen
  // 的判断一致，serverId 缺省回退 activeServerId）；其余会话元数据的
  // updated_at 变了即未读。sessionsByServer 每次渲染都是新引用、effect 会常
  // 跑，sync 内部做了浅比较，内容没变不触发更新，不会形成渲染循环。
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

  // search：点图标就地变输入框（设计稿只给了图标，没有独立搜索区，这是最小落地形态）
  const [searchOpen, setSearchOpen] = useState(false);
  const [search, setSearch] = useState("");
  const searchQuery = search.trim().toLowerCase();

  // 分组展开状态：在线默认展开、离线默认收起（S2.4 定稿图形态）；用户操作记忆在组件内
  const [expandOverride, setExpandOverride] = useState<Record<string, boolean>>({});
  const isExpanded = (index: number) => {
    const server = servers[index];
    const online = health[index]?.kind === "ok";
    return expandOverride[server.id] ?? online;
  };

  const closeTab = (serverId: string, sid: string | null) => {
    if (sid) {
      // 走查批 G3：× = 从已打开列表移除 + 关闭动作层（清草稿 + 抽屉归属清理 +
      // 卸载实例）；关当前 → 切最近使用的剩余实例，无则空白草稿页（D1）。
      // 服务端会话保留，删除走会话头 ⋯ 菜单（U6）。
      closeInstance({ serverId, sessionId: sid }, currentInstanceFromLocation(location), navigate);
    } else {
      updateDraft(DRAFT_KEY_BLANK, { text: "", attachments: [], workdir: "", provider: null, agent: null, thoughtLevel: null, template: null });
      if (location.pathname === "/") {
        navigate("/");
      }
    }
  };

  // 展开态分组渲染用的条目模型：已打开清单 × 元数据（元数据缺失给占位，
  // 离线 / 尚未拉到数据时标题退回 sid 短格式）。展示顺序 = 最后输入时间倒排
  // （sortByLastInputDesc，2026-11-06 定稿；排序键 last_turn_created_at，
  // turn 结束不刷新它，所以 turn 结束不改变位置）；fixture 态保持定稿图
  // 数组顺序（见上方 opened 注释，像素基线不回流）。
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

  // 空清单态（S2.9 定稿）：没有任何已打开会话、草稿也没有内容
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
                    // 未读判定要有元数据才能差分（没拉到时不误标）；映射规则见 sessionDot
                    const unread =
                      meta !== null &&
                      isUnread(seenAt, unreadItemKey(server.id, entry.sid), meta.updated_at);
                    return (
                      <SessionItem
                        key={entry.sid}
                        dot={sessionDot(meta, false, unread)}
                        title={meta?.title || entry.sid}
                        // 首段文案口径见 sessionMetaFirstLabel（模板会话回退首个模板名，Issue #115）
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
