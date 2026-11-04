import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router";

import { Icon } from "../../components/icons";
import { SessionConsolePage } from "../../pages/SessionConsolePage";
import { IconButton } from "../../components/IconButton";
import { ToastViewport } from "../../components/Toast";
import { useServersStore, selectActiveServer } from "../../stores/servers";
import { usePanelsStore, selectPanels } from "../../stores/panels";
import { useUiStore } from "../../stores/ui";
import { useFixture } from "../../lib/fixture";
import { FileViewerDrawer } from "../file-viewer/FileViewerDrawer";
import { Inspector } from "./Inspector";
import { Sidebar } from "./Sidebar";
import { TopBar } from "./TopBar";
import { TerminalDock } from "../terminal-dock/TerminalDock";
import { sessionFileRows } from "./timeline/model";
import { useTimelineStore } from "./timeline/store";
import type { ConsoleFixture } from "./consoleFixture";
import styles from "./ConsoleShell.module.css";

// S2 任务执行台外壳：顶栏 + 侧栏 + 中列（会话页 / 空白草稿页）+ 右栏 inspector。
// 四布局状态 A/B/C/D（design-spec §二）：A 默认（264 + 内容 + 296）、B 侧栏收起
//（52 窄栏）、C 双栏收起、D 超宽屏内容 800 居中（D 不是开关状态：内容列恒定
// max 800 居中，超宽时 chrome 全宽自然成立）。
// 侧栏折叠按服务器记忆（§3.3-③，panels store）；右栏折叠是全局唯一偏好
//（ui store 持久化，2026-11-04 用户反馈：按会话实例记忆时收起会被各种导航
// 情况自动弹回展开）。
// 收起态悬停浮出（2026-11-04 用户反馈）：鼠标停在窄栏 / 窄轨上 1.5 秒后，
// 完整面板以浮层滑出（z-index 高于内容区，原尺寸、不挤压消息列），移开即
// 收回——收起只是给内容区让宽度，切会话 / 看 turn info 不必先手动展开。

/** 悬停浮出：进入 0.5s 后 revealed=true，移开立即收回（卸载时清计时器）。
    mousemove 也参与启动：点 « 收起后指针往往静止停在轨内，元素挂载在静止
    指针下不触发 mouseenter，轨内移动也不算「再进入」——没有 move 兜底，
    这种场景浮出永远不触发（2026-11-04 浏览器走查实测）。

    suppress（2026-11-04 用户反馈）：点击收起 / 展开按钮后调用——指针此刻还
    停在轨内，立即开始计时会让面板「刚收起又在原地浮回来」；抑制后必须先
    移开（onMouseLeave 解除），再进入才重新计时。 */
// 延迟 0.5s：初版 1.5s 实测太慢（2026-11-05 用户反馈），0.5s 左右手感合适
function useHoverReveal(delayMs = 500): {
  revealed: boolean;
  suppress: () => void;
  bind: { onMouseEnter: () => void; onMouseMove: () => void; onMouseLeave: () => void };
} {
  const [revealed, setRevealed] = useState(false);
  const timerRef = useRef<number | null>(null);
  const suppressedRef = useRef(false);
  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);
  const clearTimer = () => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  };
  const start = () => {
    if (suppressedRef.current || timerRef.current !== null) {
      return;
    }
    timerRef.current = window.setTimeout(() => {
      timerRef.current = null;
      setRevealed(true);
    }, delayMs);
  };
  return {
    revealed,
    suppress: () => {
      clearTimer();
      suppressedRef.current = true;
      setRevealed(false);
    },
    bind: {
      onMouseEnter: start,
      onMouseMove: start,
      onMouseLeave: () => {
        clearTimer();
        suppressedRef.current = false;
        setRevealed(false);
      },
    },
  };
}

/**
 * 右栏收起窄轨（Issue #26 定稿，与左栏窄轨对称语言）：48 宽（同左栏窄轨），
 * 顶部 48 行头居中 « 展开图标，紧跟行头下方两组「图标 + 计数」
 * （activity = turn 数 / file-text = FILES 变更数，行头下 20 起排、间距 14）。
 * 展开时渲染 Inspector。主列 flex 自适应，内容列随轨宽自动重新居中。
 * 导出仅供单元测试（ConsoleShell.test.tsx），应用内只由本模块渲染。
 */
