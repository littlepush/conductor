import { Link, useNavigate, useParams } from "react-router";

import { Icon } from "../../components/icons";
import { AboutPage } from "../../pages/settings/AboutPage";
import { AppearancePage } from "../../pages/settings/AppearancePage";
import { ProvidersPage } from "../../pages/settings/ProvidersPage";
import { ServersPage } from "../../pages/settings/ServersPage";
import { StatisticsPage } from "../../pages/settings/StatisticsPage";
import { StoragePage } from "../../pages/settings/StoragePage";
import { TemplatesPage } from "../../pages/settings/TemplatesPage";

import styles from "./MobileSettings.module.css";

// Mobile settings use a root list and pushed detail pages. Detail content
// reuses the standalone web settings pages without the web SettingsShell.
// Template editing uses the vertical flow at /m/settings/templates/:name.

const ROWS: { key: string; label: string; desc: string }[] = [
  { key: "appearance", label: "APPEARANCE", desc: "skin" },
  { key: "servers", label: "SERVERS", desc: "servers · health check" },
  { key: "templates", label: "TEMPLATES", desc: "orchestration templates" },
  { key: "providers", label: "PROVIDERS", desc: "model providers" },
  { key: "storage", label: "STORAGE", desc: "storage metrics" },
  { key: "statistics", label: "STATISTICS", desc: "server-side metrics" },
  { key: "about", label: "ABOUT", desc: "version" },
];

export function MobileSettingsRoot() {
  const navigate = useNavigate();
  return (
    <div className={styles.root}>
      <header className={styles.rootHead}>
        <button type="button" className={styles.backBtn} aria-label="back to HOME" onClick={() => navigate("/m/home")}>
          ‹ HOME
        </button>
        <span className={styles.rootTitle}>SETTINGS</span>
      </header>
      <div className={`${styles.rootList} overlay-scroll`}>
        {ROWS.map((row) => (
          <Link key={row.key} to={`/m/settings/${row.key}`} className={styles.rootRow}>
            {row.label}
            <span className={styles.rootRowDesc}>{row.desc}</span>
            <span className={styles.rootRowCaret}>›</span>
          </Link>
        ))}
      </div>
    </div>
  );
}

export function MobileSettingsDetail() {
  const { page } = useParams();
  const navigate = useNavigate();
  const titles: Record<string, string> = {
    appearance: "APPEARANCE",
    servers: "SERVERS",
    templates: "TEMPLATES",
    providers: "PROVIDERS",
    storage: "STORAGE",
    statistics: "STATISTICS",
    about: "ABOUT",
  };
  const body = (() => {
    switch (page) {
      case "appearance":
        return <AppearancePage />;
      case "servers":
        return <ServersPage />;
      case "templates":
        return <TemplatesPage />;
      case "providers":
        return <ProvidersPage />;
      case "storage":
        return <StoragePage />;
      case "statistics":
        return <StatisticsPage />;
      case "about":
        return <AboutPage />;
      default:
        return <div style={{ padding: 24, color: "var(--text-dim)", fontFamily: "var(--font-mono)" }}>Unknown settings page</div>;
    }
  })();
  return (
    <div className={styles.detail}>
      <header className={styles.detailHead}>
        <button type="button" className={styles.backBtn} aria-label="back to settings root list" onClick={() => navigate("/m/settings")}>
          <Icon name="arrow-left" size={12} />
          SETTINGS
        </button>
        <span className={styles.detailTitle}>{titles[page ?? ""] ?? ""}</span>
      </header>
      <div className={`${styles.detailBody} overlay-scroll`}>{body}</div>
    </div>
  );
}
