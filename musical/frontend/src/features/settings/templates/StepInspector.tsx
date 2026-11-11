import { useState } from "react";

import { Button } from "../../../components/Button";
import { ConfirmModal } from "../../../components/ConfirmModal";
import { Icon } from "../../../components/icons";
import { IconButton } from "../../../components/IconButton";
import { Input } from "../../../components/Input";
import { PromptInput } from "../../../components/prompt-input/PromptInput";
import { Segmented } from "../../../components/Segmented";
import { Select } from "../../../components/Select";
import { Tabs } from "../../../components/Tabs";
import type { MetadataEnvelope } from "../../../lib/api/types";
import type { FormatSchema, OutputEntry, StepDraft, TemplateDraft } from "./model";
import { ArtifactPicker } from "./ArtifactPicker";
import { Field } from "./Field";
import { ListEditor } from "./ListEditor";
import { PanelShell } from "./PanelShell";
import { agentOptions, modelOptions, providerOptions, thoughtOptions } from "./options";
import styles from "./StepInspector.module.css";

// STEP INSPECTOR（Issue #122 改版）：画布右栏步骤面板，外壳走 PanelShell
// （标题 "Step Info" 固定 + Basic / I/O / Advanced 页签行固定 + 滚动内容 +
// 底部 Delete step footer 固定）。human 步骤没有 Advanced 页签（隐藏）。
// 字段平铺：不再分 Step / Target 区块（Issue #121 第 3 条）；字段行 = 共享
// Field（标签在上、通栏控件在下），页面注释类文字（note / hint）已全部清理
// （Issue #121 决策口径：页面上不放注释文字）。
// Routes 页签（2026-11-09 收敛，Issue #97 → 2026-11-10 删除，Issue #110）：
// 连线交互改版（Issue #109 后续）后画布连线可直接选中编辑，只读清单页签没有
// 独有功能，整体删除；转移规则（TransitionPanel）仍是单条规则的唯一编辑入口。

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

export interface StepInspectorProps {
  draft: TemplateDraft;
  step: StepDraft;
  tab: InspectorTab;
  onTabChange: (tab: InspectorTab) => void;
  metadata: MetadataEnvelope | null;
  onPatchStep: (patch: Partial<StepDraft>) => void;
  onRemoveStep: () => void;
}

/** 正整数输入解析：空串 = null（不限制 / 缺省），非法 = null。 */
function parseOptionalInt(text: string): number | null {
  if (text.trim() === "") return null;
  const value = Number(text);
  return Number.isInteger(value) && value > 0 ? value : null;
}

export function StepInspector({ draft, step, tab, onTabChange, metadata, onPatchStep, onRemoveStep }: StepInspectorProps) {
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const isHuman = step.type === "human";
  const isCondition = step.type === "condition";

  // human / condition 步骤没有 Advanced 页签；当前页签对新步骤类型不可用时回退
  // 到 Basic（旧草稿状态里存过的 "routes" 也在这一步回退，Issue #110）
  const tabs = isHuman || isCondition ? HUMAN_TABS : AGENT_TABS;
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
          <BasicTab draft={draft} step={step} isHuman={isHuman} metadata={metadata} onPatchStep={onPatchStep} />
        )}
        {activeTab === "io" && !isCondition && <IoTab draft={draft} step={step} isHuman={isHuman} onPatchStep={onPatchStep} />}
        {activeTab === "advanced" && !isHuman && !isCondition && <AdvancedTab step={step} onPatchStep={onPatchStep} />}
      </PanelShell>

      {/* 删除确认（Issue #87：行内确认条改弹窗）。删除只改本地草稿，SAVE 才落服务端 */}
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

// ---------- 共享表单元件 ----------

// ---------- Basic（必填项） ----------

export interface BasicTabProps {
  draft: TemplateDraft;
  step: StepDraft;
  isHuman: boolean;
  metadata: MetadataEnvelope | null;
  onPatchStep: (patch: Partial<StepDraft>) => void;
}

