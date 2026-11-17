import { useState } from "react";
import { StepInspector, type InspectorTab } from "../features/settings/templates/StepInspector";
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
    work: { type: "sub_template", template_ref: "CodeReview", inputs: { task: "each.item" }, routing: [{ when: true, to: "end" }] },
  } }));
  const [tab, setTab] = useState<InspectorTab>((new URLSearchParams(location.search).get("tab") as InspectorTab) || "basic");
  const templateLevel = new URLSearchParams(location.search).get("tab") === "template";
  return <div className={styles.page} data-testid="sub-template-panel">
    {templateLevel ? <TemplateSettingsPanel draft={draft} onPatch={(patch) => setDraft({ ...draft, ...patch })} /> :
      <StepInspector draft={draft} step={draft.steps[1]} tab={tab} onTabChange={setTab} templates={templates} metadata={null}
        onOpenTemplate={() => undefined} onRemoveStep={() => undefined}
        onPatchStep={(patch) => setDraft({ ...draft, steps: [draft.steps[0], patchStepDraft(draft.steps[1], patch)] })} />}
    <output hidden data-testid="saved-body">{JSON.stringify(serializeTemplateDraft(draft))}</output>
  </div>;
}
