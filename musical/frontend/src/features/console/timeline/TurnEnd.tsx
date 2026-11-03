// TurnEnd：turn 终态尾巴块——FINAL RESPONSE（accent 描边卡）与 TURN FAILED（err 描边卡）。

import { memo } from "react";

import { Markdown } from "../../../components/Markdown";
import type { Artifact, Turn } from "../../../lib/api/types";
import { ArtifactRow } from "./rows";
import styles from "./TurnEnd.module.css";

interface FinalResponseProps {
  turn: Turn;
  artifacts: Artifact[];
  /** 文件查看抽屉入口上下文（内嵌产物行 👁 用） */
  viewer: { serverId: string; sessionId: string; workdir: string };
}

function FinalResponseInner({ turn, artifacts, viewer }: FinalResponseProps) {
  return (
    <div className={`${styles.card} ${styles.cardFinal}`}>
      <div className={styles.label}>FINAL RESPONSE</div>
      <div className={styles.response}>
        {/* markdown 渲染（2026-11-03 用户反馈）：终态回复常含标题 / 表格 / 代码 */}
        <Markdown text={turn.response ?? ""} />
      </div>
      {artifacts.map((artifact) => (
        <div key={artifact.name} className={styles.artifact}>
          <ArtifactRow artifact={artifact} viewer={viewer} />
        </div>
      ))}
    </div>
  );
}

export const FinalResponse = memo(FinalResponseInner);

interface TurnFailedProps {
  turn: Turn;
}

function TurnFailedInner({ turn }: TurnFailedProps) {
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
