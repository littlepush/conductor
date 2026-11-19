import { useMemo } from "react";

import { AdditionalInputsEditor } from "../features/settings/templates/AdditionalInputsEditor";
import { parseTemplateBody, type TemplateDraft } from "../features/settings/templates/model";
import styles from "./AdditionalInputsAnatomyPage.module.css";

const NOOP = () => undefined;
const VALUES = {
  original: "OriginalRequirement",
  design: "design.step_response",
  each: "each.item",
  research: "research_notes.step_response",
  release: "release_preparation_with_policy_review.step_response",
} as const;
const PAGE_TITLES = {
  [VALUES.original]: "Original requirement",
  [VALUES.each]: "Current task",
};
const TITLES = {
  [VALUES.design]: "Approved implementation plan",
  [VALUES.each]: "Current task",
  [VALUES.release]: "Release notes ↵",
};
const COMPONENT_TITLES = {
  ...TITLES,
  [VALUES.each]: "Current item",
};
const SAVE_ERROR = "Prompt title must be a non-empty single line.";

function makeDraft(): TemplateDraft {
  return parseTemplateBody({
    name: "Additional inputs",
    entry: "design",
    steps: {
      design: {
        provider: "codex",
        config: "Prepare the design.",
        routing: [{ when: true, to: "work" }],
      },
      each: {
        type: "for_each",
        items: "tasks",
        routing: [{ when: true, to: "work" }],
      },
      research_notes: {
        provider: "codex",
        config: "Prepare research notes.",
        routing: [{ when: true, to: "work" }],
      },
      release_preparation_with_policy_review: {
        provider: "codex",
        config: "Prepare release notes.",
        routing: [{ when: true, to: "work" }],
      },
      work: {
        provider: "codex",
        config: "Complete the task.",
        routing: [{ when: true, to: "end" }],
      },
    },
  });
}

interface StaticEditorProps {
  className?: string;
  draft: TemplateDraft;
  values: string[];
  titles?: Record<string, string>;
  titleErrors?: Record<string, string>;
}

function StaticEditor({ className, draft, values, titles = {}, titleErrors }: StaticEditorProps) {
  return (
    <div className={className}>
      <AdditionalInputsEditor
        draft={draft}
        excludeStepId="work"
        values={values}
        titles={titles}
        titleErrors={titleErrors}
        onChange={NOOP}
      />
    </div>
  );
}

function SectionHeading({ children }: { children: React.ReactNode }) {
  return <div className={styles.sectionHeading}>{children}</div>;
}

function EditorLabel() {
  return (
    <div className={styles.editorLabel}>
      <strong>Additional inputs</strong>
      <span>Select Original requirement to read the task&apos;s initial request.</span>
    </div>
  );
}

/** Development-only page for the additional-input design states. */
export function AdditionalInputsAnatomyPage() {
  const draft = useMemo(() => makeDraft(), []);
  return (
    <main className={styles.page}>
      <h1>Additional inputs editor</h1>
      <p className={styles.subtitle}>
        Original requirement is a built-in Turn input source. Current turn input is delivered only
        to starting executions.
      </p>
      <div className={styles.promptFormat}>
        <strong>PROMPT FORMAT</strong>
        <code># Additional Input: &lt;title&gt;</code>
      </div>

      <section className={`${styles.panel} ${styles.desktopPanel}`}>
        <SectionHeading>DESKTOP · AGENT / HUMAN / SUB-TEMPLATE</SectionHeading>
        <div className={styles.panelHeader}>Step Info</div>
        <div className={styles.panelBody}>
          <div className={styles.tabs}><span>Basic</span><strong>I/O</strong><span>Advanced</span></div>
          <EditorLabel />
          <StaticEditor
            className={styles.standardEditor}
            draft={draft}
            values={[VALUES.original, VALUES.each]}
            titles={PAGE_TITLES}
          />
          <div className={styles.mapping}>
            <strong>Input mapping</strong>
            <span>task</span>
            <code>each · item</code>
          </div>
          <p className={styles.note}>
            The current turn&apos;s startup input is delivered only to its starting execution.
          </p>
        </div>
      </section>

      <section className={`${styles.panel} ${styles.statesPanel}`}>
        <SectionHeading>REQUIRED STATES</SectionHeading>
        <div className={styles.statesBody}>
          <div className={styles.stateBlock}>
            <strong>Empty</strong>
            <StaticEditor className={styles.emptyEditor} draft={draft} values={[]} />
          </div>
          <div className={styles.stateBlock}>
            <strong>Missing prompt title</strong>
            <StaticEditor className={styles.stateEditor} draft={draft} values={[VALUES.research]} />
          </div>
          <div className={styles.stateBlock}>
            <strong>Save error</strong>
            <StaticEditor
              className={`${styles.stateEditor} ${styles.errorEditor}`}
              draft={draft}
              values={[VALUES.release]}
              titles={TITLES}
              titleErrors={{ [VALUES.release]: SAVE_ERROR }}
            />
          </div>
          <div className={styles.stateBlock}>
            <strong>Long source and title</strong>
            <StaticEditor
              className={styles.stateEditor}
              draft={draft}
              values={[VALUES.release]}
              titles={{
                [VALUES.release]: "Customer-facing release notes, risk summary, and rollout instructions",
              }}
            />
          </div>
        </div>
      </section>

      <section className={`${styles.panel} ${styles.narrowPanel}`}>
        <SectionHeading>NARROW SCREEN · 390 PX</SectionHeading>
        <div className={styles.narrowHeader}>EDIT STEP <span>×</span></div>
        <div className={styles.panelBody}>
          <div className={styles.tabs}><span>Basic</span><strong>I/O</strong><span>Advanced</span></div>
          <EditorLabel />
          <StaticEditor
            className={styles.standardEditor}
            draft={draft}
            values={[VALUES.original, VALUES.each]}
            titles={PAGE_TITLES}
          />
          <p className={styles.note}>Move buttons provide the same order change as drag and drop.</p>
          <div className={styles.narrowContinuation}>
            The current turn&apos;s startup input is delivered only to its starting execution.
          </div>
        </div>
      </section>
    </main>
  );
}

/** Development-only component sheet for the four required item states. */
export function AdditionalInputItemSheet() {
  const draft = useMemo(() => makeDraft(), []);
  return (
    <div className={styles.componentSheet} data-visual>
      <h1>Additional Input Item</h1>
      <p>Reference item: 320 × 150. Width fills the available inspector column.</p>
      <div className={styles.componentLabels}>
        <strong>FIRST ITEM</strong>
        <strong>LAST ITEM</strong>
        <strong>MISSING TITLE</strong>
        <strong>SAVE ERROR</strong>
      </div>
      <StaticEditor
        className={styles.componentEditor}
        draft={draft}
        values={[VALUES.design, VALUES.each, VALUES.research, VALUES.release]}
        titles={COMPONENT_TITLES}
        titleErrors={{ [VALUES.release]: SAVE_ERROR }}
      />
    </div>
  );
}
