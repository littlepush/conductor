import { Button } from "../../../components/Button";
import { Icon } from "../../../components/icons";
import type { BranchDraft, StepDraft } from "./model";
import { PanelShell } from "./PanelShell";
import { RuleEditor } from "./RuleEditor";
import styles from "./TransitionPanel.module.css";

export interface TransitionPanelProps {
  /** 正在编辑的分支（画布连线 = 分支的直接化身）。 */
  branch: BranchDraft;
  /** 分支所属结果名（"response" 或结构化条目名）。 */
  result: string;
  /** 分支的源步骤（结果清单与取值域来自它）。 */
  fromStep: StepDraft | undefined;
  /** 全部步骤 id（To 目标下拉池）。 */
  stepIds: string[];
  onPatch: (patch: Partial<BranchDraft>) => void;
  /** 把分支挪到同一步骤的另一张路由表（面板 Result 字段切换）。 */
  onMoveTable: (result: string) => void;
  onRemove: () => void;
}

// 分支面板（右栏第三态，画布连线选中时挂载）：外壳走 PanelShell（Issue #122
// 统一三段结构），标题句式 "Transition"；Delete branch 固定在 footer（与步骤
// 面板 Delete step 同款，Issue #121 第 14 条）。
// 连线是路由分支的直接化身：点线即改分支（画布心智：拖线 = 建分支、点线 =
// 改分支、删线 = 删分支）。分支归属（哪个结果的路由表）由表单第一个字段
// Result 表达与切换（#134 §4.6：面板顶部核心是「当前处理哪个结果」）。

export function TransitionPanel({ branch, result, fromStep, stepIds, onPatch, onMoveTable, onRemove }: TransitionPanelProps) {
  return (
    <PanelShell
      title="Transition"
      footer={
        <Button variant="danger" className={styles.deleteRule} onClick={onRemove}>
          <Icon name="trash-2" size={11} /> Delete branch
        </Button>
      }
    >
      <RuleEditor step={fromStep} result={result} branch={branch} stepIds={stepIds} onPatch={onPatch} onMoveTable={onMoveTable} />
    </PanelShell>
  );
}
