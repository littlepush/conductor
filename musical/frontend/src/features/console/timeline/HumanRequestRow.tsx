










import { memo } from "react";

import type { HumanRequestOutcome } from "./model";
import styles from "./HumanRequestRow.module.css";

const OUTCOME_LABEL: Record<HumanRequestOutcome, string> = {
  waiting: "waiting for reply",
  answered: "answered",
  terminated: "declined",
  cancelled: "cancelled",
  closed: "agent continued on its own",
};

interface HumanRequestRowProps {
  requestId: string;
  kind: string;
  title: string;
  description: string;
  options: string[];

  answers: string[];
  outcome: HumanRequestOutcome;
}

function HumanRequestRowInner({
  requestId,
  kind,
  title,
  description,
  options,
  answers,
  outcome,
}: HumanRequestRowProps) {
  const waiting = outcome === "waiting";
  return (
    <div className={`${styles.card} ${waiting ? styles.cardWaiting : ""}`} data-outcome={outcome}>
      <div className={styles.head}>
        <span className={`${styles.icon} ${outcome === "terminated" ? styles.iconErr : ""}`}>✋</span>
        <span className={`${styles.label} ${outcomeClass(styles, outcome)}`}>
          HUMAN REQUEST{kind ? ` · ${kind}` : ""}
        </span>
        <span className={styles.spacer} />
        <span className={styles.requestId}>request_id {requestId}</span>
        <span className={outcomeClass(styles, outcome)}>● {OUTCOME_LABEL[outcome]}</span>
      </div>
      {title && <div className={styles.title}>{title}</div>}
      {description && <div className={styles.description}>{description}</div>}
      {options.length > 0 && (
        <div className={styles.options}>options {options.join(" · ")}</div>
      )}
      {answers.length > 0 && (
        <div className={styles.answers}>
          <div className={styles.answersLabel}>your replies</div>
          {answers.map((answer) => (
            <div key={answer} className={styles.answerLine}>
              {answer}
            </div>
          ))}
        </div>
      )}
      {waiting && <div className={styles.hint}>Submit your reply in the banner above; this card is a record only</div>}
    </div>
  );
}

function outcomeClass(styles: Record<string, string>, outcome: HumanRequestOutcome): string {
  if (outcome === "waiting") {
    return styles.outcomeWaiting;
  }
  if (outcome === "answered") {
    return styles.outcomeOk;
  }
  if (outcome === "terminated") {
    return styles.outcomeErr;
  }

  return styles.outcomeDim;
}

export const HumanRequestRow = memo(HumanRequestRowInner);
