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








const HUMAN_STEP_FIXTURE = {
  name: "db-confirm",
  entry: "db_confirm",
  steps: {
    db_confirm: {
      type: "human",
      default_value: "approve",
      config: "please confirm database type:PostgreSQL or MySQL?",
      extra_inputs: ["design.step_response", "each.item"],
      extra_input_titles: {
        "design.step_response": "Approved implementation plan",
        "each.item": "Current task",
      },
      outputs: [{ name: "verdict", format: { type: "enum", values: ["approve", "requires changes", "needs human confirmation"] } }],
      routing: [{ when: [{ output: "verdict", op: "match", value: "approve" }], to: "end" }],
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



interface StateSectionProps {
  top: number;
  label: string;
  note: string;
  children: React.ReactNode;
}


function StateSection({ top, label, note, children }: StateSectionProps) {
  return (
    <div className={styles.stateSection} style={{ top }}>
      <div className={styles.stateLabel}>{label}</div>
      {children}
      <div className={styles.stateNote}>{note}</div>
    </div>
  );
}

const PATTERN = ["approve", "requires changes", "needs human confirmation"];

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
        <ListEditor values={PATTERN} onChange={NOOP} forceEditingIndex={1} forceEditingValue="needs revision" hideAddRow />
      </StateSection>

      <StateSection top={530} label="ADD · bottom input row · only entry when empty" note="click the input row to activate it (accent border) · ⏎ submits it as a new row and waits for the next one · initial state = this row only (empty list)">
        <ListEditor values={[]} onChange={NOOP} forceAddFocus forceAddText="needs review" />
      </StateSection>

      <StateSection top={616} label="REORDER · drag to sort" note="drag the grip and the row floats · order drives injection order (extra_inputs) / enum display order">
        <ListEditor values={["requires changes", "approve", "needs human confirmation"]} onChange={NOOP} forceDragIndex={0} hideAddRow />
      </StateSection>
    </div>
  );
}
