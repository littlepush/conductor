import { useRef, useState } from "react";

import { Button } from "../../../components/Button";
import { Icon } from "../../../components/icons";
import { IconButton } from "../../../components/IconButton";
import { InlineConfirm } from "../../../components/InlineConfirm";
import { Input } from "../../../components/Input";
import { Segmented } from "../../../components/Segmented";
import { Select } from "../../../components/Select";
import { Tabs } from "../../../components/Tabs";
import type { MetadataEnvelope } from "../../../lib/api/types";
import type { FormatSchema, StepDraft, TemplateDraft, TransitionDraft } from "./model";
import { transitionRowSummary } from "./model";
import { ListEditor } from "./ListEditor";
import { RuleEditor } from "./RuleEditor";
import { agentOptions, providerOptions, thoughtOptions } from "./options";
import styles from "./StepInspector.module.css";

// STEP INSPECTOR（2026-11-06 重设计）：画布右侧栏，Basic / I/O / Routes 三等分页签。
// 字段行 = 左标签（72px）+ 右控件（填满、34px 高、左边缘一条直线）；互斥取值用
// Segmented（S0.3：设置项取值），页签用 Tabs。human 与 agent 的差异即显隐——
// Target（provider/agent/thought 禁声明）、Advanced 整组隐藏，I/O 里 json 契约
// 禁用、On human request 与 Fmt retry 隐藏，Routes 与 agent 一致。
// 规则编辑浮层挂在面板根（不再锚定滚动区内的行），左右各留 8px，避免被裁切
// （Issue #67）。

export type InspectorTab = "basic" | "io" | "routes";

const INSPECTOR_TABS = [
  { key: "basic", label: "Basic" },
  { key: "io", label: "I/O" },
  { key: "routes", label: "Routes" },
] as const;

export interface StepInspectorProps {
  draft: TemplateDraft;
  step: StepDraft;
  tab: InspectorTab;
  onTabChange: (tab: InspectorTab) => void;
  metadata: MetadataEnvelope | null;
  onPatchStep: (patch: Partial<StepDraft>) => void;
  onRemoveStep: () => void;
  onAddTransition: () => void;
  onPatchTransition: (id: string, patch: Partial<TransitionDraft>) => void;
  onRemoveTransition: (id: string) => void;
}

/** 正整数输入解析：空串 = null（不限制 / 缺省），非法 = null。 */
function parseOptionalInt(text: string): number | null {
  if (text.trim() === "") return null;
  const value = Number(text);
  return Number.isInteger(value) && value > 0 ? value : null;
}

export function StepInspector({
  draft,
  step,
  tab,
  onTabChange,
  metadata,
  onPatchStep,
  onRemoveStep,
  onAddTransition,
  onPatchTransition,
  onRemoveTransition,
}: StepInspectorProps) {
  const [editingRuleId, setEditingRuleId] = useState<string | null>(null);
  const [editorRect, setEditorRect] = useState<{ top: number; maxHeight: number }>({ top: 8, maxHeight: 480 });
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const panelRef = useRef<HTMLDivElement>(null);
  const isHuman = step.type === "human";

  const outTransitions = draft.transitions.filter((transition) => transition.from === step.id);
  const editingTransition = outTransitions.find((transition) => transition.id === editingRuleId) ?? null;

  /** 打开 / 关闭规则编辑浮层；anchorBottom 是被点行相对视口的底边，换算成面板内偏移。 */
  const openRuleEditor = (id: string | null, anchorBottom?: number) => {
    setEditingRuleId(id);
    if (id !== null && panelRef.current) {
      const panelRect = panelRef.current.getBoundingClientRect();
      // 浮层至少留 128px 可见高度，行太靠下时顶边往上收
      const top = Math.max(8, Math.min(anchorBottom !== undefined ? anchorBottom - panelRect.top + 4 : 8, panelRect.height - 128 - 8));
      setEditorRect({ top, maxHeight: panelRect.height - top - 8 });
    }
  };

  return (
    <div ref={panelRef} className={styles.inspector}>
      <div className={styles.head}>
        <span className={styles.headTitle}>
          Step inspector <span className={styles.headType}>· type={step.type}</span>
        </span>
      </div>
      <div className={styles.tabsWrap}>
        <Tabs fill tabs={[...INSPECTOR_TABS]} active={tab} onChange={(key) => onTabChange(key as InspectorTab)} />
      </div>

      <div className={`${styles.body} overlay-scroll`}>
        {tab === "basic" && (
          <BasicTab
            step={step}
            isHuman={isHuman}
            metadata={metadata}
            onPatchStep={onPatchStep}
            confirmingDelete={confirmingDelete}
            onToggleConfirmDelete={() => setConfirmingDelete((value) => !value)}
            onRemoveStep={() => {
              onRemoveStep();
              setConfirmingDelete(false);
            }}
          />
        )}
        {tab === "io" && <IoTab step={step} isHuman={isHuman} onPatchStep={onPatchStep} />}
        {tab === "routes" && (
          <RoutesTab
            isHuman={isHuman}
            transitions={outTransitions}
            editingRuleId={editingRuleId}
            onEditRule={openRuleEditor}
            onAddTransition={onAddTransition}
          />
        )}
      </div>

      {tab === "routes" && editingTransition && (
        <RuleEditor
          top={editorRect.top}
          maxHeight={editorRect.maxHeight}
          transition={editingTransition}
          fromStep={step}
          stepIds={draft.steps.map((item) => item.id).filter((id) => id !== step.id)}
          onPatch={(patch) => onPatchTransition(editingTransition.id, patch)}
          onRemove={() => {
            onRemoveTransition(editingTransition.id);
            setEditingRuleId(null);
          }}
          onClose={() => setEditingRuleId(null)}
        />
      )}
    </div>
  );
}

