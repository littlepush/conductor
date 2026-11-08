import { useEffect, useRef } from "react";

import { Drawer } from "../../../components/Drawer";
import { Input } from "../../../components/Input";
import { Segmented } from "../../../components/Segmented";
import { Select } from "../../../components/Select";
import type { MetadataEnvelope } from "../../../lib/api/types";
import { ArtifactPicker } from "./ArtifactPicker";
import type { TemplateDraft } from "./model";
import { artifactKeysOf, providerOptions } from "./options";
import styles from "./TemplateSettingsDrawer.module.css";

// 模板级设置抽屉（S3.3.1 右栏定稿）：entry / deliverables / final_response /
// limits / on_abnormal_exit / formatter 六组字段。点画布顶栏模板名打开，
// 修改直接进编辑草稿（画布 SAVE 一起提交，version 自增）。
// 表单本体是 TemplateSettingsForm——S3.3.1 解剖定标壳按定稿版式直接复用它。
// 2026-11-07 改版：与 Step Inspector 同一套堆叠字段行（标签行 + 下方通栏控件）、
// Deliverables 改用产物多选器（取值范围 = 各步骤声明的产物 key）。

export interface TemplateSettingsDrawerProps extends TemplateSettingsFormProps {
  open: boolean;
  onClose: () => void;
}

export function parseOptionalInt(text: string): number | null {
  if (text.trim() === "") return null;
  const value = Number(text);
  return Number.isInteger(value) && value > 0 ? value : null;
}

export interface TemplateSettingsFormProps {
  draft: TemplateDraft;
  metadata: MetadataEnvelope | null;
  isNew: boolean;
  onPatch: (patch: Partial<TemplateDraft>) => void;
}

