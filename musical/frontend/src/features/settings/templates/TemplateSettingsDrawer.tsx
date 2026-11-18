import { ListEditor } from "./ListEditor";
import { Input } from "../../../components/Input";
import { Segmented } from "../../../components/Segmented";
import { Select } from "../../../components/Select";
import type { TemplateDraft } from "./model";
import { builtinArtifactOptions, builtinLabelOf, parseLosslessNumber } from "./model";
import { artifactKeysOf } from "./options";
import { Field } from "./Field";
import { PanelShell } from "./PanelShell";
import styles from "./TemplateSettingsDrawer.module.css";

// 模板级设置面板：右栏默认态（未选中步骤 / 连线时展示，Issue #81）。
// 外壳走 PanelShell（Issue #122：标题 / 滚动内容 / footer 统一三段结构）；
// 表单字段 = 堆叠字段行（共享 Field）。2026-11-11（Issue #121 决策 1）：
// Deliverables 与 Formatter 两组设置从界面移除（v4 起 deliverables 字段整体
// 删除，不随草稿保留）；页面注释类文字（note / hint）全部清理。
// v4（#151）：final_response 的 key 空间 = artifacts 池（声明条目 + 内置条目
// <step_id>.step_response，后者在下拉里显示「<步骤> · 执行输出 / 提交文本」）。

export function parseOptionalInt(text: string): number | string | null {
  if (text.trim() === "") return null;
  const value = parseLosslessNumber(text);
  return typeof value === "number" && Number.isSafeInteger(value) && value > 0 ? value : text;
}

export function parseOptionalPositiveNumber(text: string): number | string | null {
  if (text.trim() === "") return null;
  const value = parseLosslessNumber(text);
  return typeof value === "number" && value > 0 ? value : text;
}

export interface TemplateSettingsFormProps {
  draft: TemplateDraft;
  onPatch: (patch: Partial<TemplateDraft>) => void;
}

/** 模板级字段表单（面板与 DEV 解剖壳共用）。 */
export function TemplateSettingsForm({ draft, onPatch }: TemplateSettingsFormProps) {
  // final_response 的 key 空间 = artifacts 池：声明条目 + 内置条目（友好名展示）
  const artifactOptions = [
    ...(draft.inputs ?? []).map((value) => ({ value, label: value })),
    ...artifactKeysOf(draft.steps).map((key) => ({ value: key, label: key })),
    ...builtinArtifactOptions(draft.steps).map((option) => ({ value: option.key, label: option.label })),
  ];
  const artifactLabelOf = (key: string): string => builtinLabelOf(key, draft.steps) ?? key;
  const stepOptions = draft.steps.map((step) => ({ value: step.id, label: step.id }));

  return (
    <>
      <div className={styles.sectionTitle}>Identity</div>
      <Field label="Name" section="name">
        <Input className={styles.box} value={draft.name} onChange={(name) => onPatch({ name })} placeholder="template name" ariaLabel="template name" />
      </Field>
      <Field label="Entry" section="entry">
        <Select
          className={styles.selectBox}
          value={draft.entry === "" ? null : draft.entry}
          options={stepOptions}
          onChange={(entry) => onPatch({ entry })}
          placeholder="—"
          disabled={stepOptions.length === 0}
        />
      </Field>

      <div className={styles.sectionTitle} data-section="inputs">Inputs</div>
      <ListEditor values={draft.inputs ?? []} onChange={(inputs) => onPatch({ inputs })} placeholder="input name" ariaLabel="template inputs" />
      {(draft.inputs ?? []).length === 0 && <div className="text-note">No inputs declared.</div>}
      <div className={styles.sectionTitle} data-section="final-response">Final reply · optional</div>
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
              finalResponse: key === "artifact" ? { kind: "artifact", key: artifactOptions[0]?.value ?? "" } : { kind: "last_step" },
            })
          }
        />
      </Field>
      {draft.finalResponse.kind === "artifact" && (
        <Field label="Key">
          <Select
            className={styles.selectBox}
            value={draft.finalResponse.key === "" ? null : draft.finalResponse.key}
            options={artifactOptions.map((option) => ({ value: option.value, label: artifactLabelOf(option.value) }))}
            onChange={(key) => onPatch({ finalResponse: { kind: "artifact", key } })}
            placeholder="—"
          />
        </Field>
      )}

      <div className={styles.sectionTitle}>Limits</div>
      <Field label="Timeout (s)" section="timeout_seconds">
        <Input
          className={styles.box}
          value={draft.timeoutSeconds?.toString() ?? ""}
          onChange={(text) => onPatch({ timeoutSeconds: parseOptionalPositiveNumber(text) })}
          placeholder="no limit"
          ariaLabel="turn timeout seconds"
        />
      </Field>
      <Field label="Max parallel" section="max_parallel">
        <Input
          className={styles.box}
          value={draft.maxParallel?.toString() ?? ""}
          onChange={(text) => {
            const value = parseOptionalInt(text);
            onPatch({ maxParallel: value });
          }}
          placeholder="3"
          ariaLabel="max parallel"
        />
      </Field>

      <div className={styles.sectionTitle}>On abnormal exit</div>
      <Field label="Action" section="on_abnormal_exit">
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
      <Field label="Max depth" section="max_resume_depth">
        <Input
          className={styles.box}
          value={draft.maxResumeDepth?.toString() ?? ""}
          onChange={(text) => {
            const value = parseOptionalInt(text);
            onPatch({ maxResumeDepth: value });
          }}
          placeholder="3"
          ariaLabel="max resume depth"
        />
      </Field>
    </>
  );
}

/** 模板级设置右栏面板：未选中步骤 / 连线时右栏默认展示（Issue #81），
 *  点画布顶栏模板名从其他面板切回。END 节点点击直达 Final reply 段
 *  （focusSection 定位 + 高亮，滚动与闪烁由 PanelShell 实现）。 */
export function TemplateSettingsPanel({
  draft,
  onPatch,
  focusSection,
  focusRequest,
}: TemplateSettingsFormProps & { focusSection?: string | null; focusRequest?: number }) {
  return (
    <PanelShell title="Template level" focusSection={focusSection} focusRequest={focusRequest}>
      <TemplateSettingsForm draft={draft} onPatch={onPatch} />
    </PanelShell>
  );
}
