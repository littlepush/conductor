import { Button } from "../../../components/Button";
import { Icon } from "../../../components/icons";
import type { BranchDraft, StepDraft } from "./model";
import { PanelShell } from "./PanelShell";
import { RuleEditor } from "./RuleEditor";
import styles from "./TransitionPanel.module.css";

export interface TransitionPanelProps {
  /** 规则表所属的源步骤（条件条目词汇表来自它）。 */
  fromStep: StepDraft | undefined;
  /** 当前表的全部规则（按声明序 = 评估序）。 */
  branches: BranchDraft[];
  /** 当前选中的规则 id（画布线选中联动；无选中为 null）。 */
  selectedBranchId: string | null;
  /** 全部步骤 id（To 目标下拉池）。 */
  stepIds: string[];
  /** 被探测步骤 id 集合（全部 loop_count_detector 的 watch；reset 开关的可用性判定）。 */
  watchedStepIds: string[];
  /** 按规则 id 打补丁。 */
  onPatchBranch: (branchId: string, patch: Partial<BranchDraft>) => void;
  /** 段落选中（反向联动：面板 → 画布选中线）。 */
  onSelectBranch: (branchId: string) => void;
  /** 在指定下标前插入一条空条件规则。 */
  onAddBranch: (beforeIndex: number) => void;
  /** 追加一条 otherwise 默认规则。 */
  onAddElse: () => void;
  /** 模式切换：true = 转 Always；false = 转 Conditional。 */
  onSetMode: (always: boolean) => void;
  /** 删除选中规则。 */
  onRemoveSelected: () => void;
}

// Transition 面板（右栏第三态，画布连线选中时挂载）：外壳走 PanelShell
// （#122 三段结构）。v4（#151）：面板 = 选中步骤唯一的规则表——全部规则平铺为
// if / else if / ... / else 段落，一段对应一根（或多根）画布线；顶部模式二态
// Conditional / Always（true 只能独占一张表，多规则时 Always 禁用）；条件区 =
// routingCondition 行列表（合取，多条件 AND）；段落选中与画布选中线双向联动。
// footer 的 Delete branch 作用于当前选中段落。

export function TransitionPanel({
  fromStep,
  branches,
  selectedBranchId,
  stepIds,
  watchedStepIds,
  onPatchBranch,
  onSelectBranch,
  onAddBranch,
  onAddElse,
  onSetMode,
  onRemoveSelected,
}: TransitionPanelProps) {
  return (
    <PanelShell
      title="Transition"
      footer={
        <Button variant="danger" className={styles.deleteRule} onClick={onRemoveSelected}>
          <Icon name="trash-2" size={11} /> Delete branch
        </Button>
      }
    >
      <RuleEditor
        step={fromStep}
        branches={branches}
        selectedBranchId={selectedBranchId}
        stepIds={stepIds}
        watchedStepIds={watchedStepIds}
        onPatchBranch={onPatchBranch}
        onSelectBranch={onSelectBranch}
        onAddBranch={onAddBranch}
        onAddElse={onAddElse}
        onSetMode={onSetMode}
      />
    </PanelShell>
  );
}