/** condition 步骤的循环检查字段组（v3 §4.4）：watch / limit / when_true。
 *  恰好一个两值 enum 条目由模型层 newStepDraft 预置，作者在这里选监控对象与上限。 */
function LoopCheckFields({ draft, step, onPatchStep }: { draft: TemplateDraft; step: StepDraft; onPatchStep: (patch: Partial<StepDraft>) => void }) {
  const condition = step.condition ?? { kind: "loop" as const, watch: "", limit: 3, whenTrue: "" };
  const entry = step.outputs[0];
  const enumValues = entry && entry.format !== "origin" && typeof entry.format === "object" && entry.format.type === "enum" ? entry.format.values ?? [] : [];
  return (
    <>
      <Field label="Watch step">
        <Select
          className={styles.selectBox}
          value={condition.watch || null}
          options={draft.steps.filter((item) => item.id !== step.id && item.type !== "condition").map((item) => ({ value: item.id, label: item.id }))}
          onChange={(watch) => onPatchStep({ condition: { ...condition, watch } })}
          placeholder="the step whose iterations are counted"
        />
      </Field>
      <Field label="Limit">
        <Input
          className={styles.box}
          value={condition.limit.toString()}
          onChange={(text) => {
            const value = Number(text);
            onPatchStep({ condition: { ...condition, limit: Number.isInteger(value) && value >= 1 && value <= 10 ? value : condition.limit } });
          }}
          placeholder="3"
          ariaLabel="loop limit"
        />
      </Field>
      <Field label="When true">
        <Select
          className={styles.selectBox}
          value={condition.whenTrue || null}
          options={enumValues.map((value) => ({ value, label: value }))}
          onChange={(whenTrue) => onPatchStep({ condition: { ...condition, whenTrue } })}
          placeholder="the enum value written at the limit"
        />
      </Field>
      <Field label="Output entry">
        <div className="text-note">
          {entry ? `${entry.name} = enum(${enumValues.join(" / ")}) · 无提示词、不消耗 agent 资源；结果路由在线上配` : "define the enum entry first"}
        </div>
      </Field>
    </>
  );
}

/** Basic 页签：必填项与执行目标平铺（Name / Type / Instruction / Target 系列 / Wait）。 */
export function BasicTab({ draft, step, isHuman, metadata, onPatchStep }: BasicTabProps) {
  return (
    <div className={styles.tabBody}>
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
            { key: "condition", label: "condition" },
          ]}
          active={step.type}
          onChange={(key) => onPatchStep({ type: key as StepDraft["type"] })}
        />
      </Field>
      {step.type === "condition" ? (
        <LoopCheckFields draft={draft} step={step} onPatchStep={onPatchStep} />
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

      {!isHuman && (
        <>
          <Field label="Provider">
            <Select
              className={styles.selectBox}
              value={step.provider ?? null}
              options={providerOptions(metadata, step.provider)}
              onChange={(provider) => onPatchStep({ provider, model: null })}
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
          <Field label="Model">
            <Select
              className={styles.selectBox}
              value={step.model ?? null}
              options={modelOptions(metadata, step.provider, step.model)}
              onChange={(model) => onPatchStep({ model })}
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
        </>
      )}

      {isHuman && (
        <Field label="Timeout (s)">
          <Input
            className={styles.box}
            value={step.timeoutSeconds?.toString() ?? ""}
            onChange={(text) => onPatchStep({ timeoutSeconds: parseOptionalInt(text) })}
            placeholder="no limit"
            ariaLabel="human step timeout seconds"
          />
        </Field>
      )}
    </div>
  );
}

// ---------- I/O ----------

export interface IoTabProps {
  draft: TemplateDraft;
  step: StepDraft;
  isHuman: boolean;
  onPatchStep: (patch: Partial<StepDraft>) => void;
}

