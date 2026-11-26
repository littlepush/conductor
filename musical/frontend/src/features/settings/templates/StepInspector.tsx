import { useState } from "react";

import { Button } from "../../../components/Button";
import { Chip } from "../../../components/Chip";
import { ConfirmModal } from "../../../components/ConfirmModal";
import { Icon } from "../../../components/icons";
import { IconButton } from "../../../components/IconButton";
import { Input } from "../../../components/Input";
import { PromptInput } from "../../../components/prompt-input/PromptInput";
import { Segmented } from "../../../components/Segmented";
import { Select } from "../../../components/Select";
import { Tabs } from "../../../components/Tabs";
import type { TemplateValidationIssue } from "../../../lib/api/templates";
import type { MetadataEnvelope } from "../../../lib/api/types";
import { AdditionalInputsEditor } from "./AdditionalInputsEditor";
import { hasDeclaredOriginalRequirement } from "./ArtifactPicker";
import { SubTemplateFields, type SubTemplateContext } from "./SubTemplateFields";
import { parseLosslessNumber, patchProviderCandidate } from "./model";
import type { FormatSchema, OutputEntry, ProviderCandidate, StepDraft, TemplateDraft } from "./model";
import { Field } from "./Field";
import { ListEditor } from "./ListEditor";
import { PanelShell } from "./PanelShell";
import { agentOptions, modelOptions, providerOptions, thoughtOptions } from "./options";
import styles from "./StepInspector.module.css";











export type InspectorTab = "basic" | "io" | "advanced";

const AGENT_TABS = [
  { key: "basic", label: "Basic" },
  { key: "io", label: "I/O" },
  { key: "advanced", label: "Advanced" },
] as const;

const HUMAN_TABS = [
  { key: "basic", label: "Basic" },
  { key: "io", label: "I/O" },
] as const;


const DETECTOR_TABS = [{ key: "basic", label: "Basic" }] as const;

export interface StepInspectorProps extends SubTemplateContext {
  draft: TemplateDraft;
  step: StepDraft;
  tab: InspectorTab;
  onTabChange: (tab: InspectorTab) => void;
  metadata: MetadataEnvelope | null;
  validationIssues?: readonly TemplateValidationIssue[];
  onPatchStep: (patch: Partial<StepDraft>) => void;
  onRemoveStep: () => void;
}

/** Keep invalid text so the server can report the exact write-time error. */
function parseOptionalInt(text: string): number | string | null {
  if (text.trim() === "") return null;
  const value = parseLosslessNumber(text);
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0 ? value : text;
}

/** Max reply count parser: 0 is valid (the limit output is sent on the first entry). */
function parseReplyCount(text: string): number | string | null {
  if (text.trim() === "") return null;
  const value = parseLosslessNumber(text);
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : text;
}

function parseOptionalPositiveNumber(text: string): number | string | null {
  if (text.trim() === "") return null;
  const value = parseLosslessNumber(text);
  return typeof value === "number" && value > 0 ? value : text;
}

export function StepInspector({ draft, step, tab, onTabChange, metadata, validationIssues = [], onPatchStep, onRemoveStep, ...context }: StepInspectorProps) {
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const isHuman = step.type === "human";
  const isDetector = step.type === "loop_count_detector" || step.type === "for_each";
  const isAutoReply = step.type === "auto_reply";



  const tabs = isDetector || isAutoReply ? DETECTOR_TABS : isHuman ? HUMAN_TABS : AGENT_TABS;
  const activeTab = tabs.some((item) => item.key === tab) ? tab : "basic";

  return (
    <>
      <PanelShell
        title="Step Info"
        subhead={<Tabs fill compact tabs={[...tabs]} active={activeTab} onChange={(key) => onTabChange(key as InspectorTab)} />}
        footer={
          <Button variant="danger" className={styles.deleteStep} onClick={() => setConfirmingDelete(true)}>
            <Icon name="trash-2" size={11} /> Delete step
          </Button>
        }
      >
        {activeTab === "basic" && (
          <BasicTab {...context} draft={draft} step={step} isHuman={isHuman} metadata={metadata} onPatchStep={onPatchStep} />
        )}
        {activeTab === "io" && !isDetector && !isAutoReply && (
          <IoTab
            {...context}
            draft={draft}
            step={step}
            isHuman={isHuman}
            validationIssues={validationIssues}
            onPatchStep={onPatchStep}
          />
        )}
        {activeTab === "advanced" && !isHuman && !isDetector && !isAutoReply && <AdvancedTab step={step} onPatchStep={onPatchStep} />}
      </PanelShell>

      {}
      <ConfirmModal
        open={confirmingDelete}
        onClose={() => setConfirmingDelete(false)}
        title="DELETE STEP"
        onConfirm={onRemoveStep}
      >
        Remove step "{step.id}" from the canvas? The change is saved to the server only after SAVE.
      </ConfirmModal>
    </>
  );
}





