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

  if (collapsed) {
    return (
      <div className={styles.inspectorStrip} data-layout="inspector-strip">
        <div className={styles.railHead}>
          <IconButton
            icon="chevrons-left"
            size={13}
            label="Expand panel"
            onClick={() => setInspectorCollapsed(false)}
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
      </div>
    );
  }
  return (
    <div className={styles.inspector} data-layout="inspector">
      <Inspector />
    </div>
  );
}

export function ConsoleShell() {
  const activeServer = useServersStore(selectActiveServer);
  const activeServerId = activeServer?.id ?? null;
  const sidebarCollapsed = usePanelsStore((s) => selectPanels(s, activeServerId).sidebarCollapsed);
  // fixture 态静态复刻设计稿 S2.2 的复制轻提示（"✓ copied" 浮层），运行态走 showToast
  const fx = useFixture<ConsoleFixture>();
  const pinnedToast = fx.kind === "on" ? (fx.data.toast ?? null) : null;

  return (
    <div className={styles.shell}>
      <TopBar />
      <div className={styles.body}>
        <div
          className={`${styles.sidebar} ${sidebarCollapsed ? styles.sidebarCollapsed : ""}`}
          data-layout="sidebar"
        >
          <Sidebar />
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
