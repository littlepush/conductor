import { useMemo } from "react";

import { Tabs } from "../components/Tabs";
import {
  AdvancedTab,
  BasicTab,
  IoTab,
  type InspectorTab,
} from "../features/settings/templates/StepInspector";
import { ListEditor } from "../features/settings/templates/ListEditor";
import { TemplateSettingsForm } from "../features/settings/templates/TemplateSettingsDrawer";
import { parseTemplateBody } from "../features/settings/templates/model";
import { FIXTURE_CANVAS_METADATA, FIXTURE_DEV_PIPELINE_BODY } from "./fixtureTemplates";
import { useFixture } from "../lib/fixture";
import styles from "./S33Anatomy.module.css";

// S3.3.1 / S3.3.2 / S3.3.3 解剖图的 DEV 定标壳（仅 DEV 构建，#/_dev/page/s3-3-x）。
// 2026-11-07 随 Template 页面改版同步：堆叠字段行 + 底部删除 footer；列版式按
// 新口径摆放真实组件（Inspector 页签体 / 抽屉表单 / ListEditor），数据静态
// （fixtureTemplates 的 dev-pipeline / db_confirm）。
// 2026-11-10（Issue #110）：连线可直接选中编辑后 Routes 页签删除，页签改为
// Basic / I/O / Advanced 三项（human 只有 Basic / I/O），对应解剖列同步移除。

const NOOP = () => undefined;

const AGENT_TABS = [
  { key: "basic", label: "Basic" },
  { key: "io", label: "I/O" },
  { key: "advanced", label: "Advanced" },
];

const HUMAN_TABS = [
  { key: "basic", label: "Basic" },
  { key: "io", label: "I/O" },
];

// 多 provider 候选（providers 列表写法）的解剖 fixture：两家候选、首行带覆盖值，
// 与 podium 写入校验的互斥口径一致（序列化只写 providers 不写四个单字段）。
const PROVIDERS_STEP_FIXTURE = {
  name: "providers-anatomy",
  entry: "multi_review",
  steps: {
    multi_review: {
      config: "Review the change.",
      providers: [
        { provider: "kimi", agent: "plan" },
        { provider: "codex" },
      ],
      routing: [{ when: true, to: "end" }],
    },
  },
};

interface ColumnProps {
  left: number;
  width: number;
  title: React.ReactNode;
  note: string;
  tabs: { key: string; label: string }[];
  tab: InspectorTab;
  children: React.ReactNode;
}

/** 解剖图的一列：列标题 + 注记 + 页签行 + 页签体。 */
function Column({ left, width, title, note, tabs, tab, children }: ColumnProps) {
  return (
    <div className={styles.column} style={{ left, width }}>
      <div className={styles.colTitle}>{title}</div>
      <div className={styles.colNote}>{note}</div>
      <Tabs className={styles.colTabs} tabs={tabs} active={tab} onChange={NOOP} />
      <div className={styles.colBody}>{children}</div>
    </div>
  );
}

// ---------- S3.3.1：agent 步骤字段全集（三列 = 三个页签） ----------

export function S331AnatomyPage() {
  useFixture();
  const draft = useMemo(() => parseTemplateBody({
    ...FIXTURE_DEV_PIPELINE_BODY,
    steps: {
      ...FIXTURE_DEV_PIPELINE_BODY.steps,
      design: { provider: "opencode", config: "Prepare the design." },
      each: { type: "for_each", items: "tasks" },
      clara_review: {
        ...FIXTURE_DEV_PIPELINE_BODY.steps.clara_review,
        extra_inputs: ["design.step_response", "each.item"],
        extra_input_titles: {
          "design.step_response": "Approved implementation plan",
          "each.item": "Current task",
        },
      },
    },
  }), []);
  const step = draft.steps.find((item) => item.id === "clara_review") ?? draft.steps[0];
  const providersDraft = useMemo(() => parseTemplateBody(PROVIDERS_STEP_FIXTURE), []);

  return (
    <div className={styles.sheetAgent}>
      <Column left={32} width={320} title="Step inspector · clara_review" note="example = clara_review (fullest field set) · human steps hide the Advanced tab: S3.3.2" tabs={AGENT_TABS} tab="basic">
        <BasicTab draft={draft} step={step} isHuman={false} metadata={FIXTURE_CANVAS_METADATA} onPatchStep={NOOP} />
      </Column>
      <Column left={372} width={320} title="Step inspector · clara_review" note="example = clara_review (fullest field set) · human steps hide the Advanced tab: S3.3.2" tabs={AGENT_TABS} tab="io">
        <IoTab draft={draft} step={step} isHuman={false} onPatchStep={NOOP} />
      </Column>
      <Column left={712} width={320} title="Step inspector · clara_review" note="example = clara_review (fullest field set) · human steps hide the Advanced tab: S3.3.2" tabs={AGENT_TABS} tab="advanced">
        <AdvancedTab step={step} onPatchStep={NOOP} />
      </Column>
      <Column left={1052} width={320} title="Step inspector · providers candidates" note="multi-provider candidate list (write format: providers only) · first row = default executor · drag grip to reorder · changing a row's provider clears its other three fields" tabs={AGENT_TABS} tab="basic">
        <BasicTab draft={providersDraft} step={providersDraft.steps[0]} isHuman={false} metadata={FIXTURE_CANVAS_METADATA} onPatchStep={NOOP} />
      </Column>
    </div>
  );
}