export interface BasicTabProps extends SubTemplateContext {
  draft: TemplateDraft;
  step: StepDraft;
  isHuman: boolean;
  metadata: MetadataEnvelope | null;
  onPatchStep: (patch: Partial<StepDraft>) => void;
}




function LoopCheckFields({ draft, step, onPatchStep }: { draft: TemplateDraft; step: StepDraft; onPatchStep: (patch: Partial<StepDraft>) => void }) {
  const detector = step.detector ?? { watch: "", limit: 3 };
  return (
    <>
      <Field label="Watch step">
        <Select
          className={styles.selectBox}
          value={detector.watch || null}
          options={draft.steps.filter((item) => item.id !== step.id && item.type !== "loop_count_detector").map((item) => ({ value: item.id, label: item.id }))}
          onChange={(watch) => onPatchStep({ detector: { ...detector, watch } })}
          placeholder="the step whose iterations are counted"
        />
      </Field>
      <Field label="Limit">
        <Input
          className={styles.box}
          value={detector.limit.toString()}
          onChange={(text) => onPatchStep({ detector: { ...detector, limit: parseOptionalInt(text) ?? "" } })}
          placeholder="3"
          ariaLabel="loop limit"
        />
      </Field>
      <StepResponseConsume step={step} onPatchStep={onPatchStep} label="StepResponse consume" />
    </>
  );
}

/** Field group for the auto_reply step (templates.md §4.4.4; Issue #276):
 * only the two author fields max_reply_count / auto_reply_content — routing
 * always branches on the built-in boolean entry auto_reply (one target per
 * rule). The reply text is a multi-line input reusing the Instruction
 * PromptInput carrier with the "/" skill menu disabled (an auto_reply step
 * binds no provider, so there are no skill candidates). */
function AutoReplyFields({ step, onPatchStep }: { step: StepDraft; onPatchStep: (patch: Partial<StepDraft>) => void }) {
  const autoReply = step.autoReply ?? { maxReplyCount: 1, content: "" };
  return (
    <>
      <Field label="Max reply count">
        <Input
          className={styles.box}
          value={autoReply.maxReplyCount?.toString() ?? ""}
          onChange={(text) => onPatchStep({ autoReply: { ...autoReply, maxReplyCount: parseReplyCount(text) } })}
          placeholder="1"
          ariaLabel="max reply count"
        />
      </Field>
      <Field label="Auto reply content">
        <PromptInput
          value={autoReply.content}
          onChange={(content) => onPatchStep({ autoReply: { ...autoReply, content } })}
          ariaLabel="auto reply content"
          providers={[]}
          slashEnabled={false}
        />
      </Field>
      <StepResponseConsume step={step} onPatchStep={onPatchStep} label="StepResponse consume" />
    </>
  );
}

function ForEachFields({ draft, step, onPatchStep }: { draft: TemplateDraft; step: StepDraft; onPatchStep: (patch: Partial<StepDraft>) => void }) {
  const lists = draft.steps.flatMap((writer) => writer.outputs
    .filter((entry) => entry.format.type === "list" && entry.name !== "")
    .map((entry) => ({ value: entry.name, label: `${entry.name} · ${entry.format.items?.type ?? "item"}` })));
  return (
    <Field label="Items">
      <Select className={styles.selectBox} value={step.items || null} options={lists}
        onChange={(items) => onPatchStep({ items })} placeholder="select list output" />
    </Field>
  );
}


