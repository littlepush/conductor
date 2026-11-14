import { useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useQueries, useQueryClient } from "@tanstack/react-query";

import { Icon } from "../../components/icons";
import { LogoMark17 } from "../../components/logo/LogoMark17";
import { sessionDot, sessionMetaFirstLabel } from "../../features/console/sessionStatus";
import { useServerStatus, type ServerStatus } from "../../features/settings/hooks";
import type { ConsoleFixture } from "../../features/console/consoleFixture";
import { formatRelativeDay, workdirName } from "../../lib/format";
import { useFixture } from "../../lib/fixture";
import { listSessions } from "../../lib/api/sessions";
import type { ServerEntry, SessionItem } from "../../lib/api/types";
import { queryKeys } from "../../lib/query";
import { useServersStore } from "../../stores/servers";
import { useOpenedSessionsStore } from "../../stores/openedSessions";
import { useOpenSessionStore } from "../../stores/openSession";
import { applySkin, SKINS, useUiStore } from "../../stores/ui";

import styles from "./MobileHomePage.module.css";

// /m/home 会话列表页（mobile 方案 M1，定稿图 M2.14 / M2.14.1）。
// - 数据源同 web：每台服务器 GET /api/sessions（15s 轮询）+ useServerStatus
//   综合状态聚合在线徽章（按状态分组计数，2026-11-07 重设计）；
//   与 web 侧栏的差别：HOME 列全部会话（侧栏只列已打开），
//   HOME 是启动容器（M2.7 抽屉注记）；
// - 在途条目带状态行（RUNNING / WAITING HUMAN / FAILED），占三行高；
//   已打开的最新会话条目选中态（accent-soft 底 + 左缘 3px）；
// - 条目点击 → /m/console/:sid（M2 阶段实装执行台，先挂占位路由）；
// - 顶栏调色板 = 皮肤下拉（存 conductor.skin，同 web）；
//   ⚙ → /m/settings（M5 阶段实装）；>_ 终端 M4 阶段接入面板。
//
// fixture 态（m-home）：像素对比的确定性数据，一个请求都不发。

/** 在途状态行文案（只在 active_turn 在途时显示，占三行高；终态靠圆点表达）。
 *  wait = 等待人工，文字左侧带呼吸圆环（2026-11-07 与 web 会话头同款）。 */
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

/** 组头圆点只表达服务器综合状态（online 绿 / reconnecting 黄 / offline 红），
    不聚合组内条目的失败态——条目失败由各自圆点表达 */
function groupDotColor(state: ServerStatus["kind"]): string {
  if (state === "reconnecting") {
    return "var(--warn)";
  }
  return state === "online" ? "var(--ok)" : "var(--err)";
}

