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

/** detector 只有 Basic（#138）：判断输出是机制内置的二值结果，没有可编辑的 I/O。 */
const DETECTOR_TABS = [{ key: "basic", label: "Basic" }] as const;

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
  const isDetector = step.type === "loop_count_detector" || step.type === "for_each";

  // 页签集按 type 显式分派（#138：detector 的 I/O 页签可见但空白就是这个借用式
  // 写法的疏漏——只吞内容没藏页签）；不可用页签回退 Basic
  const tabs = isDetector ? DETECTOR_TABS : isHuman ? HUMAN_TABS : AGENT_TABS;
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
        {activeTab === "io" && !isDetector && <IoTab draft={draft} step={step} isHuman={isHuman} onPatchStep={onPatchStep} />}
        {activeTab === "advanced" && !isHuman && !isDetector && <AdvancedTab step={step} onPatchStep={onPatchStep} />}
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

/** loop-count detector 的字段组（v4 §4.4；Issue #137 正名）：只有 watch / limit
 *  两个作者字段——判断输出是机制内置的布尔条目 loop（不声明 outputs），
 *  路由条件在线上引用裸名 loop 配。 */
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
          onChange={(text) => {
            const value = Number(text);
            onPatchStep({ detector: { ...detector, limit: Number.isInteger(value) && value >= 1 && value <= 10 ? value : detector.limit } });
          }}
          placeholder="3"
          ariaLabel="loop limit"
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

/** Basic 页签：必填项与执行目标平铺（Name / Type / Instruction / Target 系列 / Wait）。 */
export function BasicTab({ draft, step, isHuman, metadata, onPatchStep }: BasicTabProps) {
  const isDetector = step.type === "loop_count_detector";
  const isForEach = step.type === "for_each";
  // 步骤名提交制（Issue #165）：改名会全量迁移画布键与全部规则目标，逐键提交
  // 曾在与现存步骤同名的中间态（如敲 design_loop_detect 敲到 design）产生重复
  // id 并静默吞步骤——本地编辑态，blur / Enter 才提交；与其他步骤重名时拒绝提交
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
        {/* Select 下拉（Issue #168，用户定稿）：内置特殊步骤类型会持续增多
           （#151 扩展路径：表达式执行体实例等），Segmented 等分行不承载开放集合；
           且 #167 菜单去重后 Type 是唯一的类型切换入口 */}
        <Select
          className={styles.box}
          value={step.type}
          options={[
            { value: "agent", label: "agent" },
            { value: "human", label: "human" },
            { value: "loop_count_detector", label: "loop detector" },
            { value: "for_each", label: "for each" },
          ]}
          onChange={(key) => {
            // 切类型清理 agent 专属字段（Issue #176）：新建步骤默认 agent 且带默认
            // provider，切成 human / detector 后字段若残留，序列化会带进模板体，
            // 服务端对这两类步骤禁止声明 provider/agent/thought_level/model，
            // 会报出用户从未填写过的字段。清理值对齐 newStepDraft 里各类型的初始形态：
            // human / detector 这四个字段归 undefined / null；切回 agent 时 provider
            // 归空串（省略 = 运行期用默认 provider，Provider 框显示 required 待选）。
            const nextType = key as StepDraft["type"];
            onPatchStep({
              type: nextType,
              provider: nextType === "agent" ? (step.provider ?? "") : undefined,
              agent: null,
              thoughtLevel: null,
              model: null,
              defaultValue: nextType === "human" ? step.defaultValue : null,
              // detector 缺省初始化（对齐 newStepDraft）；切走时保留 watch/limit，
              // 序列化只对 detector 类型写这两个键，残留无副作用且切回来不丢填写值
              detector: nextType === "loop_count_detector" ? (step.detector ?? { watch: "", limit: 3 }) : step.detector,
            });
          }}
        />
      </Field>
      {step.type === "loop_count_detector" ? (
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

      {!isHuman && !isDetector && !isForEach && (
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

/** I/O 页签：Inputs（产物多选）/ Outputs（首行内置条目只读行 + 声明条目列表：
 *  结构声明 + 更新方式）。 */
export function IoTab({ draft, step, isHuman, onPatchStep }: IoTabProps) {
  const patchOutputs = (outputs: OutputEntry[]) => onPatchStep({ outputs });
  const patchEntry = (index: number, patch: Partial<OutputEntry>) => {
    patchOutputs(step.outputs.map((entry, i) => (i === index ? { ...entry, ...patch } : entry)));
  };

  return (
    <div className={styles.tabBody}>
      <div className={styles.sectionTitle}>Inputs</div>
      <ArtifactPicker draft={draft} excludeStepId={step.id} values={step.extraInputs} onChange={(extraInputs) => onPatchStep({ extraInputs })} />

      <div className={styles.sectionTitle}>{isHuman ? "Outputs · enum only" : `Outputs · ${step.outputs.length}`}</div>
      {/* 内置条目与自定义条目使用相同的卡片边界；名称和格式仍不可编辑。 */}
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

/** 一条 outputs 条目的编辑卡片：Name / Format（按类型出约束控件）/ Instruction（formatter 提取说明，human 不展示）/ Update / Consume / 删除。 */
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
      {/* human 步骤的条目走提交侧选项校验（无 formatter），instruction 无意义不展示 */}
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

/** 按 format 类型的约束控件（enum→values · object→fields · number→min/max · string→max_length · list→items）。 */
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
      <Field label="Conversation">
        <Segmented className={styles.seg} ariaLabel="conversation scope"
          items={[{ key: "step", label: "Reuse" }, { key: "item", label: "Per item" }]}
          active={step.conversationScope ?? "step"}
          onChange={(key) => onPatchStep({ conversationScope: key as StepDraft["conversationScope"] })} />
      </Field>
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
