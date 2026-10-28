// TurnEnd：turn 终态尾巴块——FINAL RESPONSE（accent 描边卡）与 TURN FAILED（err 描边卡）。

import { memo } from "react";

import type { FinalResponseItem, TurnFailedItem } from "./model";
import { ArtifactRow } from "./rows";
import styles from "./TurnEnd.module.css";

interface FinalResponseProps {
  item: FinalResponseItem;
  /** 文件查看抽屉入口上下文（内嵌产物行 👁 用） */
  viewer: { serverId: string; sessionId: string; workdir: string };
}

function FinalResponseInner({ item, viewer }: FinalResponseProps) {
  return (
    <div className={`${styles.card} ${styles.cardFinal}`}>
      <div className={styles.label}>FINAL RESPONSE</div>
      <div className={styles.response}>{item.turn.response}</div>
      {item.artifacts.map((artifact) => (
        <div key={artifact.name} className={styles.artifact}>
          <ArtifactRow artifact={artifact} viewer={viewer} />
        </div>
      ))}
    </div>
  );
}

export const FinalResponse = memo(FinalResponseInner);

interface TurnFailedProps {
  item: TurnFailedItem;
}

function TurnFailedInner({ item }: TurnFailedProps) {
  const { turn } = item;
  return (
    <div className={`${styles.card} ${styles.cardFailed}`}>
      <div className={styles.failedLabel}>TURN FAILED · error_code = {turn.error_code ?? "unknown"}</div>
      {turn.error_message && <div className={styles.failedMessage}>{turn.error_message}</div>}
      <div className={styles.failedHint}>
        new message reruns from start (on_abnormal_exit=restart) · templates declaring resume continue from the broken step
      </div>
    </div>
  );
}

export const TurnFailed = memo(TurnFailedInner);