/** 堆叠字段行：标签行（左标签 + 右侧短注记）+ 下方通栏控件；与 Step Inspector 同一版式。 */
function Field({ label, note, hint, children }: { label: string; note?: string; hint?: string; children: React.ReactNode }) {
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

/** 六组字段表单（抽屉与 S3.3.1 解剖壳共用）。 */
export function TemplateSettingsForm({ draft, metadata, isNew, onPatch }: TemplateSettingsFormProps) {
  const artifactKeys = artifactKeysOf(draft.steps);
  const stepOptions = draft.steps.map((step) => ({ value: step.id, label: step.id }));

  return (
    <>
      <div className={styles.sectionTitle}>Identity</div>
      <Field label="Name" hint={isNew ? undefined : "Rename creates a new template and deletes the old one. The version resets to 1."}>
        <Input className={styles.box} value={draft.name} onChange={(name) => onPatch({ name })} placeholder="template name" ariaLabel="template name" />
      </Field>
      <Field label="Entry">
        <Select
          className={styles.selectBox}
          value={draft.entry === "" ? null : draft.entry}
          options={stepOptions}
          onChange={(entry) => onPatch({ entry })}
          placeholder="—"
          disabled={stepOptions.length === 0}
        />
      </Field>

      <div className={styles.sectionTitle}>Deliverables · optional</div>
      <ArtifactPicker draft={draft} excludeStepId="" values={draft.deliverables} onChange={(deliverables) => onPatch({ deliverables })} />

      <div className={styles.sectionTitle} data-section="final-response">Final response · optional</div>
      <Field label="Source">
        <Segmented
          className={styles.seg}
          ariaLabel="final response source"
          items={[
            { key: "last_step", label: "last step" },
            { key: "artifact", label: "artifact" },
          ]}
          active={draft.finalResponse.kind}
          onChange={(key) =>
            onPatch({
              finalResponse: key === "artifact" ? { kind: "artifact", key: artifactKeys[0] ?? "" } : { kind: "last_step" },
            })
          }
        />
      </Field>
      {draft.finalResponse.kind === "artifact" && (
        <Field label="Key">
          <Select
            className={styles.selectBox}
            value={draft.finalResponse.key === "" ? null : draft.finalResponse.key}
            options={artifactKeys.map((key) => ({ value: key, label: key }))}
            onChange={(key) => onPatch({ finalResponse: { kind: "artifact", key } })}
            placeholder="—"
          />
        </Field>
      )}
      <div className={`text-note ${styles.hint}`}>Runs that end failed or cancelled always answer empty.</div>

      <div className={styles.sectionTitle}>Limits</div>
      <Field label="Timeout (s)" hint="Turn time limit.">
        <Input
          className={styles.box}
          value={draft.timeoutSeconds?.toString() ?? ""}
          onChange={(text) => onPatch({ timeoutSeconds: parseOptionalInt(text) })}
          placeholder="no limit"
          ariaLabel="turn timeout seconds"
        />
      </Field>
      <Field label="Max parallel" note="1-8" hint="The formatter job counts toward this limit.">
        <Input
          className={styles.box}
          value={draft.maxParallel?.toString() ?? ""}
          onChange={(text) => {
            const value = parseOptionalInt(text);
            onPatch({ maxParallel: value === null ? null : Math.min(value, 8) });
          }}
          placeholder="3"
          ariaLabel="max parallel"
        />
      </Field>

      <div className={styles.sectionTitle}>On abnormal exit</div>
      <Field label="Action">
        <Segmented
          className={styles.seg}
          ariaLabel="on abnormal exit"
          items={[
            { key: "restart", label: "restart" },
            { key: "resume", label: "resume" },
          ]}
          active={draft.onAbnormalExit}
          onChange={(key) => onPatch({ onAbnormalExit: key as TemplateDraft["onAbnormalExit"] })}
        />
      </Field>
      <Field
        label="Max depth"
        note="1-10"
        hint="On resume, broken steps rerun and artifact / loop budgets carry over. Parallel templates cannot resume."
      >
        <Input
          className={styles.box}
          value={draft.maxResumeDepth?.toString() ?? ""}
          onChange={(text) => {
            const value = parseOptionalInt(text);
            onPatch({ maxResumeDepth: value === null ? null : Math.min(value, 10) });
          }}
          placeholder="3"
          ariaLabel="max resume depth"
        />
      </Field>

      <div className={styles.sectionTitle}>Formatter · optional</div>
      <Field label="Provider">
        <Select
          className={styles.selectBox}
          value={draft.formatter?.provider ?? null}
          options={providerOptions(metadata, draft.formatter?.provider)}
          onChange={(provider) => onPatch({ formatter: { provider, agent: draft.formatter?.agent ?? null } })}
          placeholder="—"
        />
      </Field>
      <Field
        label="Agent"
        hint="Shared by every step that declares a format. If formatting fails the turn ends without transitions."
      >
        <Input
          className={styles.box}
          value={draft.formatter?.agent ?? ""}
          onChange={(agent) =>
            onPatch({
              formatter: draft.formatter === null ? { provider: "", agent } : { ...draft.formatter, agent },
            })
          }
          placeholder="default agent"
          ariaLabel="formatter agent"
        />
      </Field>
    </>
  );
}

export function TemplateSettingsDrawer({
  open,
  onClose,
  draft,
  metadata,
  isNew,
  onPatch,
  focusSection,
}: TemplateSettingsDrawerProps & { focusSection?: string | null }) {
  const bodyRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open || !focusSection) return;
    const timer = setTimeout(() => {
      const el = bodyRef.current?.querySelector(`[data-section="${focusSection}"]`);
      if (!el) return;
      el.scrollIntoView({ block: "start", behavior: "smooth" });
      el.classList.add(styles.sectionFlash);
      setTimeout(() => el.classList.remove(styles.sectionFlash), 1600);
    }, 60);
    return () => clearTimeout(timer);
  }, [open, focusSection]);
  return (
    <Drawer open={open} onClose={onClose} width={420} className={styles.drawer}>
      <div className={styles.head}>
        <span className={styles.headTitle}>Template level</span>
        <span className={styles.headNote}>saved with SAVE · version bumps server-side</span>
      </div>
      <div ref={bodyRef} className={`${styles.body} overlay-scroll`}>
        <TemplateSettingsForm draft={draft} metadata={metadata} isNew={isNew} onPatch={onPatch} />
      </div>
    </Drawer>
  );
}