export function InspectorSlot() {
  const activeServerId = useServersStore((s) => s.activeServerId);
  const location = useLocation();
  const match = /^\/session\/([^/]+)$/.exec(location.pathname);
  const sid = match ? decodeURIComponent(match[1]) : null;
  const serverId = new URLSearchParams(location.search).get("server") ?? activeServerId;
  // 折叠是全局唯一偏好（ui store 持久化）：只有手动点击收展按钮才改变，
  // 切换会话 / 新建会话 / 实例清理 / 刷新都保持不变
  const collapsed = useUiStore((s) => s.inspectorCollapsed);
  const setInspectorCollapsed = useUiStore((s) => s.setInspectorCollapsed);
  const timeline = useTimelineStore((s) =>
    sid && serverId ? s.sessions[`${serverId}/${sid}`] : undefined,
  );
  const turnCount = timeline?.order.length ?? 0;
  const fileCount = timeline ? sessionFileRows(timeline).length : 0;
  const hover = useHoverReveal();

  if (collapsed) {
    return (
      <>
        {/* 窄轨占位：窄轨本体是 absolute 覆盖层（悬停原地展宽，不挤压内容列），
            占位撑住 flex 行的 48px，视觉与窄轨一致（同背景同边线） */}
        <div className={styles.inspectorSlot} aria-hidden />
        {/* 收起后的窄轨本体就是唯一的右栏元素（不再是「窄轨 + 另挂一份
            Inspector 浮层」双实例，2026-11-04 用户反馈）：absolute 覆盖层 +
            高 z-index，悬停 0.5s 原地把宽度 48 展到 296，Inspector 在同一容器
            内出现，点击全部可用；移开收回（容器 onMouseLeave），点击不收回。
            点 « 展开按钮收起 / 展开时 suppress：指针还在轨上，不立即重新计时。
            展开态 Inspector 内的 Collapse panel 同样 suppress（onAfterCollapse）：
            收起后窄轨挂在静止指针下，Chromium 补发 mouseenter 会立即开始计时，
            0.5s 后刚收起又在原地浮回来（2026-11-05 走查实测，左栏 Sidebar 的
            onAfterToggleCollapse 同款防护）。 */}
        <div
          className={`${styles.inspectorRail} ${hover.revealed ? styles.inspectorRailOpen : ""}`}
          data-layout="inspector-strip"
          {...hover.bind}
        >
          {hover.revealed ? (
            <Inspector onAfterCollapse={hover.suppress} />
          ) : (
            <>
              <div className={styles.railHead}>
                <IconButton
                  icon="chevrons-left"
                  size={13}
                  label="Expand panel"
                  onClick={() => {
                    setInspectorCollapsed(false);
                    hover.suppress();
                  }}
                />
              </div>
              {timeline && (
                <div className={styles.railStats}>
                  <span className={styles.railStat}>
                    <Icon name="activity" size={10} />
                    {turnCount}
                  </span>
                  <span className={styles.railStat}>
                    <Icon name="file-text" size={10} />
                    {fileCount}
                  </span>
                </div>
              )}
            </>
          )}
        </div>
      </>
    );
  }
  return (
    <div className={styles.inspector} data-layout="inspector">
      <Inspector onAfterCollapse={hover.suppress} />
    </div>
  );
}

export function ConsoleShell() {
  const activeServer = useServersStore(selectActiveServer);
  const activeServerId = activeServer?.id ?? null;
  const sidebarCollapsed = usePanelsStore((s) => selectPanels(s, activeServerId).sidebarCollapsed);
  const sidebarHover = useHoverReveal();
  // fixture 态静态复刻设计稿 S2.2 的复制轻提示（"✓ copied" 浮层），运行态走 showToast
  const fx = useFixture<ConsoleFixture>();
  const pinnedToast = fx.kind === "on" ? (fx.data.toast ?? null) : null;

  return (
    <div className={styles.shell}>
      <TopBar />
      <div className={styles.body}>
        {/* 收起时窄栏本体转为 absolute 覆盖层，占位撑住 flex 行的 52px，
            视觉与窄栏一致（同背景同边线） */}
        {sidebarCollapsed && <div className={styles.sidebarSlot} aria-hidden />}
        <div
          className={`${styles.sidebar} ${sidebarCollapsed ? styles.sidebarRail : ""} ${
            sidebarCollapsed && sidebarHover.revealed ? styles.sidebarRailOpen : ""
          }`}
          data-layout="sidebar"
          {...(sidebarCollapsed ? sidebarHover.bind : {})}
        >
          {/* 收起后的窄栏本体就是唯一的侧栏元素（不再是「窄栏 + 另挂一份
              Sidebar 浮层」双实例，2026-11-04 用户反馈：不要重复创建相同的
              元素）：窄栏是 absolute 覆盖层 + 高 z-index，悬停 0.5s 原地把
              宽度 52 展到 264，Sidebar 在同一渲染位置切换形态（React 复用
              组件实例，搜索词 / 分组展开记忆全程保留）；移开收回（容器
              onMouseLeave），点击不收回。点 « 折叠 / 展开按钮时 suppress：
              指针还在栏上，不立即重新计时（刚收起又在原地浮回来的 bug）。 */}
          <Sidebar forceExpanded={sidebarHover.revealed} onAfterToggleCollapse={sidebarHover.suppress} />
        </div>
        {/* 会话多实例容器常驻渲染（不经路由 Outlet）：/settings/* 路径下被
            全屏覆盖层盖住，实例、WS 订阅、已加载时间线全部保活 */}
        <main className={styles.main}>
          <SessionConsolePage />
        </main>
        <InspectorSlot />
      </div>
      <TerminalDock />
      {/* 文件查看抽屉：顶层全高（盖过顶栏），scrim-soft 背板 */}
      <FileViewerDrawer />
      {/* 全局复制轻提示（右下角浮层；fixture 态可静态复刻） */}
      <ToastViewport pinned={pinnedToast} />
    </div>
  );
}
