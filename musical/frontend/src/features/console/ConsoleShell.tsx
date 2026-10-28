import { Outlet } from "react-router";

import { IconButton } from "../../components/IconButton";
import { useServersStore, selectActiveServer } from "../../stores/servers";
import { usePanelsStore, selectPanels } from "../../stores/panels";
import { FileViewerDrawer } from "../file-viewer/FileViewerDrawer";
import { Inspector } from "./Inspector";
import { Sidebar } from "./Sidebar";
import { TopBar } from "./TopBar";
import { TerminalDock } from "../terminal-dock/TerminalDock";
import styles from "./ConsoleShell.module.css";

// S2 任务执行台外壳：顶栏 + 侧栏 + 中列（会话页 / 空白草稿页）+ 右栏 inspector。
// 四布局状态 A/B/C/D（design-spec §二）由 panels store（conductor.panels 键位）驱动：
// A 默认（264 + 内容 + 296）、B 侧栏收起（52 窄栏）、C 双栏收起、D 超宽屏内容 800 居中
// （D 不是开关状态：内容列恒定 max 800 居中，超宽时 chrome 全宽自然成立）。
// 折叠状态按服务器记忆（§3.3-③）。

/**
 * 右栏：展开时渲染 Inspector；收起时渲染 12px 边条（S0.2 C 状态的 « 展开位）。
 */
function InspectorSlot() {
  const activeServerId = useServersStore((s) => s.activeServerId);
  const collapsed = usePanelsStore((s) => selectPanels(s, activeServerId).inspectorCollapsed);
  const toggleInspector = usePanelsStore((s) => s.toggleInspector);

  if (collapsed) {
    return (
      <div className={styles.inspectorStrip} data-layout="inspector-strip">
        <IconButton
          icon="panel-right-open"
          size={13}
          label="Expand panel"
          onClick={() => activeServerId && toggleInspector(activeServerId)}
        />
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
        <main className={styles.main}>
          <Outlet />
        </main>
        <InspectorSlot />
      </div>
      <TerminalDock />
      {/* 文件查看抽屉：顶层全高（盖过顶栏），scrim-soft 背板 */}
      <FileViewerDrawer />
    </div>
  );
}
