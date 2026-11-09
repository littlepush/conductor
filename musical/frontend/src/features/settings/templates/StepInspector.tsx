import { useEffect, useLayoutEffect, useRef, useState } from "react";

import { Button } from "../../../components/Button";
import { ConfirmModal } from "../../../components/ConfirmModal";
import { Icon } from "../../../components/icons";
import { IconButton } from "../../../components/IconButton";
import { Input } from "../../../components/Input";
import { Segmented } from "../../../components/Segmented";
import { Select } from "../../../components/Select";
import { Tabs } from "../../../components/Tabs";
import type { MetadataEnvelope } from "../../../lib/api/types";
import type { FormatSchema, OutputEntry, StepDraft, TemplateDraft, TransitionDraft } from "./model";
import { transitionRowSummary } from "./model";
import { ArtifactPicker } from "./ArtifactPicker";
import { ListEditor } from "./ListEditor";
import { RuleEditor } from "./RuleEditor";
import { agentOptions, modelOptions, providerOptions, thoughtOptions } from "./options";
import styles from "./StepInspector.module.css";

// STEP INSPECTOR（2026-11-07 改版）：画布右侧栏，Basic / I/O / Advanced / Routes
// 四个页签（human 步骤没有 Advanced，隐藏）。字段行 = 标签行（左标签 + 右侧短
// 注记）+ 下方通栏控件；删除操作固定在面板底部 footer（滚动区之外，任何页签
// 可见）；页头只显示步骤名。human 与 agent 的差异一律用显隐表达，不再渲染
// typeNote 开发注记盒。规则编辑浮层挂在面板根（左右各留 8px，避免被裁切）。
// 设计依据：《Template 页面重设计方案（2026-11-07）》（GitLab Wiki）。

export type InspectorTab = "basic" | "io" | "advanced" | "routes";

const AGENT_TABS = [
  { key: "basic", label: "Basic" },
  { key: "io", label: "I/O" },
  { key: "advanced", label: "Advanced" },
  { key: "routes", label: "Routes" },
] as const;

