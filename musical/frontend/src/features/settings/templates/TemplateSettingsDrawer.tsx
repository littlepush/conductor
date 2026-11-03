import { Drawer } from "../../../components/Drawer";
import { Input } from "../../../components/Input";
import { Select } from "../../../components/Select";
import { Tabs } from "../../../components/Tabs";
import type { MetadataEnvelope } from "../../../lib/api/types";
import type { TemplateDraft } from "./model";
import { ListEditor } from "./ListEditor";
import { artifactKeysOf, providerOptions } from "./options";
import styles from "./TemplateSettingsDrawer.module.css";

// 模板级设置抽屉（S3.3.1 右栏定稿）：entry / deliverables / final_response /
// limits / on_abnormal_exit / formatter 六组字段。点画布顶栏模板名打开，
// 修改直接进编辑草稿（画布 SAVE 一起提交，version 自增）。
// 表单本体是 TemplateSettingsForm——S3.3.1 解剖定标壳按定稿版式直接复用它。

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

/** 六组字段表单（抽屉与 S3.3.1 解剖壳共用）。 */
export function TemplateSettingsForm({ draft, metadata, isNew, onPatch }: TemplateSettingsFormProps) {
  const artifactKeys = artifactKeysOf(draft.steps);
  const stepOptions = draft.steps.map((step) => ({ value: step.id, label: step.id }));

  return (
    <>
      <div className="text-section-title">IDENTITY</div>
      <label className={styles.field}>
        <span className="text-field-label">NAME</span>
        <Input value={draft.name} onChange={(name) => onPatch({ name })} placeholder="template name" ariaLabel="template name" />
        {!isNew && <span className={`text-note ${styles.hint}`}>rename = create new + delete old（version 重置为 1）</span>}
      </label>
      <label className={styles.field}>
        <span className="text-field-label">ENTRY · 入口步骤</span>
        <Select
          value={draft.entry === "" ? null : draft.entry}
          options={stepOptions}
          onChange={(entry) => onPatch({ entry })}
          placeholder="—"
          disabled={stepOptions.length === 0}
        />
      </label>

      <div className="text-section-title">DELIVERABLES · optional</div>
      <div className={`text-note ${styles.hint}`}>KEYS（must have a writer）</div>
      <ListEditor values={draft.deliverables} onChange={(deliverables) => onPatch({ deliverables })} ariaLabel="deliverables" />

      <div className="text-section-title">FINAL RESPONSE · optional</div>
      <label className={styles.field}>
        <span className="text-field-label">SOURCE</span>
        <Tabs
          fill
          tabs={[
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
      </label>
      {draft.finalResponse.kind === "artifact" && (
        <label className={styles.field}>
          <span className="text-field-label">KEY</span>
          <Select
            value={draft.finalResponse.key === "" ? null : draft.finalResponse.key}
            options={artifactKeys.map((key) => ({ value: key, label: key }))}
            onChange={(key) => onPatch({ finalResponse: { kind: "artifact", key } })}
            placeholder="—"
          />
        </label>
      )}
      <div className={`text-note ${styles.hint}`}>失败/取消终态回复恒为空 · 仅 {"{artifact:key}"} 一种形态</div>

      <div className="text-section-title">LIMITS</div>
      <label className={styles.field}>
        <span className="text-field-label">TIMEOUT S · turn 总时长上限</span>
        <Input
          value={draft.timeoutSeconds?.toString() ?? ""}
          onChange={(text) => onPatch({ timeoutSeconds: parseOptionalInt(text) })}
          placeholder="empty = no limit"
          ariaLabel="turn timeout seconds"
        />
      </label>
      <label className={styles.field}>
        <span className="text-field-label">MAX PARALLEL · 1-8</span>
        <Input
          value={draft.maxParallel?.toString() ?? ""}
          onChange={(text) => {
            const value = parseOptionalInt(text);
            onPatch({ maxParallel: value === null ? null : Math.min(value, 8) });
          }}
          placeholder="3"
          ariaLabel="max parallel"
        />
        <span className={`text-note ${styles.hint}`}>1-8 · formatter job 计入</span>
      </label>

      <div className="text-section-title">ON ABNORMAL EXIT</div>
      <label className={styles.field}>
        <span className="text-field-label">ACTION · 异常收尾后再输入的处理</span>
        <Tabs
          fill
          tabs={[
            { key: "restart", label: "restart" },
            { key: "resume", label: "resume" },
          ]}
          active={draft.onAbnormalExit}
          onChange={(key) => onPatch({ onAbnormalExit: key as TemplateDraft["onAbnormalExit"] })}
        />
      </label>
      <label className={styles.field}>
        <span className="text-field-label">MAX DEPTH · 接续链长度上限 1-10</span>
        <Input
          value={draft.maxResumeDepth?.toString() ?? ""}
          onChange={(text) => {
            const value = parseOptionalInt(text);
            onPatch({ maxResumeDepth: value === null ? null : Math.min(value, 10) });
          }}
          placeholder="3"
          ariaLabel="max resume depth"
        />
        <span className={`text-note ${styles.hint}`}>1-10 · resume 时断开步骤重跑 + 产物/循环预算链上继承 · parallel 模板禁 resume</span>
      </label>

      <div className="text-section-title">FORMATTER · optional</div>
      <label className={styles.field}>
        <span className="text-field-label">PROVIDER</span>
        <Select
          value={draft.formatter?.provider ?? null}
          options={providerOptions(metadata, draft.formatter?.provider)}
          onChange={(provider) => onPatch({ formatter: { provider, agent: draft.formatter?.agent ?? null } })}
          placeholder="—"
        />
      </label>
      <label className={styles.field}>
        <span className="text-field-label">AGENT</span>
        <Input
          value={draft.formatter?.agent ?? ""}
          onChange={(agent) =>
            onPatch({
              formatter: draft.formatter === null ? { provider: "", agent } : { ...draft.formatter, agent },
            })
          }
          placeholder="empty = default agent"
          ariaLabel="formatter agent"
        />
        <span className={`text-note ${styles.hint}`}>
          声明了 format 的步骤共用 · 槽位 {"<step>"}__formatter · 失败 turn 直接 format_failed 不走转移
        </span>
      </label>
    </>
  );
}

export function TemplateSettingsDrawer({ open, onClose, draft, metadata, isNew, onPatch }: TemplateSettingsDrawerProps) {
  return (
    <Drawer open={open} onClose={onClose} width={420} className={styles.drawer}>
      <div className={styles.head}>
        <span className="text-section-title">TEMPLATE LEVEL</span>
        <span className={styles.headNote}>saved with SAVE · version bumps server-side</span>
      </div>
      <div className={`${styles.body} overlay-scroll`}>
        <TemplateSettingsForm draft={draft} metadata={metadata} isNew={isNew} onPatch={onPatch} />
      </div>
    </Drawer>
  );
}
