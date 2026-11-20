import { Icon } from "../../../components/icons";
import type { StepType } from "./model";
import styles from "./StepNode.module.css";

// 编排画布的步骤节点（C / Step Node 定稿组件，190 × 79，组件实例不缩放）。
// 构成：类型图标 + 步骤名 + ENTRY 标记（entry tag）+ 目标行（provider · agent /
// type: human）+ 徽章行（契约 / 输入 / 产物，最多三类里的实际声明）。
// 组件库本体不依赖 @xyflow/react：画布侧的节点包装组件负责挂连接点（Handle），
// 预览与组件截图直接渲染本体。

interface StepNodeProps {
  name: string;
  stepType: StepType;
  /** 入口步骤：右上角 ENTRY 标记（模板 entry 指向的步骤）。 */
  entry?: boolean;
  /** 目标行文案：agent = "opencode · clara"，human = "type: human"。 */
  target: string;
  /** 输出契约名（marker）：渲染 "✦ <name>" 徽章。 */
  contract?: string | null;
  /** 额外输入 key：渲染 "in: <key>" 徽章。 */
  inputs?: string[];
  /** 产物写入 key：渲染 "artifact: <key>" 徽章（accent 软底）。 */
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
