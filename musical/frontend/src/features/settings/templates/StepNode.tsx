import { Icon } from "../../../components/icons";
import type { StepType } from "./model";
import styles from "./StepNode.module.css";







interface StepNodeProps {
  name: string;
  stepType: StepType;

  entry?: boolean;

  target: string;

  contract?: string | null;

  inputs?: string[];

  artifact?: string | null;
  selected?: boolean;
  invalid?: boolean;
}

export function StepNode({
  name,
  stepType,
  entry = false,
  target,
  contract = null,
  inputs = [],
  artifact = null,
  selected = false,
  invalid = false,
}: StepNodeProps) {
  const classes = [styles.node, stepType === "human" ? styles.human : "", stepType === "loop_count_detector" || stepType === "for_each" || stepType === "auto_reply" ? styles.control : "", selected ? styles.selected : "", invalid ? styles.invalid : ""].filter(Boolean).join(" ");
  return (
    <div className={classes} data-selected={selected || undefined}>
      <div className={styles.head}>
        <span className={styles.icon}>
          <Icon name={stepType === "human" ? "hand" : stepType === "auto_reply" ? "send-horizontal" : (stepType === "loop_count_detector" || stepType === "sub_template") ? "workflow" : stepType === "for_each" ? "database" : "bot"} size={13} />
        </span>
        <span className={styles.name}>{name}</span>
        {entry && <span className={styles.entryTag}>ENTRY</span>}
      </div>
      <div className={styles.target} title={target}>{target}</div>
      <div className={styles.badges}>
        {contract !== null && contract !== "" && <span className={styles.badge}>✦ {contract}</span>}
        {inputs.map((key) => (
          <span key={key} className={styles.badge}>
            in: {key}
          </span>
        ))}
        {artifact !== null && artifact !== "" && (
          <span className={`${styles.badge} ${styles.artifact}`}>{artifact}</span>
        )}
      </div>
    </div>
  );
}
