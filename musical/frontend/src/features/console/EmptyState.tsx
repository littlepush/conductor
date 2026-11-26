import { LogoMark40 } from "../../components/logo/LogoMark40";
import styles from "./EmptyState.module.css";



export function EmptyState() {
  return (
    <div className={styles.empty}>
      <span className={styles.logo}>
        <LogoMark40 />
      </span>
      <h2 className={styles.title}>BLANK SESSION</h2>
      <p className={styles.subtitle}>draft · not persisted · first send (POST /api/sessions) creates the session</p>
    </div>
  );
}
