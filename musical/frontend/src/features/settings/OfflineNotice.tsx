import { Button } from "../../components/Button";
import styles from "./OfflineNotice.module.css";




interface OfflineNoticeProps {
  serverName: string;
  onRetry: () => void;
}

export function OfflineNotice({ serverName, onRetry }: OfflineNoticeProps) {
  return (
    <div className={styles.notice} role="status">
      <span className={styles.text}>
        <strong>{serverName.toLowerCase()} offline</strong> · data unavailable
      </span>
      <span className={styles.spacer} />
      <Button variant="ghost" onClick={onRetry}>
        RETRY
      </Button>
    </div>
  );
}