// ---------- S3.3.2：human 步骤差异（三列 + 模板级设置抽屉） ----------

// v4：human 步骤 outputs 只允许 enum；原文由内置条目（提交文本）承载。
// 2026-11-15（Issue #219）：Basic 增两段式补充输入区（Follow-up input 勾选 +
// Follow-up prompt 输入，human 步骤有 enum 条目时显示）；基准画板 483 高的
// 定稿框装不下新区，fixture 维持单段形态对齐现基准，两段态由单元测试覆盖
// （S3.3.2 画板待 Penpot 加高重出后一并更新 fixture 与视口）。
const HUMAN_STEP_FIXTURE = {
  name: "db-confirm",
  entry: "db_confirm",
  steps: {
    db_confirm: {
      type: "human",
      default_value: "通过",
      config: "请确认数据库类型：PostgreSQL 还是 MySQL？",
      extra_inputs: ["design.step_response", "each.item"],
      extra_input_titles: {
        "design.step_response": "Approved implementation plan",
        "each.item": "Current task",
      },
      outputs: [{ name: "verdict", format: { type: "enum", values: ["通过", "需修改", "需人工确认"] } }],
      routing: [{ when: [{ output: "verdict", op: "match", value: "通过" }], to: "end" }],
    },
    design: { provider: "opencode", config: "Prepare the design." },
    each: { type: "for_each", items: "tasks" },
  },
};

export function S332AnatomyPage() {
  useFixture();
  const draft = useMemo(() => parseTemplateBody(HUMAN_STEP_FIXTURE), []);
  const step = draft.steps[0];

  return (
    <div className={styles.sheetHuman}>
      <Column left={32} width={320} title="Step inspector · db_confirm" note="example = human confirmation step · the diff vs agent is visibility only (no Advanced tab)" tabs={HUMAN_TABS} tab="basic">
        <BasicTab draft={draft} step={step} isHuman metadata={FIXTURE_CANVAS_METADATA} onPatchStep={NOOP} />
      </Column>
      <Column left={372} width={320} title="Step inspector · db_confirm" note="example = human confirmation step · the diff vs agent is visibility only (no Advanced tab)" tabs={HUMAN_TABS} tab="io">
        <IoTab draft={draft} step={step} isHuman onPatchStep={NOOP} />
      </Column>
      <div className={styles.column} style={{ left: 712, width: 314 }}>
        <div className={styles.colTitle}>Template level</div>
        <div className={styles.colNote}>opened via the topbar template name · save overwrites (server-side version bump is internal, not shown in UI)</div>
        <div className={styles.colBodyDrawer}>
          <TemplateSettingsForm draft={draft} onPatch={NOOP} />
        </div>
      </div>
    </div>
  );
}

// ---------- S3.3.3：List Editor 五态 ----------

interface StateSectionProps {
  top: number;
  label: string;
  note: string;
  children: React.ReactNode;
}

/** 五态区段：标签（accent mono）+ 组件 + 注记，绝对定位复刻定稿图版式。 */
function StateSection({ top, label, note, children }: StateSectionProps) {
  return (
    <div className={styles.stateSection} style={{ top }}>
      <div className={styles.stateLabel}>{label}</div>
      {children}
      <div className={styles.stateNote}>{note}</div>
    </div>
  );
}

const PATTERN = ["通过", "需修改", "需人工确认"];

export function S333AnatomyPage() {
  useFixture();
  return (
    <div className={styles.sheetStates}>
      <div className={styles.sheetTitle}>LIST EDITOR · state anatomy</div>
      <div className={styles.sheetNote}>Reused by: format enum values · object fields · routing condition in/contains_any operands (free values) · list values other than artifacts</div>

      <StateSection top={111} label="DEFAULT" note="× default dim · grip dim · row bg-inset">
        <ListEditor values={PATTERN} onChange={NOOP} hideAddRow />
      </StateSection>

      <StateSection top={249} label="HOVER" note="row bg accent-soft · × turns err color · click × = delete the row immediately (no confirm · if the value is referenced by a transition condition, save validation returns a 400)">
        <ListEditor values={PATTERN} onChange={NOOP} forceHoverIndex={1} hideAddRow />
      </StateSection>

      <StateSection top={394} label="EDITING · click value to edit" note="row becomes an input · accent border · ⏎/blur commits · esc cancels · duplicate names rejected">
        <ListEditor values={PATTERN} onChange={NOOP} forceEditingIndex={1} forceEditingValue="需修" hideAddRow />
      </StateSection>

      <StateSection top={530} label="ADD · bottom input row · only entry when empty" note="click the input row to activate it (accent border) · ⏎ submits it as a new row and waits for the next one · initial state = this row only (empty list)">
        <ListEditor values={[]} onChange={NOOP} forceAddFocus forceAddText="需复核" />
      </StateSection>

      <StateSection top={616} label="REORDER · drag to sort" note="drag the grip and the row floats · order drives injection order (extra_inputs) / enum display order">
        <ListEditor values={["需修改", "通过", "需人工确认"]} onChange={NOOP} forceDragIndex={0} hideAddRow />
      </StateSection>
    </div>
  );
}
