import { Button } from "../../../components/Button";
import { Icon } from "../../../components/icons";
import type { StepDraft, TransitionDraft } from "./model";
import { PanelShell } from "./PanelShell";
import { RuleEditor } from "./RuleEditor";
import styles from "./TransitionPanel.module.css";

export interface TransitionPanelProps {
  transition: TransitionDraft;
  /** 规则的源步骤（条件字段选项与规则归属）。 */
  fromStep: StepDraft | undefined;
  /** 全部步骤 id（To 目标下拉池）。 */
  stepIds: string[];
  onPatch: (patch: Partial<TransitionDraft>) => void;
  onRemove: () => void;
}

// 转移规则面板（右栏第三态，画布连线选中时挂载）：外壳走 PanelShell
// （Issue #122 统一三段结构），标题句式 "Transition"；Delete rule 固定在
// footer（与步骤面板 Delete step 同款，Issue #121 第 14 条）。
// 连线是转移规则的直接化身：点线即改规则（画布心智：拖线 = 建规则、
// 点线 = 改规则、删线 = 删规则）。规则归属（from 步骤）由画布选中态表达，
// 面板不再重复展示标题摘要与连线数（Issue #121 第 12 条）。

export function TransitionPanel({ transition, fromStep, stepIds, onPatch, onRemove }: TransitionPanelProps) {
  return (
    <PanelShell
      title="Transition"
      footer={
        <Button variant="danger" className={styles.deleteRule} onClick={onRemove}>
          <Icon name="trash-2" size={11} /> Delete rule
        </Button>
      }
    >
      <RuleEditor transition={transition} fromStep={fromStep} stepIds={stepIds} onPatch={onPatch} />
    </PanelShell>
  );
}
