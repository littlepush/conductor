import { Button } from "../../components/Button";
import styles from "./OfflineNotice.module.css";

// 当前服务器离线（health 探活失败）时的数据区占位：按 §4.4 不展示过期数据，
// 只给离线说明与重试动作。服务器名由调用方传入（真实数据来源，不虚构）。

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