export function BasicTab({ draft, step, isHuman, metadata, onPatchStep, ...context }: BasicTabProps) {
  const isForEach = step.type === "for_each";
  const [pendingType, setPendingType] = useState<StepDraft["type"] | null>(null);



  const [nameDraft, setNameDraft] = useState<string | null>(null);
  const nameValue = nameDraft ?? step.id;
  const nameConflict =
    nameDraft !== null && nameDraft !== step.id && draft.steps.some((item) => item.id === nameDraft);
  const commitName = () => {
    if (nameDraft === null) return;
    const next = nameDraft.trim();
    if (next !== step.id && next !== "" && !draft.steps.some((item) => item.id === next)) {
      onPatchStep({ id: next });
    }
    setNameDraft(null);
  };
  return (
    <div className={styles.tabBody}>
      <Field label="Name">
        <Input
          className={styles.box}
          value={nameValue}
          onChange={(id) => setNameDraft(id)}
          onBlur={commitName}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              commitName();
            }
          }}
          ariaLabel="step name"
          error={nameConflict ? "duplicate step id" : undefined}
        />
      </Field>
      <Field label="Type">
        {

}
        <Select
          className={styles.box}
          value={step.type}
          options={[
            { value: "agent", label: "agent" },
            { value: "human", label: "human" },
            { value: "loop_count_detector", label: "loop detector" },
            { value: "for_each", label: "for each" },
            { value: "auto_reply", label: "auto reply" },
            { value: "sub_template", label: "Sub-template" },
          ]}
          onChange={(key) => {






            const nextType = key as StepDraft["type"];
            if (nextType !== step.type && (nextType === "sub_template" || step.type === "sub_template")) {
              setPendingType(nextType);
              return;
            }
            onPatchStep({
              type: nextType,
              provider: nextType === "agent" ? (step.provider ?? "") : undefined,
              agent: null,
              thoughtLevel: null,
              model: null,
              providers: undefined,
              defaultValue: nextType === "human" ? step.defaultValue : null,


              inputPrompts: nextType === "human" ? step.inputPrompts : undefined,


              detector: nextType === "loop_count_detector" ? (step.detector ?? { watch: "", limit: 3 }) : step.detector,
              // auto_reply defaults (aligned with newStepDraft); values are kept
              // when switching away — serialization writes these two keys only
              // for the auto_reply type
              autoReply: nextType === "auto_reply" ? (step.autoReply ?? { maxReplyCount: 1, content: "" }) : step.autoReply,
            });
          }}
        />
      </Field>
      <ConfirmModal
        open={pendingType !== null}
        title="Change step type"
        confirmLabel="Change type"
        onClose={() => setPendingType(null)}
        onConfirm={() => {
          if (!pendingType) return;
          // Same field initialization as the direct switch path above: the
          // confirmed patch only carries {type}, so an auto_reply target
          // would otherwise serialize without its two required parameters.
          onPatchStep({
            type: pendingType,
            ...(pendingType === "auto_reply"
              ? { autoReply: step.autoReply ?? { maxReplyCount: 1, content: "" } }
              : {}),
          });
        }}
      >
        Changing the step type will remove settings that the new type does not support.
      </ConfirmModal>
      {step.type === "auto_reply" ? (
        <AutoReplyFields step={step} onPatchStep={onPatchStep} />
      ) : step.type === "sub_template" ? <SubTemplateFields {...context} draft={draft} step={step} onPatchStep={onPatchStep} /> : step.type === "loop_count_detector" ? (
        <LoopCheckFields draft={draft} step={step} onPatchStep={onPatchStep} />
      ) : isForEach ? (
        <ForEachFields draft={draft} step={step} onPatchStep={onPatchStep} />
      ) : (
      <Field label="Instruction">
        <PromptInput
          value={step.config}
          onChange={(config) => onPatchStep({ config })}
          ariaLabel="instruction"
          providers={metadata?.providers ?? []}
          activeProvider={step.provider}
        />
      </Field>
      )}

      {step.type === "agent" && (
        <>
          {


}
          <ProvidersSection step={step} metadata={metadata} onPatchStep={onPatchStep} />
          <Field label="Workdir">
            <Input
              className={styles.box}
              value={step.workdir ?? ""}
              onChange={(workdir) => onPatchStep({ workdir })}
              placeholder="inherit turn workdir"
              ariaLabel="workdir"
            />
          </Field>
          <Field label="Timeout (s)">
            <Input
              className={styles.box}
              value={step.timeoutSeconds?.toString() ?? ""}
              onChange={(text) => onPatchStep({ timeoutSeconds: parseOptionalPositiveNumber(text) })}
              placeholder="no limit"
              ariaLabel="step timeout seconds"
            />
          </Field>
        </>
      )}

      {isHuman && (
        <Field label="Default value">
          <Select
            className={styles.selectBox}
            value={step.defaultValue ?? null}
            options={[
              { value: "", label: "none" },
              ...step.outputs
                .filter((entry) => entry.format.type === "enum")
                .flatMap((entry) => (entry.format.values ?? []).map((value) => ({ value, label: value }))),
            ]}
            onChange={(value) => onPatchStep({ defaultValue: value || null })}
            placeholder="none"
          />
        </Field>
      )}

      {isHuman && firstEnumValues(step).length > 0 && (
        <Field label="Follow-up prompts">
          <div className={styles.followupList}>
            {firstEnumValues(step).map((value) => {
              const selected = Object.hasOwn(step.inputPrompts ?? {}, value);
              return (
                <div className={styles.followupRow} key={value}>
                <Chip
                  label={value}
                  selected={selected}
                  onClick={() => {
                    const next = { ...(step.inputPrompts ?? {}) };
                    if (selected) delete next[value];
                    else next[value] = "";
                    onPatchStep({ inputPrompts: next });
                  }}
                />
                <Input
                  className={styles.box}
                  value={step.inputPrompts?.[value] ?? ""}
                  onChange={(prompt) => onPatchStep({ inputPrompts: { ...(step.inputPrompts ?? {}), [value]: prompt } })}
                  placeholder={selected ? "required" : "type to enable"}
                  ariaLabel={`follow-up prompt for ${value}`}
                />
              </div>
              );
            })}
          </div>
        </Field>
      )}
    </div>
  );
}



