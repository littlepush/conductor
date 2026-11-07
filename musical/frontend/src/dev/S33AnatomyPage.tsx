import { useMemo } from "react";

import { Tabs } from "../components/Tabs";
import {
  AdvancedTab,
  BasicTab,
  IoTab,
  RoutesTab,
  type InspectorTab,
} from "../features/settings/templates/StepInspector";
import { ListEditor } from "../features/settings/templates/ListEditor";
import { TemplateSettingsForm } from "../features/settings/templates/TemplateSettingsDrawer";
import { parseTemplateBody, type TemplateDraft } from "../features/settings/templates/model";
import { FIXTURE_CANVAS_METADATA, FIXTURE_DEV_PIPELINE_BODY } from "./fixtureTemplates";
import { useFixture } from "../lib/fixture";
import styles from "./S33Anatomy.module.css";

// S3.3.1 / S3.3.2 / S3.3.3 解剖图的 DEV 定标壳（仅 DEV 构建，#/_dev/page/s3-3-x）。
// 2026-11-07 随 Template 页面改版同步：4 页签（human 3 个）+ 堆叠字段行 +
// 底部删除 footer；列版式按新口径摆放真实组件（Inspector 页签体 / 抽屉表单 /
// ListEditor），数据静态（fixtureTemplates 的 dev-pipeline / db_confirm）。

const NOOP = () => undefined;

const AGENT_TABS = [
  { key: "basic", label: "Basic" },
  { key: "io", label: "I/O" },
  { key: "advanced", label: "Advanced" },
  { key: "routes", label: "Routes" },
];

const HUMAN_TABS = [
  { key: "basic", label: "Basic" },
  { key: "io", label: "I/O" },
  { key: "routes", label: "Routes" },
];

function useAnatomyDraft(stepId: string): { draft: TemplateDraft; step: TemplateDraft["steps"][number] } {
  const draft = useMemo(() => parseTemplateBody(FIXTURE_DEV_PIPELINE_BODY), []);
  const step = draft.steps.find((item) => item.id === stepId) ?? draft.steps[0];
  return { draft, step };
}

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

// ---------- S3.3.1：agent 步骤字段全集（四列 = 四个页签） ----------

export function S331AnatomyPage() {
  useFixture();
  const { draft, step } = useAnatomyDraft("clara_review");
  const transitions = draft.transitions.filter((transition) => transition.from === step.id);

  return (
    <div className={styles.sheetAgent}>
      <Column left={32} width={320} title="Step inspector · clara_review" note="example = clara_review (fullest field set) · human steps hide the Advanced tab: S3.3.2" tabs={AGENT_TABS} tab="basic">
        <BasicTab step={step} isHuman={false} metadata={FIXTURE_CANVAS_METADATA} onPatchStep={NOOP} />
      </Column>
      <Column left={372} width={320} title="Step inspector · clara_review" note="example = clara_review (fullest field set) · human steps hide the Advanced tab: S3.3.2" tabs={AGENT_TABS} tab="io">
        <IoTab draft={draft} step={step} isHuman={false} onPatchStep={NOOP} />
      </Column>
      <Column left={712} width={320} title="Step inspector · clara_review" note="example = clara_review (fullest field set) · human steps hide the Advanced tab: S3.3.2" tabs={AGENT_TABS} tab="advanced">
        <AdvancedTab step={step} onPatchStep={NOOP} />
      </Column>
      <Column left={1052} width={320} title="Step inspector · clara_review" note="example = clara_review (fullest field set) · human steps hide the Advanced tab: S3.3.2" tabs={AGENT_TABS} tab="routes">
        <RoutesTab transitions={transitions} editingRuleId={null} onEditRule={NOOP} onAddTransition={NOOP} />
      </Column>
    </div>
  );
}

// ---------- S3.3.2：human 步骤差异（三列 + 模板级设置抽屉） ----------

