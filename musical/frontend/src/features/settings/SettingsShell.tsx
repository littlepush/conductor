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


interface FixtureDataWithHealth {
  health: Record<string, import("./hooks").FixtureHealth>;
}

export function SettingsShell() {
  const navigate = useNavigate();
  const location = useLocation();
  const servers = useServersStore((s) => s.servers);
  const activeServer = useServersStore(selectActiveServer);


  const canvasMatch = useMatch("/settings/templates/:name");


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