function firstEnumValues(step: StepDraft): string[] {
  const entry = step.outputs.find((item) => item.format.type === "enum");
  return entry ? (entry.format.values ?? []) : [];
}



const EMPTY_CANDIDATE: ProviderCandidate = { provider: "" };



export function reorderCandidates(values: ProviderCandidate[], from: number, to: number): ProviderCandidate[] {
  if (from === to || from < 0 || to < 0 || from >= values.length || to >= values.length) return values;
  const next = [...values];
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
}

export interface ProvidersSectionProps {
  step: StepDraft;
  metadata: MetadataEnvelope | null;
  onPatchStep: (patch: Partial<StepDraft>) => void;
}






export function ProvidersSection({ step, metadata, onPatchStep }: ProvidersSectionProps) {
  const [dragIndex, setDragIndex] = useState<number | null>(null);
  const listMode = step.providers !== undefined && step.providers.length > 0;
  const rows: ProviderCandidate[] = listMode && step.providers ? step.providers : [];

  const writeRows = (next: ProviderCandidate[]) => onPatchStep({ providers: next });

  const patchRow = (index: number, patch: Partial<ProviderCandidate>) => {
    writeRows((step.providers ?? []).map((row, i) => (i === index ? patchProviderCandidate(row, patch) : row)));
  };

  const addRow = () => {
    if (listMode) {
      writeRows([...rows, { ...EMPTY_CANDIDATE }]);
      return;
    }


    writeRows([
      {
        provider: step.provider ?? "",
        agent: step.agent ?? null,
        model: step.model ?? null,
        thoughtLevel: step.thoughtLevel ?? null,
      },
      { ...EMPTY_CANDIDATE },
    ]);
  };

  const removeRow = (index: number) => {
    writeRows(rows.filter((_, i) => i !== index));
  };

  if (!listMode) {
    return (
      <>
        <Field label="Provider">
          {/* Switching provider also clears agent / thought / model: their
              option lists belong to the provider, and a stale value from
              another provider survives into the saved template and fails
              at startup (Issue #209; composer already resets the same way). */}
          <Select
            className={styles.selectBox}
            value={step.provider ?? null}
            options={providerOptions(metadata, step.provider)}
            onChange={(provider) =>
              onPatchStep({ provider, agent: null, thoughtLevel: null, model: null })
            }
            placeholder="required"
          />
        </Field>
        <Field label="Agent">
          <Select
            className={styles.selectBox}
            value={step.agent ?? null}
            options={agentOptions(metadata, step.provider, step.agent)}
            onChange={(agent) => onPatchStep({ agent })}
            placeholder="default"
          />
        </Field>
        <Field label="Thought">
          <Select
            className={styles.selectBox}
            value={step.thoughtLevel ?? null}
            options={thoughtOptions(metadata, step.provider, step.thoughtLevel)}
            onChange={(thoughtLevel) => onPatchStep({ thoughtLevel })}
            placeholder="default"
          />
        </Field>
        <Field label="Model">
          <Select
            className={styles.selectBox}
            value={step.model ?? null}
            options={modelOptions(metadata, step.provider, step.model)}
            onChange={(model) => onPatchStep({ model })}
            placeholder="default"
          />
        </Field>
        <Button variant="ghost" className={styles.addRule} onClick={addRow}>
          <Icon name="plus" size={11} /> Add provider
        </Button>
      </>
    );
  }

  return (
    <>
      <div className={styles.sectionTitle}>Providers · {rows.length}</div>
      {rows.map((row, index) => (
        <div
          key={index}
          className={`${styles.providerRow} ${dragIndex === index ? styles.providerDragging : ""}`}
          onDragOver={(event) => {
            if (dragIndex !== null) event.preventDefault();
          }}
          onDrop={(event) => {
            event.preventDefault();
            if (dragIndex !== null) {
              writeRows(reorderCandidates(rows, dragIndex, index));
              setDragIndex(null);
            }
          }}
        >
          <div className={styles.providerHead}>
            <span
              className={styles.providerGrip}
              draggable
              onDragStart={(event) => {
                setDragIndex(index);
                event.dataTransfer.effectAllowed = "move";

                event.dataTransfer.setData("text/plain", String(index));
              }}
              onDragEnd={() => setDragIndex(null)}
            >
              <Icon name="grip-vertical" size={11} />
            </span>
            <span>candidate {index + 1}</span>
            {index === 0 && <span className={styles.providerDefault}>default</span>}
            <IconButton icon="trash-2" size={11} label="remove candidate" onClick={() => removeRow(index)} />
          </div>
          <Field label="Provider">
            {/* Switching provider also clears agent / thought / model of this
                row: their option lists belong to the provider, and a stale
                value from another provider survives into the saved template
                and fails at startup (Issue #209; composer already resets the
                same way). */}
            <Select
              className={styles.selectBox}
              value={row.provider || null}
              options={providerOptions(metadata, row.provider)}
              onChange={(provider) => patchRow(index, { provider, agent: null, thoughtLevel: null, model: null })}
              placeholder="required"
            />
          </Field>
          <div className={styles.pair}>
            <Field label="Agent">
              <Select
                className={styles.selectBox}
                value={row.agent ?? null}
                options={agentOptions(metadata, row.provider, row.agent)}
                onChange={(agent) => patchRow(index, { agent })}
                placeholder="default"
              />
            </Field>
            <Field label="Thought">
              <Select
                className={styles.selectBox}
                value={row.thoughtLevel ?? null}
                options={thoughtOptions(metadata, row.provider, row.thoughtLevel)}
                onChange={(thoughtLevel) => patchRow(index, { thoughtLevel })}
                placeholder="default"
              />
            </Field>
          </div>
          <Field label="Model">
            <Select
              className={styles.selectBox}
              value={row.model ?? null}
              options={modelOptions(metadata, row.provider, row.model)}
              onChange={(model) => patchRow(index, { model })}
              placeholder="default"
            />
          </Field>
        </div>
      ))}
      <Button variant="ghost" className={styles.addRule} onClick={addRow}>
        <Icon name="plus" size={11} /> Add provider
      </Button>
    </>
  );
}