const HUMAN_STEP_FIXTURE = {
  name: "db-confirm",
  entry: "db_confirm",
  steps: {
    db_confirm: {
      type: "human",
      timeout_seconds: 3600,
      config: "请确认数据库类型：PostgreSQL 还是 MySQL？",
      output: { type: "marker", name: "verdict", pattern: "通过|需修改|需人工确认" },
    },
  },
  transitions: [{ from: "db_confirm", when: { status: "completed" }, to: null }],
};

export function S332AnatomyPage() {
  useFixture();
  const draft = useMemo(() => parseTemplateBody(HUMAN_STEP_FIXTURE), []);
  const step = draft.steps[0];

  return (
    <div className={styles.sheetHuman}>
      <Column left={32} width={320} title="Step inspector · db_confirm" note="example = human confirmation step · the diff vs agent is visibility only (no Advanced tab)" tabs={HUMAN_TABS} tab="basic">
        <BasicTab step={step} isHuman metadata={FIXTURE_CANVAS_METADATA} onPatchStep={NOOP} />
      </Column>
      <Column left={372} width={320} title="Step inspector · db_confirm" note="example = human confirmation step · the diff vs agent is visibility only (no Advanced tab)" tabs={HUMAN_TABS} tab="io">
        <IoTab draft={draft} step={step} isHuman onPatchStep={NOOP} />
      </Column>
      <Column left={712} width={320} title="Step inspector · db_confirm" note="example = human confirmation step · routes UI is the same as agent" tabs={HUMAN_TABS} tab="routes">
        <RoutesTab transitions={draft.transitions} editingRuleId={null} onEditRule={NOOP} onAddTransition={NOOP} />
      </Column>
      <div className={styles.column} style={{ left: 1075, width: 314 }}>
        <div className={styles.colTitle}>Template level</div>
        <div className={styles.colNote}>opened via the topbar template name · save overwrites (server-side version bump is internal, not shown in UI)</div>
        <div className={styles.colBodyDrawer}>
          <TemplateSettingsForm draft={draft} metadata={FIXTURE_CANVAS_METADATA} isNew={false} onPatch={NOOP} />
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
      <div className={styles.sheetTitle}>LIST EDITOR · 状态解剖</div>
      <div className={styles.sheetNote}>复用点：marker pattern · format enum values · json fields · 转移 in/contains_any 操作数（自由值）· 产物以外的清单值</div>

      <StateSection top={111} label="DEFAULT" note="× 默认 dim · grip dim · 行 bg-inset">
        <ListEditor values={PATTERN} onChange={NOOP} hideAddRow />
      </StateSection>

      <StateSection top={249} label="HOVER" note="行底 accent-soft · × 变 err 色 · 点击 × = 立即删除该行（无确认 · 值若被转移条件引用，保存校验会报 400 提示）">
        <ListEditor values={PATTERN} onChange={NOOP} forceHoverIndex={1} hideAddRow />
      </StateSection>

      <StateSection top={394} label="EDITING · click value to edit" note="行变输入框 · accent 描边 · ⏎/失焦提交 · esc 取消 · 重名校验拒绝">
        <ListEditor values={PATTERN} onChange={NOOP} forceEditingIndex={1} forceEditingValue="需修" hideAddRow />
      </StateSection>

      <StateSection top={530} label="ADD · bottom input row · only entry when empty" note="点击输入行激活（accent 描边）· ⏎ 提交为新行并继续等待下一个 · 初始状态 = 只有这一行（空列表）">
        <ListEditor values={[]} onChange={NOOP} forceAddFocus forceAddText="需复核" />
      </StateSection>

      <StateSection top={616} label="REORDER · drag to sort" note="拖 grip 行浮起 · 顺序影响注入顺序（extra_inputs） / 枚举展示顺序">
        <ListEditor values={["需修改", "通过", "需人工确认"]} onChange={NOOP} forceDragIndex={0} hideAddRow />
      </StateSection>
    </div>
  );
}