export function MobileHomePage() {
  const navigate = useNavigate();
  const servers = useServersStore((s) => s.servers);
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [skinOpen, setSkinOpen] = useState(false);
  const skinAnchorRef = useRef<HTMLDivElement>(null);

  const fx = useFixture<ConsoleFixture>("m-home");
  const fixtureSessions = fx.kind === "on" ? (fx.data.sessionsByServer ?? null) : null;
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;
  const status = useServerStatus(servers, fixtureHealth);

  const sessionsQueries = useQueries({
    queries: servers.map((server) => ({
      queryKey: queryKeys.sessions(server.id),
      enabled: fixtureSessions === null,
      retry: 0,
      refetchInterval: 15_000,
      queryFn: () => listSessions(server),
    })),
  });

  const groups = useMemo(() => {
    return servers.map((server, index) => {
      const state = status[index]?.kind ?? "offline";
      const items = (fixtureSessions?.[server.id] ?? sessionsQueries[index]?.data?.items ?? [])
        .slice()
        .sort((a, b) => (a.updated_at < b.updated_at ? 1 : -1));
      const filtered = search
        ? items.filter((item) => {
            const hay = `${item.title} ${item.default_provider ?? ""} ${item.default_workdir ?? ""}`.toLowerCase();
            return hay.includes(search.toLowerCase());
          })
        : items;
      return { server, state, items: filtered, total: items.length };
    });
  }, [servers, status, fixtureSessions, sessionsQueries, search]);

  // 顶栏徽章：按状态分组计数（2026-11-07 定稿，与 web TopBar 同口径）——
  // 每段「<数量> <STATE>」，零计数不显示，无圆点、无总数分母
  const badgeSegments = (
    [
      { kind: "online", label: "ONLINE" },
      { kind: "reconnecting", label: "RECONNECTING" },
      { kind: "offline", label: "OFFLINE" },
    ] as Array<{ kind: ServerStatus["kind"]; label: string }>
  )
    .map((segment) => ({
      ...segment,
      count: groups.filter((group) => group.state === segment.kind).length,
    }))
    .filter((segment) => segment.count > 0);
  const totalSessions = groups.reduce((sum, g) => sum + g.total, 0);
  const isEmpty = fixtureSessions !== null ? totalSessions === 0 : groups.every((g) => g.items.length === 0);
  // 选中态 = 最近打开的会话（openedSessions 表头，设计稿 M2.14 的 dev-pipeline 条目）
  const openedItems = useOpenedSessionsStore((s) => s.items);
  const activeSid = openedItems.length > 0 ? openedItems[0].sid : null;

  const refresh = () => {
    for (const server of servers) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.sessions(server.id) });
    }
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
        {/* 按状态分组计数（2026-11-07 定稿）：如 2 ONLINE, 1 OFFLINE，无圆点 */}
        <span className={styles.onlineBadge}>
          {badgeSegments.map((segment, index) => (
            <span
              key={segment.kind}
              className={
                segment.kind === "online"
                  ? styles.segOnline
                  : segment.kind === "reconnecting"
                    ? styles.segReconnecting
                    : styles.segOffline
              }
            >
              {index > 0 ? ", " : ""}
              {segment.count} {segment.label}
            </span>
          ))}
        </span>
        <div className={styles.skinMenuAnchor} ref={skinAnchorRef}>
          <button type="button" className={styles.iconBtn} aria-label="skin" onClick={() => setSkinOpen((v) => !v)}>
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
        <button
          type="button"
          className={styles.newBtn}
          onClick={() => useOpenSessionStore.getState().openModal("blank")}
        >
          <Icon name="plus" size={11} />
          NEW SESSION
        </button>
      </div>

      {isEmpty ? (
        <div className={styles.empty}>
          <Icon name="activity" size={40} />
          <span className={styles.emptyTitle}>NO SESSIONS</span>
          <span className={styles.emptyDesc}>
            {"No sessions yet"}
            <br />
            {"Create a blank session to get started"}
          </span>
        </div>
      ) : (
        <div className={`${styles.list} overlay-scroll`}>
          {groups.map((group) => (
            <GroupBlock key={group.server.id} group={group} activeSid={activeSid} />
          ))}
        </div>
      )}
    </div>
  );
}

function GroupBlock({
  group,
  activeSid,
}: {
  group: { server: ServerEntry; state: ServerStatus["kind"]; items: SessionItem[]; total: number };
  activeSid: string | null;
}) {
  if (group.items.length === 0 && group.total === 0) {
    return null;
  }
  const listable = group.state !== "offline";
  return (
    <section>
      <div className={listable ? styles.groupHead : `${styles.groupHead} ${styles.groupHeadOffline}`}>
        <span className={styles.dot} style={{ background: groupDotColor(group.state) }} />
        {group.server.name}
        <span className={styles.count}>· {group.total}</span>
        {group.state === "reconnecting" ? <span className={styles.count}>reconnecting</span> : null}
        {group.state === "offline" ? <span className={styles.count}>offline</span> : null}
        <span className={styles.caret}>▾</span>
      </div>
      {/* offline 组收起（设计稿 M2.14：gpu-01 · 1 offline 只渲染组头）；
          reconnecting 服务端可达，会话列表照常展开 */}
      {listable
        ? group.items.map((item) => (
            <HomeSessionRow
              key={item.session_id}
              item={item}
              active={item.session_id === activeSid}
              serverId={group.server.id}
            />
          ))
        : null}
    </section>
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
    // 首段文案口径见 sessionMetaFirstLabel（模板会话回退首个模板名，Issue #115）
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
        // 登记「已打开」并进执行台（清单跟服务端走，同 web 口径）
        useOpenedSessionsStore.getState().register(serverId, item.session_id);
        navigate(`/m/console/${encodeURIComponent(item.session_id)}?server=${serverId}`);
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

/** 皮肤下拉：三项内置皮肤（同 web TopBar 语义，存 conductor.skin） */
function SkinMenu({ onClose }: { onClose: () => void }) {
  const skin = useUiStore((s) => s.skin);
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
