import { useMemo } from "react";
import { NavLink, Outlet, useLocation, useMatch, useNavigate } from "react-router";

import { Icon } from "../../components/icons";
import { IconButton } from "../../components/IconButton";
import { LogoMark17 } from "../../components/logo/LogoMark17";
import { useFixture } from "../../lib/fixture";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import { useServersHealth } from "./hooks";
import styles from "./SettingsShell.module.css";

// S3 设置中心外壳（designs/web/screens/S3-设置中心.png）：
// 左导航常驻全系列（APPEARANCE / SERVERS / TEMPLATES / PROVIDERS / STORAGE / ABOUT），
// 顶栏 = Logo（Mark17 + CONDUCTOR + 当前服务器 podium 版本）+ 面包屑 + × 回 S2。
// 例外：S3.3 编排画布子路由全幅呈现（画布自带顶栏与 Inspector，见组件内注释）。

const NAV_ITEMS = [
  { key: "appearance", label: "APPEARANCE" },
  { key: "servers", label: "SERVERS" },
  { key: "templates", label: "TEMPLATES" },
  { key: "providers", label: "PROVIDERS" },
  { key: "storage", label: "STORAGE" },
  { key: "about", label: "ABOUT" },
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
      onClose={() => navigate("/", { replace: true })}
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
      <header className={styles.topbar}>
        <div className={styles.logo}>
          <LogoMark17 />
          <span className={styles.logoWord}>CONDUCTOR</span>
          <span className={styles.logoSub}>
            / podium{activeHealth?.kind === "ok" ? ` v${activeHealth.info.version}` : ""}
          </span>
        </div>
        <div className={styles.crumb}>
          <Icon name={activeNav?.key === "appearance" ? "settings" : "server"} size={11} />
          <span className={styles.crumbPath}>{crumbText}</span>
        </div>
        <div className={styles.spacer} />
        <IconButton icon="x" size={15} label="Close settings" className={styles.close} onClick={onClose} />
      </header>
      <div className={styles.body}>
        <nav className={styles.nav}>
          <div className={styles.navLabel}>SETTINGS</div>
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.key}
              to={`/settings/${item.key}`}
              className={({ isActive }) => `${styles.navItem} ${isActive ? styles.active : ""}`}
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
        <main className={styles.content}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
