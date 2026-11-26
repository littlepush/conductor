import type { ReactNode } from "react";

import { LogoMark17 } from "./logo/LogoMark17";
import styles from "./AppTopBar.module.css";







interface AppTopBarProps {

  versionText: string;

  middle?: ReactNode;

  actions?: ReactNode;
}

export function AppTopBar({ versionText, middle, actions }: AppTopBarProps) {
  return (
    <header className={styles.topbar}>
      <div className={styles.brand}>
        <span className={styles.logo}>
          <LogoMark17 />
        </span>
        <span className={styles.brandName}>CONDUCTOR</span>
        <span className={styles.version}>{versionText}</span>
      </div>
      {middle}
      <div className={styles.spacer} />
      <div className={styles.actions}>{actions}</div>
    </header>
  );
}
