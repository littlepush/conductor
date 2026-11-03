import { useState } from "react";

import { Button } from "../../../components/Button";
import { Icon } from "../../../components/icons";
import { IconButton } from "../../../components/IconButton";
import { InlineConfirm } from "../../../components/InlineConfirm";
import { Input } from "../../../components/Input";
import { Select } from "../../../components/Select";
import { Tabs } from "../../../components/Tabs";
import type { MetadataEnvelope } from "../../../lib/api/types";
import type { FormatSchema, StepDraft, TemplateDraft, TransitionDraft } from "./model";
import { transitionRowSummary } from "./model";
import { ListEditor } from "./ListEditor";
import { RuleEditor } from "./RuleEditor";
import { agentOptions, providerOptions, thoughtOptions } from "./options";
import styles from "./StepInspector.module.css";

// STEP INSPECTOR（S3.3.1 agent 全字段 / S3.3.2 human 差异定稿）：
// 画布右侧栏，BASIC / I/O / ROUTES 三页签。human 与 agent 的差异即显隐——
// TARGET（provider/agent/thought 禁声明）、ADVANCED 整组隐藏，I/O 里 json 契约
// 禁用、ON HUMAN REQUEST 与 FMT RETRY 隐藏，ROUTES 与 agent 一致。

export type InspectorTab = "basic" | "io" | "routes";

const INSPECTOR_TABS = [
  { key: "basic", label: "BASIC" },
  { key: "io", label: "I/O" },
  { key: "routes", label: "ROUTES" },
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
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const isHuman = step.type === "human";

  const outTransitions = draft.transitions.filter((transition) => transition.from === step.id);

  return (
    <div className={styles.inspector}>
      <div className={styles.head}>
        <span className={styles.headTitle}>
          STEP INSPECTOR <span className={styles.headType}>· type={step.type}</span>
        </span>
      </div>
      <Tabs className={styles.tabs} tabs={[...INSPECTOR_TABS]} active={tab} onChange={(key) => onTabChange(key as InspectorTab)} />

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
            step={step}
            isHuman={isHuman}
            transitions={outTransitions}
            stepIds={draft.steps.map((item) => item.id)}
            editingRuleId={editingRuleId}
            onEditRule={setEditingRuleId}
            onAddTransition={onAddTransition}
            onPatchTransition={onPatchTransition}
            onRemoveTransition={(id) => {
              onRemoveTransition(id);
              if (editingRuleId === id) setEditingRuleId(null);
            }}
          />
        )}
      </div>
    </div>
  );
}

// ---------- BASIC ----------

export interface BasicTabProps {
  step: StepDraft;
  isHuman: boolean;
  metadata: MetadataEnvelope | null;
  onPatchStep: (patch: Partial<StepDraft>) => void;
  confirmingDelete: boolean;
  onToggleConfirmDelete: () => void;
  onRemoveStep: () => void;
  /** 是否渲染底部 DELETE STEP 危险区（S3.3.1 解剖图不含，页内 Inspector 含）。 */
  showDangerZone?: boolean;
}

