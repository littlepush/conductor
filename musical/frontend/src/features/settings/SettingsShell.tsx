import { useMemo } from "react";
import { NavLink, Outlet, useLocation, useMatch, useNavigate } from "react-router";

import { AppTopBar } from "../../components/AppTopBar";
import { Icon } from "../../components/icons";
import { IconButton } from "../../components/IconButton";
import { ScrollViewport } from "../../components/ScrollViewport";
import { useFixture } from "../../lib/fixture";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import { useServersHealth } from "./hooks";
import { settingsReturnPath } from "./returnPath";
import styles from "./SettingsShell.module.css";

// S3 settings shell (designs/web/screens/S3-settings.png): the left nav
// lists the whole series (APPEARANCE / SERVERS / TEMPLATES / PROVIDERS /
// STORAGE / STATISTICS / EXTENSIONS / DEBUG / ABOUT; an icon per item since
// walkthrough batch G13, STATISTICS added in G18, DEBUG added before ABOUT
// for work item #271),
// 顶栏 = Logo（Mark17 + CONDUCTOR + 当前服务器 podium 版本）+ 面包屑 + × 回 S2。
// 例外：S3.3 编排画布子路由全幅呈现（画布自带顶栏与 Inspector，见组件内注释）。

// 关闭设置时回到进入前的路由（Issue #59：之前写死跳 "/"，从会话页进设置
// 再关闭会落到空白草稿页，看起来像会话被清空）。
// 回跳路径的记录在 features/settings/returnPath.ts（记录入口是 AppShell 的
// 路由位置副作用；react-router 的 hash history 底层用 pushState，应用内导航
// 不触发 hashchange，旧版挂 hashchange 监听拿到的永远是页面加载时的旧值）。
// 关闭设置时跳回该路径，没有记录（比如应用直接打开在设置页）才落到 "/"。

const NAV_ITEMS = [
  { key: "appearance", label: "APPEARANCE", icon: "palette" },
  { key: "servers", label: "SERVERS", icon: "server" },
  { key: "templates", label: "TEMPLATES", icon: "workflow" },
  { key: "providers", label: "PROVIDERS", icon: "plug" },
  { key: "storage", label: "STORAGE", icon: "database" },
  { key: "statistics", label: "STATISTICS", icon: "chart-column" },
  { key: "extensions", label: "EXTENSIONS", icon: "blocks" },
  { key: "debug", label: "DEBUG", icon: "terminal" },
  { key: "about", label: "ABOUT", icon: "info" },
] as const;

/** 每个 fixture 数据都带 health 固定值（顶栏版本号 / chips 状态点共用）。 */
interface FixtureDataWithHealth {
  health: Record<string, import("./hooks").FixtureHealth>;
}

export function SettingsShell() {
  const navigate = useNavigate();
  const location = useLocation();
  const servers = useServersStore((s) => s.servers);
  const activeServer = useServersStore(selectActiveServer);
  // S3.3 编排画布（templates/:name）全幅呈现：画布自带顶栏（← back / 模板名 /
  // + ADD STEP / SAVE）与右侧 Inspector，不套设置中心的外壳（左导航 + 面包屑）。
  const canvasMatch = useMatch("/settings/templates/:name");

  // fixture 加载期间整壳不渲染：避免顶栏版本号从占位闪成定稿值，保证截图确定性
  const fx = useFixture<FixtureDataWithHealth>();
  if (fx.kind === "loading") {
    return null;
  }
  const fixtureHealth = fx.kind === "on" && fx.data ? (fx.data.health ?? null) : null;

  if (canvasMatch) {
    return <Outlet />;
  }

  return (
    <SettingsShellBody
      servers={servers}
      activeServerId={activeServer?.id ?? null}
      fixtureHealth={fixtureHealth}
      pathname={location.pathname}
      onClose={() => navigate(settingsReturnPath(), { replace: true })}
    />
  );
}

interface ShellBodyProps {
  servers: ReturnType<typeof useServersStore.getState>["servers"];
  activeServerId: string | null;
  fixtureHealth: Record<string, import("./hooks").FixtureHealth> | null;
  pathname: string;
  onClose: () => void;
}

function SettingsShellBody({ servers, activeServerId, fixtureHealth, pathname, onClose }: ShellBodyProps) {
  const health = useServersHealth(servers, fixtureHealth);

  const activeHealth = useMemo(() => {
    const index = servers.findIndex((server) => server.id === activeServerId);
    return index >= 0 ? health[index] : null;
  }, [servers, activeServerId, health]);

  const activeNav = NAV_ITEMS.find((item) => pathname.startsWith(`/settings/${item.key}`));
  const crumbText = activeNav
    ? activeNav.key === "appearance"
      ? "settings"
      : `settings / ${activeNav.key}`
    : "settings";

  return (
    <div className={styles.shell}>
      <AppTopBar
        versionText={activeHealth?.kind === "ok" ? `/ podium v${activeHealth.info.version}` : "/ podium"}
        middle={
          <div className={styles.crumb}>
            <Icon name={activeNav?.key === "appearance" ? "settings" : "server"} size={11} />
            <span className={styles.crumbPath}>{crumbText}</span>
          </div>
        }
        actions={<IconButton icon="x" size={15} label="Close settings" className={styles.close} onClick={onClose} />}
      />
      <div className={styles.body}>
        <nav className={styles.nav}>
          <div className={styles.navLabel}>SETTINGS</div>
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.key}
              to={`/settings/${item.key}`}
              className={({ isActive }) => `${styles.navItem} ${isActive ? styles.active : ""}`}
            >
              <span className={styles.navItemInner}>
                <Icon name={item.icon} size={12} />
                {item.label}
              </span>
            </NavLink>
          ))}
        </nav>
        <main className={styles.content}>
          <ScrollViewport>
            <Outlet />
          </ScrollViewport>
        </main>
      </div>
    </div>
  );
}
