



import { SettingsShell } from "./SettingsShell";
import styles from "./SettingsShell.module.css";

export function SettingsTakeover() {
  return (
    <div className={styles.takeover}>
      <SettingsShell />
    </div>
  );
}