/** I/O 页签：Inputs（产物多选）/ Outputs（条目列表：origin 或结构声明 + 通道 + 更新方式）。 */
export function IoTab({ draft, step, isHuman, onPatchStep }: IoTabProps) {
  const patchOutputs = (outputs: OutputEntry[]) => onPatchStep({ outputs });
  const patchEntry = (index: number, patch: Partial<OutputEntry>) => {
    patchOutputs(step.outputs.map((entry, i) => (i === index ? { ...entry, ...patch } : entry)));
  };

  return (
    <div className={styles.tabBody}>
      <div className={styles.sectionTitle}>Inputs</div>
      <ArtifactPicker draft={draft} excludeStepId={step.id} values={step.extraInputs} onChange={(extraInputs) => onPatchStep({ extraInputs })} />

      <div className={styles.sectionTitle}>{isHuman ? "Outputs · enum / origin only" : `Outputs · ${step.outputs.length}`}</div>
      {step.outputs.map((entry, index) => (
        <OutputEntryEditor
          key={index}
          entry={entry}
          isHuman={isHuman}
          onPatch={(patch) => patchEntry(index, patch)}
          onRemove={() => patchOutputs(step.outputs.filter((_, i) => i !== index))}
        />
      ))}
      <Button variant="ghost" className={styles.addRule} onClick={() => patchOutputs([...step.outputs, { name: "", format: "origin", updateMode: "overwrite" }])}>
        <Icon name="plus" size={11} /> Add output
      </Button>
    </div>
  );
}

const FORMAT_OPTIONS = [
  { value: "origin", label: "origin (as-is)" },
  { value: "enum", label: "enum" },
  { value: "object", label: "object (fields)" },
  { value: "number", label: "number" },
  { value: "boolean", label: "boolean" },
  { value: "string", label: "string" },
  { value: "list", label: "list" },
];

const HUMAN_FORMAT_OPTIONS = FORMAT_OPTIONS.filter((option) => option.value === "origin" || option.value === "enum");

/** 一条 outputs 条目的编辑卡片：Name / Format（按类型出约束控件）/ Via / Update / 删除。 */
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
  const formatType = entry.format === "origin" ? "origin" : entry.format.type;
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
            if (type === "origin") {
              onPatch({ format: "origin", via: undefined });
            } else if (type === "enum") {
              patchFormat({ type: "enum", values: entry.format !== "origin" && entry.format.type === "enum" ? entry.format.values : [] });
            } else if (type === "object") {
              patchFormat({ type: "object", fields: entry.format !== "origin" && entry.format.type === "object" ? entry.format.fields : [] });
            } else {
              patchFormat({ type: type as FormatSchema["type"] });
            }
          }}
        />
      </Field>
      {entry.format !== "origin" && (
        <FormatConstraintFields
          format={entry.format}
          onPatch={(patch) => {
            const current = entry.format;
            if (current === "origin") return;
            patchFormat({ ...current, ...patch });
          }}
        />
      )}
      {entry.format !== "origin" && !isHuman && (
        <Field label="Via">
          <Select
            className={styles.selectBox}
            value={entry.via ?? "formatter_job"}
            options={[
              { value: "formatter_job", label: "formatter job" },
              { value: "llm_endpoint", label: "llm endpoint" },
            ]}
            onChange={(via) => onPatch({ via: via as OutputEntry["via"] })}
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

/** 按 format 类型的约束控件（enum→values · object→fields · number→min/max · string→max_length · list→items+min/max_items）。 */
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
            onPatch({ maxLength: value === null ? null : Math.min(value, 65536) });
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
    );
  }
  return null;
}

// ---------- Advanced ----------

export interface AdvancedTabProps {
  step: StepDraft;
  onPatchStep: (patch: Partial<StepDraft>) => void;
}

/** Advanced 页签：运行调优项——Join / Mode / Format retries / On human request（仅 agent）。 */
export function AdvancedTab({ step, onPatchStep }: AdvancedTabProps) {
  return (
    <div className={styles.tabBody}>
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
      <Field label="Format retries">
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
      <Field label="On human request">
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
      </Field>
    </div>
  );
}
