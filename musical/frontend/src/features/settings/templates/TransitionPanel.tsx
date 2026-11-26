import type { BranchDraft, StepDraft } from "./model";
import { PanelShell } from "./PanelShell";
import { RuleEditor } from "./RuleEditor";

export interface TransitionPanelProps {

  fromStep: StepDraft | undefined;

  branches: BranchDraft[];

  selectedBranchId: string | null;

  stepIds: string[];

  watchedStepIds: string[];

  onPatchBranch: (branchId: string, patch: Partial<BranchDraft>) => void;

  onSelectBranch: (branchId: string) => void;

  onAddBranch: (beforeIndex: number) => void;

  onAddElse: () => void;

  onSetMode: (always: boolean) => void;

  onRemoveBranch: (branchId: string) => void;
}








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
  onRemoveBranch,
}: TransitionPanelProps) {
  return (
    <PanelShell title="Transition">
      <RuleEditor
        step={fromStep}
        branches={branches}
        selectedBranchId={selectedBranchId}
        stepIds={stepIds}
        watchedStepIds={watchedStepIds}
        onPatchBranch={onPatchBranch}
        onSelectBranch={onSelectBranch}
        onRemoveBranch={onRemoveBranch}
        onAddBranch={onAddBranch}
        onAddElse={onAddElse}
        onSetMode={onSetMode}
      />
    </PanelShell>
  );
}
