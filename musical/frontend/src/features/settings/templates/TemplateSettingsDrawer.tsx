import { Input } from "../../../components/Input";
import { Segmented } from "../../../components/Segmented";
import { Select } from "../../../components/Select";
import type { TemplateDraft } from "./model";
import { builtinArtifactOptions, builtinLabelOf, parseLosslessNumber } from "./model";
import { artifactKeysOf } from "./options";
import { Field } from "./Field";
import { PanelShell } from "./PanelShell";
import styles from "./TemplateSettingsDrawer.module.css";









export function parseOptionalInt(text: string): number | string | null {
  if (text.trim() === "") return null;
  const value = parseLosslessNumber(text);
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0 ? value : text;
}

export function parseOptionalPositiveNumber(text: string): number | string | null {
  if (text.trim() === "") return null;
  const value = parseLosslessNumber(text);
  return typeof value === "number" && value > 0 ? value : text;
}

export interface TemplateSettingsFormProps {
  draft: TemplateDraft;
  onPatch: (patch: Partial<TemplateDraft>) => void;
}


export function TemplateSettingsForm({ draft, onPatch }: TemplateSettingsFormProps) {

  const artifactOptions = [
    ...(draft.inputs ?? []).map((value) => ({ value, label: value })),
    ...artifactKeysOf(draft.steps).map((key) => ({ value: key, label: key })),
    ...builtinArtifactOptions(draft.steps).map((option) => ({ value: option.key, label: option.label })),
  ];
  const artifactLabelOf = (key: string): string => builtinLabelOf(key, draft.steps) ?? key;
  const stepOptions = draft.steps.map((step) => ({ value: step.id, label: step.id }));

  return (
    <>
      <div className={styles.sectionTitle}>Identity</div>
      <Field label="Name" section="name">
        <Input className={styles.box} value={draft.name} onChange={(name) => onPatch({ name })} placeholder="template name" ariaLabel="template name" />
      </Field>
      <Field label="Entry" section="entry">
        <Select
          className={styles.selectBox}
          value={draft.entry === "" ? null : draft.entry}
          options={stepOptions}
          onChange={(entry) => onPatch({ entry })}
          placeholder="—"
          disabled={stepOptions.length === 0}
        />
      </Field>

      <div className={styles.sectionTitle} data-section="final-response">Final reply · optional</div>
      <Field label="Source">
        <Segmented
          className={styles.seg}
          ariaLabel="final response source"
          items={[
            { key: "last_step", label: "last step" },
            { key: "artifact", label: "artifact" },
          ]}
          active={draft.finalResponse.kind}
          onChange={(key) =>
            onPatch({
              finalResponse: key === "artifact" ? { kind: "artifact", key: artifactOptions[0]?.value ?? "" } : { kind: "last_step" },
            })
          }
        />
      </Field>
      {draft.finalResponse.kind === "artifact" && (
        <Field label="Key">
          <Select
            className={styles.selectBox}
            value={draft.finalResponse.key === "" ? null : draft.finalResponse.key}
            options={artifactOptions.map((option) => ({ value: option.value, label: artifactLabelOf(option.value) }))}
            onChange={(key) => onPatch({ finalResponse: { kind: "artifact", key } })}
            placeholder="—"
          />
        </Field>
      )}

      <div className={styles.sectionTitle}>Limits</div>
      <Field label="Timeout (s)" section="timeout_seconds">
        <Input
          className={styles.box}
          value={draft.timeoutSeconds?.toString() ?? ""}
          onChange={(text) => onPatch({ timeoutSeconds: parseOptionalPositiveNumber(text) })}
          placeholder="no limit"
          ariaLabel="turn timeout seconds"
        />
      </Field>
      <Field label="Max parallel" section="max_parallel">
        <Input
          className={styles.box}
          value={draft.maxParallel?.toString() ?? ""}
          onChange={(text) => {
            const value = parseOptionalInt(text);
            onPatch({ maxParallel: value });
          }}
          placeholder="3"
          ariaLabel="max parallel"
        />
      </Field>

      <div className={styles.sectionTitle}>On abnormal exit</div>
      <Field label="Action" section="on_abnormal_exit">
        <Segmented
          className={styles.seg}
          ariaLabel="on abnormal exit"
          items={[
            { key: "restart", label: "restart" },
            { key: "resume", label: "resume" },
          ]}
          active={draft.onAbnormalExit}
          onChange={(key) => onPatch({ onAbnormalExit: key as TemplateDraft["onAbnormalExit"] })}
        />
      </Field>
      <Field label="Max depth" section="max_resume_depth">
        <Input
          className={styles.box}
          value={draft.maxResumeDepth?.toString() ?? ""}
          onChange={(text) => {
            const value = parseOptionalInt(text);
            onPatch({ maxResumeDepth: value });
          }}
          placeholder="3"
          ariaLabel="max resume depth"
        />
      </Field>
    </>
  );
}




export function TemplateSettingsPanel({
  draft,
  onPatch,
  focusSection,
  focusRequest,
}: TemplateSettingsFormProps & { focusSection?: string | null; focusRequest?: number }) {
  return (
    <PanelShell title="Template level" focusSection={focusSection} focusRequest={focusRequest}>
      <TemplateSettingsForm draft={draft} onPatch={onPatch} />
    </PanelShell>
  );
}