// ---------- I/O ----------

export interface IoTabProps extends SubTemplateContext {
  draft: TemplateDraft;
  step: StepDraft;
  isHuman: boolean;
  validationIssues?: readonly TemplateValidationIssue[];
  onPatchStep: (patch: Partial<StepDraft>) => void;
}



export function IoTab({ draft, step, isHuman, validationIssues = [], onPatchStep, ...context }: IoTabProps) {
  const patchOutputs = (outputs: OutputEntry[]) => onPatchStep({ outputs });
  const originalRequirementIsDeclared = hasDeclaredOriginalRequirement(draft);
  const patchEntry = (index: number, patch: Partial<OutputEntry>) => {
    patchOutputs(step.outputs.map((entry, i) => (i === index ? { ...entry, ...patch } : entry)));
  };
  const titleErrors: Record<string, string> = {};
  for (const issue of validationIssues) {
    const path = issue.path ?? [];
    const key = path[0] === "steps" && path[1] === step.id && path[2] === "extra_input_titles"
      ? path[3]
      : undefined;
    if (
      issue.severity !== "warning"
      && issue.field === "extra_input_titles"
      && typeof key === "string"
      && titleErrors[key] === undefined
    ) {
      titleErrors[key] = issue.message;
    }
  }

  return (
    <div className={styles.tabBody}>
      <div className={styles.additionalInputsSection}>
        <div className={styles.sectionTitle}>Additional inputs</div>
        <div className={styles.sectionHelp}>Inputs appear in the prompt from top to bottom.</div>
        <AdditionalInputsEditor
          draft={draft}
          excludeStepId={step.id}
          values={step.extraInputs}
          titles={step.extraInputTitles}
          titleErrors={titleErrors}
          onChange={(extraInputs, extraInputTitles) => onPatchStep({ extraInputs, extraInputTitles })}
        />
        {!originalRequirementIsDeclared && (
          <div className={styles.sectionHelp}>
            Select Original requirement to read the task&apos;s initial request.
          </div>
        )}
        <div className={styles.sectionHelp}>
          The current turn&apos;s startup input is delivered only to its starting execution.
        </div>
      </div>
      {step.type === "sub_template" && <SubTemplateFields {...context} mapping draft={draft} step={step} onPatchStep={onPatchStep} />}

      <div className={styles.sectionTitle}>{step.type === "sub_template" ? "Outputs" : isHuman ? "Outputs · enum only" : `Outputs · ${step.outputs.length}`}</div>
      {}
      <div className={styles.outputEntry} aria-label="builtin output entry">
        <div className={styles.builtinEntry}>
          <span className={styles.builtinName}>StepResponse</span>
          <span className={styles.builtinLock}>builtin</span>
        </div>
        <StepResponseConsume step={step} onPatchStep={onPatchStep} />
      </div>
      {step.outputs.map((entry, index) => (
        <OutputEntryEditor
          key={index}
          entry={entry}
          isHuman={isHuman}
          onPatch={(patch) => patchEntry(index, patch)}
          onRemove={() => patchOutputs(step.outputs.filter((_, i) => i !== index))}
        />
      ))}
      <Button variant="ghost" className={styles.addRule} onClick={() => patchOutputs([...step.outputs, { name: "", format: { type: "enum", values: [] }, updateMode: "overwrite" }])}>
        <Icon name="plus" size={11} /> Add output
      </Button>
    </div>
  );
}

