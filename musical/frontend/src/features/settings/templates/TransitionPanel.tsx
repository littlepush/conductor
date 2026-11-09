import type { StepDraft, TransitionDraft } from "./model";
import { transitionRowSummary } from "./model";
import { RuleEditor } from "./RuleEditor";
import styles from "./TransitionPanel.module.css";

// 转移规则面板（右栏第三态，画布连线选中时挂载）：连线是转移规则的直接化身，
// 点线即改规则（画布心智：拖线 = 建规则、点线 = 改规则、删线 = 删规则）。
// 内容复用 RuleEditor（面板形态，不再浮层定位）；ROUTES 页签保留为该步骤
// 全部规则的清单视图，单规则编辑入口以本面板为准。
// 多目标转移在画布上拆成多条线：面板头标注连线数，目标清单在下方统一编辑。

export interface TransitionPanelProps {
  transition: TransitionDraft;
  /** 规则的源步骤（条件字段选项与规则归属）。 */
  fromStep: StepDraft | undefined;
  /** 全部步骤 id（To 目标 chips 池）。 */
  stepIds: string[];
  /** 该规则在画布上的连线数（多目标拆边）。 */
  lineCount: number;
  onPatch: (patch: Partial<TransitionDraft>) => void;
  onRemove: () => void;
}

export function TransitionPanel({ transition, fromStep, stepIds, lineCount, onPatch, onRemove }: TransitionPanelProps) {
  return (
    <div className={styles.inspector}>
      <div className={styles.head}>
        <span className={styles.headTitle}>TRANSITION · {transition.from}</span>
        <span className={styles.headSummary}>{transitionRowSummary(transition)}</span>
        <span className={styles.lineNote}>{lineCount} line{lineCount > 1 ? "s" : ""} on canvas</span>
      </div>
      <div className={styles.body}>
        {/* 规则表单（RuleEditor 面板形态自带危险区 Delete rule，footer 不重复） */}
        <RuleEditor
          transition={transition}
          fromStep={fromStep}
          stepIds={stepIds}
          onPatch={onPatch}
          onRemove={onRemove}
        />
      </div>
    </div>
  );
}