const HUMAN_TABS = [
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

  // human 步骤没有 Advanced 页签；当前页签对新步骤类型不可用时回退到 Basic
  const tabs = isHuman ? HUMAN_TABS : AGENT_TABS;
  const activeTab = tabs.some((item) => item.key === tab) ? tab : "basic";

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
        <span className={styles.headTitle}>{step.id}</span>
      </div>
      <div className={styles.tabsWrap}>
        <Tabs fill compact tabs={[...tabs]} active={activeTab} onChange={(key) => onTabChange(key as InspectorTab)} />
      </div>

      <div className={`${styles.body} overlay-scroll`}>
        {activeTab === "basic" && (
          <BasicTab step={step} isHuman={isHuman} metadata={metadata} onPatchStep={onPatchStep} />
        )}
        {activeTab === "io" && <IoTab draft={draft} step={step} isHuman={isHuman} onPatchStep={onPatchStep} />}
        {activeTab === "advanced" && !isHuman && <AdvancedTab step={step} onPatchStep={onPatchStep} />}
        {activeTab === "routes" && (
          <RoutesTab
            transitions={outTransitions}
            editingRuleId={editingRuleId}
            onEditRule={openRuleEditor}
            onAddTransition={onAddTransition}
          />
        )}
      </div>

      {/* 底部 footer：删除是步骤级操作，任何页签下固定可见 */}
      <div className={styles.footer}>
        <Button variant="danger" className={styles.deleteStep} onClick={() => setConfirmingDelete(true)}>
          <Icon name="trash-2" size={11} /> Delete step
        </Button>
      </div>

      {/* 删除确认（Issue #87：行内确认条改弹窗）。删除只改本地草稿，SAVE 才落服务端 */}
      <ConfirmModal
        open={confirmingDelete}
        onClose={() => setConfirmingDelete(false)}
        title="DELETE STEP"
        onConfirm={onRemoveStep}
      >
        Remove step "{step.id}" from the canvas? The change is saved to the server only after SAVE.
      </ConfirmModal>

      {activeTab === "routes" && editingTransition && (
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
  /** 标签行右侧的短注记（如 0-2 · default 1）。 */
  note?: string;
  /** 控件下方通栏的长说明。 */
  hint?: string;
  children: React.ReactNode;
}

/** 堆叠字段行：标签行（左标签 + 右侧短注记）+ 下方通栏控件。 */
export function Field({ label, note, hint, children }: FieldProps) {
  return (
    <div className={styles.field}>
      <div className={styles.labelRow}>
        <span className={styles.label}>{label}</span>
        {note ? <span className={styles.labelNote}>{note}</span> : null}
      </div>
      {children}
      {hint ? <span className={`text-note ${styles.fieldHint}`}>{hint}</span> : null}
    </div>
  );
}

// ---------- Basic（必填项） ----------

export interface BasicTabProps {
  step: StepDraft;
  isHuman: boolean;
  metadata: MetadataEnvelope | null;
  onPatchStep: (patch: Partial<StepDraft>) => void;
}

/** Basic 页签：只放必填项——Name / Type / Instruction / Target（agent）/ Wait（human）。 */
export function BasicTab({ step, isHuman, metadata, onPatchStep }: BasicTabProps) {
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
      <Field
        label="Instruction"
        hint="The full prompt for this step. Plain text only — variable references are not supported."
      >
        <InstructionInput value={step.config} onChange={(config) => onPatchStep({ config })} />
      </Field>

      {!isHuman && (
        <>
          <div className={styles.sectionTitle}>Target</div>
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
          <Field label="Model" hint="Step-level model override. Empty = the provider default.">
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
        <Field label="Timeout (s)" hint="When the time runs out the job is cancelled, and transitions can route on status = cancelled.">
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

// ---------- Instruction 输入框（Issue #80） ----------

/** 高度档位：最小 6 行、最大约 13 行（11px mono × 1.6 行高 + 上下 8px 内边距），
 *  超出上限后内部滚动。固定 4 行放不下步骤指令这类长文本。 */
const INSTRUCTION_MIN_HEIGHT = 122;
const INSTRUCTION_MAX_HEIGHT = 240;

/** 步骤指令输入框：随内容自动长高（Issue #80：固定 4 行太矮），到上限后内部
 *  滚动；滚动条按 design-spec「滚动条」+ G4 文本域口径实现浮动覆盖式拇指
 *  （隐藏原生滚动条，拇指几何 / 淡入淡出 / 拖拽与 S2 输入区同规格）。 */
function InstructionInput({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const areaRef = useRef<HTMLTextAreaElement>(null);
  const thumbRef = useRef<HTMLDivElement>(null);
  const fadeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const dragging = useRef<{ startY: number; startScrollTop: number } | null>(null);
  const [thumbVisible, setThumbVisible] = useState(false);
  const [hovering, setHovering] = useState(false);

  const syncThumb = () => {
    const area = areaRef.current;
    const thumb = thumbRef.current;
    if (!area || !thumb) return;
    if (area.scrollHeight <= area.clientHeight) {
      thumb.style.display = "none";
      return;
    }
    thumb.style.display = "block";
    const trackHeight = area.clientHeight - 4;
    const ratio = area.clientHeight / area.scrollHeight;
    const thumbHeight = Math.max(24, trackHeight * ratio);
    const maxScroll = area.scrollHeight - area.clientHeight;
    const top = 2 + (area.scrollTop / maxScroll) * (trackHeight - thumbHeight);
    thumb.style.height = `${thumbHeight}px`;
    thumb.style.top = `${top}px`;
  };

  const revealThumb = () => {
    if (fadeTimer.current) clearTimeout(fadeTimer.current);
    setThumbVisible(true);
    fadeTimer.current = setTimeout(() => setThumbVisible(false), 1000);
  };

  // 内容变化 → 重新量高（先归零再取 scrollHeight，避免旧高度撑住测量）
  useLayoutEffect(() => {
    const area = areaRef.current;
    if (!area) return;
    area.style.height = "0";
    area.style.height = `${Math.max(INSTRUCTION_MIN_HEIGHT, Math.min(area.scrollHeight, INSTRUCTION_MAX_HEIGHT))}px`;
    syncThumb();
  }, [value]);

  // 容器尺寸变化（面板宽度改变引起折行变化）→ 拇指位置跟随
  useEffect(() => {
    const area = areaRef.current;
    if (!area) return;
    const observer = new ResizeObserver(syncThumb);
    observer.observe(area);
    return () => observer.disconnect();
  }, []);

  return (
    <div className={styles.instructionWrap} onMouseEnter={() => setHovering(true)} onMouseLeave={() => setHovering(false)}>
      <textarea
        ref={areaRef}
        className={`${styles.textarea} overlay-scroll`}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onScroll={() => {
          syncThumb();
          revealThumb();
        }}
        aria-label="instruction"
      />
      <div
        ref={thumbRef}
        className={`${styles.instructionThumb} ${thumbVisible || hovering ? "" : styles.thumbHidden}`}
        onPointerDown={(event) => {
          const area = areaRef.current;
          if (!area) return;
          event.preventDefault();
          dragging.current = { startY: event.clientY, startScrollTop: area.scrollTop };
          thumbRef.current?.classList.add(styles.dragging);
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerMove={(event) => {
          const area = areaRef.current;
          if (!area || !dragging.current) return;
          const trackHeight = area.clientHeight - 4;
          const ratio = area.clientHeight / area.scrollHeight;
          const thumbHeight = Math.max(24, trackHeight * ratio);
          const maxScroll = area.scrollHeight - area.clientHeight;
          area.scrollTop =
            dragging.current.startScrollTop + ((event.clientY - dragging.current.startY) / (trackHeight - thumbHeight)) * maxScroll;
        }}
        onPointerUp={(event) => {
          dragging.current = null;
          thumbRef.current?.classList.remove(styles.dragging);
          event.currentTarget.releasePointerCapture(event.pointerId);
        }}
      />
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
      <button
        type="button"
        className={styles.addRule}
        onClick={() => patchOutputs([...step.outputs, { name: "", format: "origin", updateMode: "overwrite" }])}
      >
        <Icon name="plus" size={11} /> Add output
      </button>
      <div className={`text-note ${styles.hint}`}>
        {isHuman
          ? "enum entries validate the human submit; origin stores the submitted text as-is."
          : "Structured entries are extracted by a formatter run and submitted back over HTTP; the budget is Format retries (Advanced). Enum and object fields can drive Routes conditions; failures can be caught with a status rule."}
      </div>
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
        <Field label="Via" note="who extracts">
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
      <Field label="Consume" note="read once by one cohort">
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
      <Field label="Values" hint="One per line. Values must be unique.">
        <ListEditor values={format.values ?? []} onChange={(values) => onPatch({ values })} placeholder="value + ⏎ to add…" ariaLabel="enum values" />
      </Field>
    );
  }
  if (format.type === "object") {
    return (
      <Field label="Fields" hint="One per line. Append [] for a list field (for example issues[]).">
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
    );
  }
  if (format.type === "list") {
    return (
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
      <Field label="Format retries" note="0-2 · default 1">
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
      <Field
        label="On human request"
        note="default pause"
        hint="terminate：提问直接终止整个流程并把问题作为回复；pause：挂起等待人工回答，回答后从等待处继续。"
      >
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

// ---------- Routes ----------

export interface RoutesTabProps {
  transitions: TransitionDraft[];
  editingRuleId: string | null;
  /** 打开规则编辑浮层；anchorBottom = 被点行相对视口的底边（用于浮层对齐触发位置）。 */
  onEditRule: (id: string | null, anchorBottom?: number) => void;
  onAddTransition: () => void;
}

/** Routes 页签内容（S3.3.1 解剖壳与页内 Inspector 共用）。
    规则编辑浮层不再渲染在行内——由 StepInspector 挂到面板根（Issue #67 裁切修复）。 */
export function RoutesTab({ transitions, editingRuleId, onEditRule, onAddTransition }: RoutesTabProps) {
  return (
    <div className={styles.tabBody}>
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