const FORMAT_OPTIONS = [
  { value: "enum", label: "enum" },
  { value: "object", label: "object (fields)" },
  { value: "number", label: "number" },
  { value: "boolean", label: "boolean" },
  { value: "string", label: "string" },
  { value: "list", label: "list" },
];

const HUMAN_FORMAT_OPTIONS = FORMAT_OPTIONS.filter((option) => option.value === "enum");

function StepResponseConsume({ step, onPatchStep, label = "Consume" }: {
  step: StepDraft;
  onPatchStep: (patch: Partial<StepDraft>) => void;
  label?: string;
}) {
  return (
    <Field label={label}>
      <Segmented
        className={styles.seg}
        ariaLabel="StepResponse consume mode"
        items={[{ key: "always", label: "always" }, { key: "once", label: "once" }]}
        active={step.stepResponseConsume ?? "always"}
        onChange={(key) => onPatchStep({ stepResponseConsume: key === "once" ? "once" : "always" })}
      />
    </Field>
  );
}


function OutputEntryEditor({
  entry,
  isHuman,
  onPatch,
  onRemove,
}: {
  entry: OutputEntry;
  isHuman: boolean;
  onPatch: (patch: Partial<OutputEntry>) => void;
  onRemove: () => void;
}) {
  const formatType = entry.format.type;
  const patchFormat = (format: OutputEntry["format"]) => onPatch({ format });

  return (
    <div className={styles.outputEntry}>
      <div className={styles.entryHead}>
        <Input
          className={styles.box}
          value={entry.name}
          onChange={(name) => onPatch({ name })}
          placeholder="entry name"
          ariaLabel="output entry name"
        />
        <IconButton icon="trash-2" size={11} label="remove entry" onClick={onRemove} />
      </div>
      <Field label="Format">
        <Select
          className={styles.selectBox}
          value={formatType}
          options={isHuman ? HUMAN_FORMAT_OPTIONS : FORMAT_OPTIONS}
          onChange={(type) => {
            if (type === "enum") {
              patchFormat({ type: "enum", values: entry.format.type === "enum" ? entry.format.values : [] });
            } else if (type === "object") {
              patchFormat({ type: "object", fields: entry.format.type === "object" ? entry.format.fields : [] });
            } else {
              patchFormat({ type: type as FormatSchema["type"] });
            }
          }}
        />
      </Field>
      <FormatConstraintFields
        format={entry.format}
        onPatch={(patch) => {
          patchFormat({ ...entry.format, ...patch });
        }}
      />
      {}
      {!isHuman && (
        <Field label="Instruction">
          <Input
            className={styles.box}
            value={entry.format.instruction ?? ""}
            onChange={(text) =>
              patchFormat({ ...entry.format, instruction: text.trim() === "" ? undefined : text })
            }
            placeholder="extraction note for the formatter (optional)"
            ariaLabel="output entry format instruction"
          />
        </Field>
      )}
      <Field label="Update">
        <Segmented
          className={styles.seg}
          ariaLabel="output entry update mode"
          items={[
            { key: "overwrite", label: "overwrite" },
            { key: "append", label: "append" },
          ]}
          active={entry.updateMode}
          onChange={(key) => onPatch({ updateMode: key as OutputEntry["updateMode"] })}
        />
      </Field>
      <Field label="Consume">
        <Segmented
          className={styles.seg}
          ariaLabel="output entry consume mode"
          items={[
            { key: "always", label: "always" },
            { key: "once", label: "once" },
          ]}
          active={entry.consume ?? "always"}
          onChange={(key) =>
            onPatch({ consume: key === "once" ? "once" : undefined })
          }
        />
      </Field>
    </div>
  );
}