// ---------- 共享表单元件 ----------

export interface FieldProps {
  label: string;
  /** 标签下方的短注记（如 0-2 · default 1）。 */
  note?: string;
  /** 控件下方通栏的长说明。 */
  hint?: string;
  children: React.ReactNode;
}

/** 两列字段行：左标签（72px）+ 右控件（填满）。 */
export function Field({ label, note, hint, children }: FieldProps) {
  return (
    <div className={styles.field}>
      <span className={styles.labelCell}>
        <span className={styles.label}>{label}</span>
        {note ? <span className={styles.labelNote}>{note}</span> : null}
      </span>
      {children}
      {hint ? <span className={`text-note ${styles.fieldHint}`}>{hint}</span> : null}
    </div>
  );
}

// ---------- Basic ----------

export interface BasicTabProps {
  step: StepDraft;
  isHuman: boolean;
  metadata: MetadataEnvelope | null;
  onPatchStep: (patch: Partial<StepDraft>) => void;
  confirmingDelete: boolean;
  onToggleConfirmDelete: () => void;
  onRemoveStep: () => void;
  /** 是否渲染底部 Delete step 危险区（S3.3.1 解剖图不含，页内 Inspector 含）。 */
  showDangerZone?: boolean;
}

/** Basic 页签内容（S3.3.1 解剖壳与页内 Inspector 共用）。 */
export function BasicTab({ step, isHuman, metadata, onPatchStep, confirmingDelete, onToggleConfirmDelete, onRemoveStep, showDangerZone = true }: BasicTabProps) {
  return (
    <div className={styles.tabBody}>
      <div className={styles.sectionTitle}>Step</div>
      <Field label="Name">
        <Input className={styles.box} value={step.id} onChange={(id) => onPatchStep({ id })} ariaLabel="step name" />
      </Field>
      <Field label="Type">
        <Segmented
          className={styles.seg}
          ariaLabel="step type"
          items={[
            { key: "agent", label: "agent" },
            { key: "human", label: "human" },
          ]}
          active={step.type}
          onChange={(key) => onPatchStep({ type: key as StepDraft["type"] })}
        />
      </Field>

      {isHuman && (
        <div className={styles.typeNote}>
          <div className={styles.typeNoteHead}>type=human → the groups below are hidden</div>
          <div className="text-note">Target (provider/agent/thought must not be declared)</div>
        </div>
      )}

      {!isHuman && (
        <>
          <div className={styles.sectionTitle}>Target</div>
          <Field label="Provider">
            <Select
              className={styles.selectBox}
              value={step.provider ?? null}
              options={providerOptions(metadata, step.provider)}
              onChange={(provider) => onPatchStep({ provider })}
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
              options={thoughtOptions(metadata, step.provider)}
              onChange={(thoughtLevel) => onPatchStep({ thoughtLevel })}
              placeholder="default"
            />
          </Field>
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
              onChange={(text) => onPatchStep({ timeoutSeconds: parseOptionalInt(text) })}
              placeholder="no limit"
              ariaLabel="step timeout seconds"
            />
          </Field>

          <div className={styles.sectionTitle}>Advanced</div>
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
          <Field label="Fmt retry" note="0-2 · default 1">
            <Input
              className={styles.box}
              value={step.formatRetries?.toString() ?? ""}
              onChange={(text) => {
                if (text.trim() === "") {
                  onPatchStep({ formatRetries: undefined });
                  return;
                }
                const value = Number(text);
                if (Number.isInteger(value) && value >= 0 && value <= 2) {
                  onPatchStep({ formatRetries: value });
                }
              }}
              placeholder="1"
              ariaLabel="format retries"
            />
          </Field>
        </>
      )}

      {isHuman && (
        <>
          <div className={styles.sectionTitle}>Wait</div>
          <Field
            label="Timeout (s)"
            hint="on timeout the job is cancelled · transitions route on status=cancelled"
          >
            <Input
              className={styles.box}
              value={step.timeoutSeconds?.toString() ?? ""}
              onChange={(text) => onPatchStep({ timeoutSeconds: parseOptionalInt(text) })}
              placeholder="no limit"
              ariaLabel="human step timeout seconds"
            />
          </Field>
        </>
      )}

      {showDangerZone && (
        <div className={styles.dangerZone}>
          {confirmingDelete ? (
            <InlineConfirm label="delete step?" onYes={onRemoveStep} onNo={onToggleConfirmDelete} />
          ) : (
            <Button variant="danger" onClick={onToggleConfirmDelete}>
              <Icon name="trash-2" size={11} /> Delete step
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

// ---------- I/O ----------

export interface IoTabProps {
  step: StepDraft;
  isHuman: boolean;
  onPatchStep: (patch: Partial<StepDraft>) => void;
}

/** I/O 页签内容（S3.3.1 / S3.3.2 解剖壳与页内 Inspector 共用）。 */
export function IoTab({ step, isHuman, onPatchStep }: IoTabProps) {
  const output = step.output;
  const artifact = step.artifact;
  const format = artifact?.format ?? null;

  const patchOutput = (patch: Partial<NonNullable<StepDraft["output"]>>) => {
    if (output === null) return;
    onPatchStep({ output: { ...output, ...patch } as StepDraft["output"] });
  };

  const patchFormat = (patch: Partial<FormatSchema>) => {
    if (artifact === null) return;
    onPatchStep({ artifact: { ...artifact, format: { type: "enum", ...(format ?? {}), ...patch } as FormatSchema } });
  };

  return (
    <div className={styles.tabBody}>
      <div className={styles.sectionTitle}>Instruction · config (required)</div>
      <textarea
        className={styles.textarea}
        value={step.config}
        rows={3}
        onChange={(event) => onPatchStep({ config: event.target.value })}
        aria-label="instruction"
      />
      <div className={`text-note ${styles.hint}`}>the only prompt text · no variable references · assembly: templates.md §3</div>

      <div className={styles.sectionTitle}>Inputs · extra_inputs</div>
      <div className={`text-note ${styles.hint}`}>keys (must have a writer · path-required)</div>
      <ListEditor
        values={step.extraInputs}
        onChange={(extraInputs) => onPatchStep({ extraInputs })}
        ariaLabel="extra inputs"
      />

      <div className={styles.sectionTitle}>{isHuman ? "Output contract · marker only" : "Output contract · output"}</div>
      <Field label="Type">
        <Segmented
          className={styles.seg}
          ariaLabel="output type"
          items={[
            { key: "none", label: "none" },
            { key: "marker", label: "marker" },
            ...(isHuman ? [] : [{ key: "json", label: "json" }]),
          ]}
          active={output === null ? "none" : output.kind}
          onChange={(key) => {
            if (key === "none") {
              onPatchStep({ output: null });
            } else if (key === "marker") {
              onPatchStep({ output: { kind: "marker", name: output?.name ?? "verdict", pattern: output?.kind === "marker" ? output.pattern : [] } });
            } else {
              onPatchStep({ output: { kind: "json", name: output?.name ?? "result", fields: output?.kind === "json" ? output.fields : [] } });
            }
          }}
        />
      </Field>
      {output !== null && (
        <>
          <Field label="Name">
            <Input className={styles.box} value={output.name} onChange={(name) => patchOutput({ name })} ariaLabel="contract name" />
          </Field>
          {output.kind === "marker" ? (
            <>
              <div className={`text-note ${styles.hint}`}>pattern · enum values (stored |-separated)</div>
              <ListEditor
                values={output.pattern}
                onChange={(pattern) => patchOutput({ pattern })}
                placeholder="value + ⏎ to add…"
                ariaLabel="marker pattern"
              />
            </>
          ) : (
            <>
              <div className={`text-note ${styles.hint}`}>fields ([] suffix = list field)</div>
              <ListEditor
                values={output.fields}
                onChange={(fields) => patchOutput({ fields })}
                placeholder="field + ⏎ to add…"
                ariaLabel="json fields"
              />
            </>
          )}
        </>
      )}
      <div className={`text-note ${styles.hint}`}>
        {isHuman
          ? "json is meaningless for human submissions · without a contract, verdict submissions are rejected (400)"
          : "with json, the pattern list becomes a fields list ([] suffix = list field)"}
      </div>

      <div className={styles.sectionTitle}>Artifact · optional</div>
      <Field label="Name">
        <Input
          className={styles.box}
          value={artifact?.name ?? ""}
          onChange={(name) =>
            onPatchStep({
              artifact: artifact === null ? { name, updateMode: "overwrite", format: null } : { ...artifact, name },
            })
          }
          placeholder="unique key in this template"
          ariaLabel="artifact name"
        />
      </Field>
      {artifact !== null && (
        <>
          <Field label="Update">
            <Segmented
              className={styles.seg}
              ariaLabel="artifact update mode"
              items={[
                { key: "overwrite", label: "overwrite" },
                { key: "append", label: "append" },
              ]}
              active={artifact.updateMode}
              onChange={(key) => onPatchStep({ artifact: { ...artifact, updateMode: key as "overwrite" | "append" } })}
            />
          </Field>
          <Field label="Format">
            <Segmented
              className={styles.seg}
              ariaLabel="artifact format"
              items={[
                { key: "none", label: "none" },
                { key: "schema", label: "schema" },
              ]}
              active={format === null ? "none" : "schema"}
              onChange={(key) =>
                onPatchStep({
                  artifact: { ...artifact, format: key === "schema" ? { type: "enum", values: [] } : null },
                })
              }
            />
          </Field>
          {format !== null && <FormatFields format={format} onPatch={patchFormat} />}
        </>
      )}

      {!isHuman ? (
        <>
          <div className={styles.sectionTitle}>On human request</div>
          <Field label="Action">
            <Segmented
              className={styles.seg}
              ariaLabel="on human request"
              items={[
                { key: "terminate", label: "terminate" },
                { key: "pause", label: "pause" },
              ]}
              active={step.onHumanRequest ?? "terminate"}
              onChange={(key) => onPatchStep({ onHumanRequest: key as StepDraft["onHumanRequest"] })}
            />
          </Field>
        </>
      ) : (
        <div className={styles.typeNote}>
          <div className={styles.typeNoteHead}>type=human → the groups below are hidden</div>
          <div className="text-note">On human request (already waiting for a human) · Fmt retry (no format repair · verdict comes from the submission)</div>
        </div>
      )}
    </div>
  );
}

/** format schema 按类型的约束控件（S3.3.1：number→min/max · string→max_length · list→items+min/max_items · boolean→无）。 */
function FormatFields({ format, onPatch }: { format: FormatSchema; onPatch: (patch: Partial<FormatSchema>) => void }) {
  return (
    <>
      <Field label="Schema">
        <Select
          className={styles.selectBox}
          value={format.type}
          options={[
            { value: "enum", label: "enum" },
            { value: "number", label: "number" },
            { value: "boolean", label: "boolean" },
            { value: "string", label: "string" },
            { value: "list", label: "list" },
          ]}
          onChange={(type) => {
            const base: FormatSchema = { type: type as FormatSchema["type"] };
            onPatch(base);
          }}
        />
      </Field>
      {format.type === "enum" && (
        <>
          <div className={`text-note ${styles.hint}`}>values (enum: required, non-empty, unique)</div>
          <ListEditor
            values={format.values ?? []}
            onChange={(values) => onPatch({ values })}
            placeholder="value + ⏎ to add…"
            ariaLabel="enum values"
          />
        </>
      )}
      {format.type === "number" && (
        <Field label="Min / max">
          <div className={styles.pair}>
            <Input
              className={styles.box}
              value={format.min?.toString() ?? ""}
              onChange={(text) => {
                const value = Number(text);
                onPatch({ min: text.trim() === "" || Number.isNaN(value) ? null : value });
              }}
              placeholder="min"
              ariaLabel="number min"
            />
            <Input
              className={styles.box}
              value={format.max?.toString() ?? ""}
              onChange={(text) => {
                const value = Number(text);
                onPatch({ max: text.trim() === "" || Number.isNaN(value) ? null : value });
              }}
              placeholder="max"
              ariaLabel="number max"
            />
          </div>
        </Field>
      )}
      {format.type === "string" && (
        <Field label="Max length" note="1-65536">
          <Input
            className={styles.box}
            value={format.maxLength?.toString() ?? ""}
            onChange={(text) => {
              const value = parseOptionalInt(text);
              onPatch({ maxLength: value === null ? null : Math.min(value, 65536) });
            }}
            placeholder="—"
            ariaLabel="string max length"
          />
        </Field>
      )}
      {format.type === "list" && (
        <>
          <Field label="Items" note="scalar types only">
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
          <Field label="Min / max items">
            <div className={styles.pair}>
              <Input
                className={styles.box}
                value={format.minItems?.toString() ?? ""}
                onChange={(text) => onPatch({ minItems: parseOptionalInt(text) })}
                placeholder="min"
                ariaLabel="list min items"
              />
              <Input
                className={styles.box}
                value={format.maxItems?.toString() ?? ""}
                onChange={(text) => onPatch({ maxItems: parseOptionalInt(text) })}
                placeholder="max"
                ariaLabel="list max items"
              />
            </div>
          </Field>
        </>
      )}
      <div className={`text-note ${styles.hint}`}>
        schema type picks the constraint controls: number → min/max · string → max length · list → items + min/max items · boolean → none
      </div>
    </>
  );
}

// ---------- Routes ----------

export interface RoutesTabProps {
  isHuman: boolean;
  transitions: TransitionDraft[];
  editingRuleId: string | null;
  /** 打开规则编辑浮层；anchorBottom = 被点行相对视口的底边（用于浮层对齐触发位置）。 */
  onEditRule: (id: string | null, anchorBottom?: number) => void;
  onAddTransition: () => void;
}

/** Routes 页签内容（S3.3.1 / S3.3.2 解剖壳与页内 Inspector 共用）。
    规则编辑浮层不再渲染在行内——由 StepInspector 挂到面板根（Issue #67 裁切修复）。 */
export function RoutesTab({
  isHuman,
  transitions,
  editingRuleId,
  onEditRule,
  onAddTransition,
}: RoutesTabProps) {
  return (
    <div className={styles.tabBody}>
      {isHuman && (
        <div className={styles.typeNote}>
          <div className={styles.typeNoteHead}>same as agent</div>
          <div className="text-note">verdict marker values drive routing · same UI as agent · see S3.3.1 Routes</div>
        </div>
      )}
      <div className={styles.sectionTitle}>Transitions out · {transitions.length}</div>
      <div className={styles.ruleList}>
        {transitions.map((transition) => (
          <div key={transition.id} className={`${styles.ruleRow} ${editingRuleId === transition.id ? styles.editing : ""}`}>
            <span className={styles.ruleSummary}>{transitionRowSummary(transition)}</span>
            <span className={styles.ruleActions}>
              <IconButton
                icon="pencil"
                size={12}
                label="edit rule"
                onClick={(event) =>
                  onEditRule(
                    editingRuleId === transition.id ? null : transition.id,
                    event.currentTarget.closest(`.${styles.ruleRow}`)?.getBoundingClientRect().bottom,
                  )
                }
              />
            </span>
          </div>
        ))}
        <button type="button" className={styles.addRule} onClick={onAddTransition}>
          <Icon name="plus" size={11} /> Add rule
        </button>
      </div>
      <div className={`text-note ${styles.hint}`}>first match wins · otherwise = fallback exit · ⟳n = loop-back limit</div>
    </div>
  );
}