/** BASIC 页签内容（S3.3.1 解剖壳与页内 Inspector 共用）。 */
export function BasicTab({ step, isHuman, metadata, onPatchStep, confirmingDelete, onToggleConfirmDelete, onRemoveStep, showDangerZone = true }: BasicTabProps) {
  return (
    <div className={styles.tabBody}>
      <div className="text-section-title">STEP</div>
      <label className={styles.field}>
        <span className="text-field-label">NAME</span>
        <Input value={step.id} onChange={(id) => onPatchStep({ id })} ariaLabel="step name" />
      </label>
      <label className={styles.field}>
        <span className="text-field-label">TYPE</span>
        <Tabs
          fill
          tabs={[
            { key: "agent", label: "agent" },
            { key: "human", label: "human" },
          ]}
          active={step.type}
          onChange={(key) => onPatchStep({ type: key as StepDraft["type"] })}
        />
      </label>

      {isHuman && (
        <div className={styles.typeNote}>
          <div className={styles.typeNoteHead}>type=human → 以下整组隐藏</div>
          <div className="text-note">TARGET（provider/agent/thought 禁声明）</div>
        </div>
      )}

      {!isHuman && (
        <>
          <div className="text-section-title">TARGET</div>
          <label className={styles.field}>
            <span className="text-field-label">PROVIDER</span>
            <Select
              value={step.provider ?? null}
              options={providerOptions(metadata, step.provider)}
              onChange={(provider) => onPatchStep({ provider })}
              placeholder="required"
            />
          </label>
          <label className={styles.field}>
            <span className="text-field-label">AGENT</span>
            <Select
              value={step.agent ?? null}
              options={agentOptions(metadata, step.provider, step.agent)}
              onChange={(agent) => onPatchStep({ agent })}
              placeholder="default"
            />
          </label>
          <label className={styles.field}>
            <span className="text-field-label">THOUGHT</span>
            <Select
              value={step.thoughtLevel ?? null}
              options={thoughtOptions(metadata, step.provider)}
              onChange={(thoughtLevel) => onPatchStep({ thoughtLevel })}
              placeholder="default"
            />
          </label>
          <label className={styles.field}>
            <span className="text-field-label">WORKDIR</span>
            <Input
              value={step.workdir ?? ""}
              onChange={(workdir) => onPatchStep({ workdir })}
              placeholder="empty = inherit turn workdir"
              ariaLabel="workdir"
            />
          </label>
          <label className={styles.field}>
            <span className="text-field-label">TIMEOUT S</span>
            <Input
              value={step.timeoutSeconds?.toString() ?? ""}
              onChange={(text) => onPatchStep({ timeoutSeconds: parseOptionalInt(text) })}
              placeholder="empty = no limit"
              ariaLabel="step timeout seconds"
            />
          </label>

          <div className="text-section-title">ADVANCED</div>
          <label className={styles.field}>
            <span className="text-field-label">JOIN · 汇聚等待</span>
            <Tabs
              fill
              tabs={[
                { key: "all", label: "all" },
                { key: "any", label: "any" },
              ]}
              active={step.join ?? "all"}
              onChange={(key) => onPatchStep({ join: key as StepDraft["join"] })}
            />
          </label>
          <label className={styles.field}>
            <span className="text-field-label">MODE · 分流轮执行方式</span>
            <Tabs
              fill
              tabs={[
                { key: "serial", label: "serial" },
                { key: "parallel", label: "parallel" },
              ]}
              active={step.mode ?? "serial"}
              onChange={(key) => onPatchStep({ mode: key as StepDraft["mode"] })}
            />
          </label>
          <label className={styles.field}>
            <span className="text-field-label">FMT RETRY · 格式修复重试 0-2</span>
            <Input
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
          </label>
        </>
      )}

      {isHuman && (
        <>
          <div className="text-section-title">WAIT</div>
          <label className={styles.field}>
            <span className="text-field-label">TIMEOUT S</span>
            <Input
              value={step.timeoutSeconds?.toString() ?? ""}
              onChange={(text) => onPatchStep({ timeoutSeconds: parseOptionalInt(text) })}
              placeholder="empty = no limit"
              ariaLabel="human step timeout seconds"
            />
            <span className={`text-note ${styles.hint}`}>超时 → job cancelled · 转移按 status=cancelled 路由（降级/自动终止）</span>
          </label>
        </>
      )}

      {showDangerZone && (
        <div className={styles.dangerZone}>
          {confirmingDelete ? (
            <InlineConfirm label="delete step?" onYes={onRemoveStep} onNo={onToggleConfirmDelete} />
          ) : (
            <Button variant="danger" onClick={onToggleConfirmDelete}>
              <Icon name="trash-2" size={11} /> DELETE STEP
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
      <div className="text-section-title">INSTRUCTION · config (required)</div>
      <textarea
        className={styles.textarea}
        value={step.config}
        rows={3}
        onChange={(event) => onPatchStep({ config: event.target.value })}
        aria-label="instruction"
      />
      <div className={`text-note ${styles.hint}`}>唯一提示词内容 · 不支持变量引用 · 拼接结构见 templates.md §3</div>

      <div className="text-section-title">INPUTS · extra_inputs</div>
      <div className={`text-note ${styles.hint}`}>KEYS（must have a writer · path-required）</div>
      <ListEditor
        values={step.extraInputs}
        onChange={(extraInputs) => onPatchStep({ extraInputs })}
        ariaLabel="extra inputs"
      />

      <div className="text-section-title">{isHuman ? "OUTPUT CONTRACT · marker only" : "OUTPUT CONTRACT · output"}</div>
      <label className={styles.field}>
        <span className="text-field-label">TYPE</span>
        <Tabs
          fill
          tabs={[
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
      </label>
      {output !== null && (
        <>
          <label className={styles.field}>
            <span className="text-field-label">NAME</span>
            <Input value={output.name} onChange={(name) => patchOutput({ name })} ariaLabel="contract name" />
          </label>
          {output.kind === "marker" ? (
            <>
              <div className={`text-note ${styles.hint}`}>PATTERN · enum values（stored |-separated）</div>
              <ListEditor
                values={output.pattern}
                onChange={(pattern) => patchOutput({ pattern })}
                placeholder="value + ⏎ to add…"
                ariaLabel="marker pattern"
              />
            </>
          ) : (
            <>
              <div className={`text-note ${styles.hint}`}>FIELDS（[] 后缀 = 清单字段）</div>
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
        {isHuman ? "json 对人工提交无意义 · 未声明契约则不允许提交 verdict（400）" : "json 型时 PATTERN 换为 FIELDS 列表（[] 后缀 = 清单字段）"}
      </div>

      <div className="text-section-title">ARTIFACT · optional</div>
      <label className={styles.field}>
        <span className="text-field-label">NAME</span>
        <Input
          value={artifact?.name ?? ""}
          onChange={(name) =>
            onPatchStep({
              artifact: artifact === null ? { name, updateMode: "overwrite", format: null } : { ...artifact, name },
            })
          }
          placeholder="key（模板内唯一）"
          ariaLabel="artifact name"
        />
      </label>
      {artifact !== null && (
        <>
          <label className={styles.field}>
            <span className="text-field-label">UPDATE</span>
            <Tabs
              fill
              tabs={[
                { key: "overwrite", label: "overwrite" },
                { key: "append", label: "append" },
              ]}
              active={artifact.updateMode}
              onChange={(key) => onPatchStep({ artifact: { ...artifact, updateMode: key as "overwrite" | "append" } })}
            />
          </label>
          <label className={styles.field}>
            <span className="text-field-label">FORMAT</span>
            <Tabs
              fill
              tabs={[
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
          </label>
          {format !== null && <FormatFields format={format} onPatch={patchFormat} />}
        </>
      )}

      {!isHuman ? (
        <>
          <div className="text-section-title">ON HUMAN REQUEST</div>
          <label className={styles.field}>
            <span className="text-field-label">ACTION</span>
            <Tabs
              fill
              tabs={[
                { key: "terminate", label: "terminate" },
                { key: "pause", label: "pause" },
              ]}
              active={step.onHumanRequest ?? "terminate"}
              onChange={(key) => onPatchStep({ onHumanRequest: key as StepDraft["onHumanRequest"] })}
            />
          </label>
          <label className={styles.field}>
            <span className="text-field-label">MAX REQ · 提问次数上限 1-10</span>
            <Input
              value={step.maxHumanRequests?.toString() ?? ""}
              onChange={(text) => {
                const value = parseOptionalInt(text);
                onPatchStep({ maxHumanRequests: value === null ? undefined : Math.min(value, 10) });
              }}
              placeholder="3"
              ariaLabel="max human requests"
            />
            <span className={`text-note ${styles.hint}`}>1-10 · 仅 pause 生效 · human 步骤无此组</span>
          </label>
        </>
      ) : (
        <div className={styles.typeNote}>
          <div className={styles.typeNoteHead}>type=human → 以下整组隐藏</div>
          <div className="text-note">ON HUMAN REQUEST（本就等人）· FMT RETRY（无格式修复 · verdict 直接取自提交）</div>
        </div>
      )}
    </div>
  );
}

/** format schema 按类型的约束控件（S3.3.1：number→min/max · string→max_length · list→items+min/max_items · boolean→无）。 */
function FormatFields({ format, onPatch }: { format: FormatSchema; onPatch: (patch: Partial<FormatSchema>) => void }) {
  return (
    <>
      <label className={styles.field}>
        <span className="text-field-label">SCHEMA</span>
        <Select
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
      </label>
      {format.type === "enum" && (
        <>
          <div className={`text-note ${styles.hint}`}>VALUES（enum: required, non-empty, unique）</div>
          <ListEditor
            values={format.values ?? []}
            onChange={(values) => onPatch({ values })}
            placeholder="value + ⏎ to add…"
            ariaLabel="enum values"
          />
        </>
      )}
      {format.type === "number" && (
        <div className={styles.fieldPair}>
          <label className={styles.field}>
            <span className="text-field-label">MIN</span>
            <Input
              value={format.min?.toString() ?? ""}
              onChange={(text) => {
                const value = Number(text);
                onPatch({ min: text.trim() === "" || Number.isNaN(value) ? null : value });
              }}
              placeholder="—"
              ariaLabel="number min"
            />
          </label>
          <label className={styles.field}>
            <span className="text-field-label">MAX</span>
            <Input
              value={format.max?.toString() ?? ""}
              onChange={(text) => {
                const value = Number(text);
                onPatch({ max: text.trim() === "" || Number.isNaN(value) ? null : value });
              }}
              placeholder="—"
              ariaLabel="number max"
            />
          </label>
        </div>
      )}
      {format.type === "string" && (
        <label className={styles.field}>
          <span className="text-field-label">MAX LENGTH · 1-65536</span>
          <Input
            value={format.maxLength?.toString() ?? ""}
            onChange={(text) => {
              const value = parseOptionalInt(text);
              onPatch({ maxLength: value === null ? null : Math.min(value, 65536) });
            }}
            placeholder="—"
            ariaLabel="string max length"
          />
        </label>
      )}
      {format.type === "list" && (
        <>
          <label className={styles.field}>
            <span className="text-field-label">ITEMS · 元素类型（只允许标量）</span>
            <Select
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
          </label>
          {format.items?.type === "enum" && (
            <ListEditor
              values={format.items.values ?? []}
              onChange={(values) => onPatch({ items: { type: "enum", values } })}
              placeholder="value + ⏎ to add…"
              ariaLabel="list item enum values"
            />
          )}
          <div className={styles.fieldPair}>
            <label className={styles.field}>
              <span className="text-field-label">MIN ITEMS</span>
              <Input
                value={format.minItems?.toString() ?? ""}
                onChange={(text) => onPatch({ minItems: parseOptionalInt(text) })}
                placeholder="—"
                ariaLabel="list min items"
              />
            </label>
            <label className={styles.field}>
              <span className="text-field-label">MAX ITEMS</span>
              <Input
                value={format.maxItems?.toString() ?? ""}
                onChange={(text) => onPatch({ maxItems: parseOptionalInt(text) })}
                placeholder="—"
                ariaLabel="list max items"
              />
            </label>
          </div>
        </>
      )}
      <div className={`text-note ${styles.hint}`}>
        schema 类型决定约束控件：number→min/max · string→max_length · list→items+min/max_items · boolean→无
      </div>
    </>
  );
}

// ---------- ROUTES ----------

export interface RoutesTabProps {
  step: StepDraft;
  isHuman: boolean;
  transitions: TransitionDraft[];
  stepIds: string[];
  editingRuleId: string | null;
  onEditRule: (id: string | null) => void;
  onAddTransition: () => void;
  onPatchTransition: (id: string, patch: Partial<TransitionDraft>) => void;
  onRemoveTransition: (id: string) => void;
}

/** ROUTES 页签内容（S3.3.1 / S3.3.2 解剖壳与页内 Inspector 共用）。 */
export function RoutesTab({
  step,
  isHuman,
  transitions,
  stepIds,
  editingRuleId,
  onEditRule,
  onAddTransition,
  onPatchTransition,
  onRemoveTransition,
}: RoutesTabProps) {
  return (
    <div className={styles.tabBody}>
      {isHuman && (
        <div className={styles.typeNote}>
          <div className={styles.typeNoteHead}>与 agent 一致</div>
          <div className="text-note">verdict marker 值 → 路由规则 · 界面与 agent 相同 · 见 S3.3.1 ROUTES 列</div>
        </div>
      )}
      <div className="text-section-title">TRANSITIONS OUT · {transitions.length}</div>
      <div className={styles.ruleList}>
        {transitions.map((transition) => (
          <div key={transition.id} className={styles.ruleRow}>
            <span className={styles.ruleSummary}>{transitionRowSummary(transition)}</span>
            <span className={styles.ruleActions}>
              <IconButton
                icon="pencil"
                size={12}
                label="edit rule"
                onClick={() => onEditRule(editingRuleId === transition.id ? null : transition.id)}
              />
            </span>
            {editingRuleId === transition.id && (
              <RuleEditor
                transition={transition}
                fromStep={step}
                stepIds={stepIds.filter((id) => id !== step.id)}
                onPatch={(patch) => onPatchTransition(transition.id, patch)}
                onRemove={() => onRemoveTransition(transition.id)}
                onClose={() => onEditRule(null)}
              />
            )}
          </div>
        ))}
        <button type="button" className={styles.addRule} onClick={onAddTransition}>
          <Icon name="plus" size={11} /> ADD RULE
        </button>
      </div>
      <div className={`text-note ${styles.hint}`}>规则自上而下首个命中生效 · otherwise 为兜底出口 · ⟳n = 回边迭代上限</div>
    </div>
  );
}