function FormatConstraintFields({ format, onPatch }: { format: FormatSchema; onPatch: (patch: Partial<FormatSchema>) => void }) {
  if (format.type === "enum") {
    return (
      <Field label="Values">
        <ListEditor values={format.values ?? []} onChange={(values) => onPatch({ values })} placeholder="value + ⏎ to add…" ariaLabel="enum values" />
      </Field>
    );
  }
  if (format.type === "object") {
    return (
      <Field label="Fields">
        <ListEditor values={format.fields ?? []} onChange={(fields) => onPatch({ fields })} placeholder="field + ⏎ to add…" ariaLabel="object fields" />
      </Field>
    );
  }
  if (format.type === "number") {
    return (
      <Field label="Min / max">
        <div className={styles.pair}>
          <Input
            className={styles.box}
            value={format.min?.toString() ?? ""}
            onChange={(text) => {
              onPatch({ min: text.trim() === "" ? null : parseLosslessNumber(text) });
            }}
            placeholder="min"
            ariaLabel="number min"
          />
          <Input
            className={styles.box}
            value={format.max?.toString() ?? ""}
            onChange={(text) => {
              onPatch({ max: text.trim() === "" ? null : parseLosslessNumber(text) });
            }}
            placeholder="max"
            ariaLabel="number max"
          />
        </div>
      </Field>
    );
  }
  if (format.type === "string") {
    return (
      <Field label="Max length">
        <Input
          className={styles.box}
          value={format.maxLength?.toString() ?? ""}
          onChange={(text) => {
            const value = parseOptionalInt(text);
            onPatch({ maxLength: value });
          }}
          placeholder="—"
          ariaLabel="string max length"
        />
      </Field>
    );
  }
  if (format.type === "list") {
    return (
      <>
        <Field label="Items">
          <Select
            className={styles.selectBox}
            value={format.items?.type ?? "string"}
            options={[
              { value: "string", label: "string" },
              { value: "number", label: "number" },
              { value: "boolean", label: "boolean" },
              { value: "enum", label: "enum" },
            ]}
            onChange={(type) => {
              if (type === "enum") {
                onPatch({ items: { type: "enum", values: format.items?.type === "enum" ? (format.items.values ?? []) : [] } });
              } else {
                onPatch({ items: { type: type as FormatSchema["type"] } });
              }
            }}
          />
        </Field>
        {format.items?.type === "enum" && (
          <ListEditor
            values={format.items.values ?? []}
            onChange={(values) => onPatch({ items: { type: "enum", values } })}
            placeholder="value + ⏎ to add…"
            ariaLabel="list item enum values"
          />
        )}
      </>
    );
  }
  return null;
}

