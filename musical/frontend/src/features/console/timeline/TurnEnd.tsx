// TurnEnd：turn 终态尾巴块——FINAL RESPONSE（accent 描边卡）与 TURN FAILED（err 描边卡）。

import { memo } from "react";

import type { FinalResponseItem, TurnFailedItem } from "./model";
import { ArtifactRow } from "./rows";
import styles from "./TurnEnd.module.css";

interface FinalResponseProps {
  item: FinalResponseItem;
}

function FinalResponseInner({ item }: FinalResponseProps) {
  return (
    <div className={`${styles.card} ${styles.cardFinal}`}>
      <div className={styles.label}>FINAL RESPONSE</div>
      <div className={styles.response}>{item.turn.response}</div>
      {item.artifacts.map((artifact) => (
        <div key={artifact.name} className={styles.artifact}>
          <ArtifactRow artifact={artifact} />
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
