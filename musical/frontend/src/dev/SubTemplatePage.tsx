import { useState } from "react";
import { StepInspector, type InspectorTab } from "../features/settings/templates/StepInspector";
import { TransitionPanel } from "../features/settings/templates/TransitionPanel";
import { TemplateSettingsPanel } from "../features/settings/templates/TemplateSettingsDrawer";
import { parseTemplateBody, patchStepDraft, serializeTemplateDraft } from "../features/settings/templates/model";
import type { Template } from "../lib/api/types";
import styles from "./SubTemplatePage.module.css";

const templates: Template[] = [
  { name: "CodeReview", body: { inputs: ["task"] }, created_at: "", updated_at: "", warnings: [] },
  { name: "NoInputs", body: {}, created_at: "", updated_at: "", warnings: [] },
];

/** Interactive display cases for the saved-template editing controls. */
export function SubTemplatePage() {
  const [draft, setDraft] = useState(() => parseTemplateBody({ name: "Parent", entry: "work", inputs: ["task"], steps: {
    each: { type: "for_each", items: "tasks" },
    release_notes: { provider: "codex", config: "Prepare release notes." },
    design: { provider: "codex", config: "Prepare the design." },
    work: {
      type: "sub_template",
      template_ref: "CodeReview",
      inputs: { task: "each.item" },
      extra_inputs: ["release_notes.step_response", "design.step_response"],
      extra_input_titles: {
        "release_notes.step_response": "Approved implementation plan",
        "design.step_response": "Current task",
      },
      routing: [{ when: true, to: "end" }],
    },
  } }));
  const [tab, setTab] = useState<InspectorTab>((new URLSearchParams(location.search).get("tab") as InspectorTab) || "basic");
  const transition = new URLSearchParams(location.search).get("tab") === "transition";
  const templateLevel = new URLSearchParams(location.search).get("tab") === "template";
  const work = draft.steps.find((step) => step.id === "work")!;
  return <div className={styles.page} data-testid="sub-template-panel">
    {transition ? <TransitionPanel fromStep={work} branches={[{ ...work.routing[0], to: { kind: "steps", ids: ["work"] } }]} selectedBranchId={null} stepIds={draft.steps.map((s) => s.id)} watchedStepIds={[]}
      onPatchBranch={(id, patch) => setDraft({ ...draft, steps: draft.steps.map((s) => ({ ...s, routing: s.routing.map((b) => b.id === id ? { ...b, ...patch } : b) })) })}
      onSelectBranch={() => undefined} onAddBranch={() => undefined} onAddElse={() => undefined} onRemoveBranch={() => undefined} onSetMode={() => undefined} /> : templateLevel ? <TemplateSettingsPanel draft={draft} onPatch={(patch) => setDraft({ ...draft, ...patch })} /> :
      <StepInspector draft={draft} step={work} tab={tab} onTabChange={setTab} templates={templates} metadata={null}
        onOpenTemplate={() => undefined} onRemoveStep={() => undefined}
        onPatchStep={(patch) => setDraft({ ...draft, steps: draft.steps.map((step) => step.id === "work" ? patchStepDraft(step, patch) : step) })} />}
    <output hidden data-testid="saved-body">{JSON.stringify(serializeTemplateDraft(draft))}</output>
  </div>;
}