// ---------- Advanced ----------

export interface AdvancedTabProps {
  step: StepDraft;
  onPatchStep: (patch: Partial<StepDraft>) => void;
}


export function AdvancedTab({ step, onPatchStep }: AdvancedTabProps) {
  return (
    <div className={styles.tabBody}>
      {step.type === "agent" && <Field label="Conversation">
        <Segmented className={styles.seg} ariaLabel="conversation scope"
          items={[{ key: "step", label: "Reuse" }, { key: "item", label: "Per item" }]}
          active={step.conversationScope ?? "step"}
          onChange={(key) => onPatchStep({ conversationScope: key as StepDraft["conversationScope"] })} />
      </Field>
      }
      <Field label="Join">
        <Segmented
          className={styles.seg}
          ariaLabel="join"
          items={[
            { key: "all", label: "all" },
            { key: "any", label: "any" },
          ]}
          active={step.join ?? "all"}
          onChange={(key) => onPatchStep({ join: key as StepDraft["join"] })}
        />
      </Field>
      <Field label="Mode">
        <Segmented
          className={styles.seg}
          ariaLabel="mode"
          items={[
            { key: "serial", label: "serial" },
            { key: "parallel", label: "parallel" },
          ]}
          active={step.mode ?? "serial"}
          onChange={(key) => onPatchStep({ mode: key as StepDraft["mode"] })}
        />
      </Field>
      {(step.type === "agent" || step.type === "sub_template") &&
      <Field label="Format retries">
        <Input
          className={styles.box}
          value={step.formatRetries?.toString() ?? ""}
          onChange={(text) => {
            if (text.trim() === "") {
              onPatchStep({ formatRetries: undefined });
              return;
            }
            const value = parseLosslessNumber(text);
            onPatchStep({
              formatRetries: typeof value === "number" && Number.isSafeInteger(value) && value >= 0
                ? value
                : text,
            });
          }}
          placeholder="1"
          ariaLabel="format retries"
        />
      </Field>
      }
      {step.type === "agent" && <Field label="On human request">
        <Segmented
          className={styles.seg}
          ariaLabel="on human request"
          items={[
            { key: "terminate", label: "terminate" },
            { key: "pause", label: "pause" },
          ]}
          active={step.onHumanRequest ?? "pause"}
          onChange={(key) => onPatchStep({ onHumanRequest: key as StepDraft["onHumanRequest"] })}
        />
      </Field>}
    </div>
  );
}
