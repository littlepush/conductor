import { Button } from "../../../components/Button";
import { Icon } from "../../../components/icons";
import type { BranchDraft, StepDraft } from "./model";
import { PanelShell } from "./PanelShell";
import { RuleEditor } from "./RuleEditor";
import styles from "./TransitionPanel.module.css";

export interface TransitionPanelProps {
  /** 分支表所属的源步骤（结果清单与取值域来自它）。 */
  fromStep: StepDraft | undefined;
  /** 当前表的结果名（"response" 或条目名）。 */
  result: string;
  /** 当前表的全部分支（按声明序 = 评估序）。 */
  branches: BranchDraft[];
  /** 当前选中的分支 id（画布线选中联动；无选中为 null）。 */
  selectedBranchId: string | null;
  /** 全部步骤 id（To 目标下拉池）。 */
  stepIds: string[];
  /** 按分支 id 打补丁。 */
  onPatchBranch: (branchId: string, patch: Partial<BranchDraft>) => void;
  /** 把整张表挪到同一步骤的另一张结果（Result 切换）。 */
  onMoveTable: (result: string) => void;
  /** 段落选中（反向联动：面板 → 画布选中线）。 */
  onSelectBranch: (branchId: string) => void;
  /** 在指定下标前插入一个空值条件分支。 */
  onAddBranch: (beforeIndex: number) => void;
  /** 模式切换：true = 转 Always；false = 转 Conditional。 */
  onSetMode: (always: boolean) => void;
  /** 删除选中分支。 */
  onRemoveSelected: () => void;
}

// Transition 面板（右栏第三态，画布连线选中时挂载）：外壳走 PanelShell
// （#122 三段结构）。#143 改版：面板 = 一张 Result 路由分支总表——全部
// 分支平铺为 if / else if / ... / else 段落，一段对应一根（或多根）画布线；
// 顶部模式二态 Conditional / Always（多分支时 Always 禁用，#137/#143 定稿
// 文案）；段落选中与画布选中线双向联动。footer 的 Delete branch 作用于
// 当前选中段落。

export function TransitionPanel({
  fromStep,
  result,
  branches,
  selectedBranchId,
  stepIds,
  onPatchBranch,
  onMoveTable,
  onSelectBranch,
  onAddBranch,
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
        result={result}
        branches={branches}
        selectedBranchId={selectedBranchId}
        stepIds={stepIds}
        onPatchBranch={onPatchBranch}
        onMoveTable={onMoveTable}
        onSelectBranch={onSelectBranch}
        onAddBranch={onAddBranch}
        onSetMode={onSetMode}
      />
    </PanelShell>
  );
}
