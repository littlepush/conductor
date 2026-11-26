import { useEffect } from "react";

import { Icon } from "../components/icons";
import { LogoMark17 } from "../components/logo/LogoMark17";
import { applyFixtureMode } from "../lib/fixture";
import { FIXTURE_ABOUT } from "./fixtures";
import styles from "./S36ShellPage.module.css";





const NAV_ITEMS = ["APPEARANCE", "SERVERS", "TEMPLATES", "PROVIDERS", "STORAGE", "ABOUT"];

export function S36ShellPage() {
  useEffect(() => applyFixtureMode(), []);

  return (
    <div className={styles.page} data-visual>
      <div className={styles.topbar}>
        <div className={styles.logo}>
          <LogoMark17 />
          <span className={styles.logoWord}>CONDUCTOR</span>
          <span className={styles.logoSub}>/ podium v{FIXTURE_ABOUT.version}</span>
        </div>
        <div className={styles.crumb}>
          <Icon name="server" size={11} />
          <span className={styles.crumbPath}>settings / about</span>
        </div>
        <div className={styles.spacer} />
        <span className={styles.close}>
          <Icon name="x" size={15} />
        </span>
      </div>
      <div className={styles.body}>
        <div className={styles.nav}>
          <div className={styles.navLabel}>SETTINGS</div>
          {NAV_ITEMS.map((item) => (
            <div key={item} className={`${styles.navItem} ${item === "ABOUT" ? styles.active : ""}`}>
              {item}
            </div>
          ))}
        </div>
        <div className={styles.content}>
          <div className={styles.title}>ABOUT</div>
          <div className={styles.versionCard}>
            <div className={styles.versionMain}>CONDUCTOR web · v{FIXTURE_ABOUT.version}</div>
            <div className={styles.versionSub}>
              expects report protocol {FIXTURE_ABOUT.protocol} · compatible with protocol-1 podium
            </div>
          </div>
          <div className={styles.readme}>
            <div className={styles.readmeTitle}>FROM README</div>
            <p className={styles.readmeP1}>
              Conductor coordinates multiple agents in a shared workflow. It lets agents collaborate or compare approaches under one orchestration and deliver a final result to the user.
            </p>
            <p className={styles.readmeP2}>
              Like an orchestra conductor, Conductor does not perform every task itself. It coordinates agents through an established workflow. Podium is the local server, and Baton is the agent wrapper.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
