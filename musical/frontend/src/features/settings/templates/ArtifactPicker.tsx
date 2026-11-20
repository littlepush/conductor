import { Chip } from "../../../components/Chip";
import { Select } from "../../../components/Select";
import type { TemplateDraft } from "./model";
import { builtinArtifactOptions, ORIGINAL_REQUIREMENT_ARTIFACT } from "./model";
import styles from "./ArtifactPicker.module.css";

// 产物 key 多选器（2026-11-07 改版新增；v4 修订 #151）：I/O 页签的 Inputs
// （extra_inputs）与模板设置抽屉的 final_response 选择共用。取值范围 = 本模板
// 内其他步骤声明的产物 key + 各步骤的内置条目 <step_id>.step_response（下拉
// 显示「<步骤> · 执行输出 / 提交文本」，chip 保留数据键；detector 的 loop 不
// 进池——布尔值对注入无意义），不允许自由输入。
//
// 形态：已选 key 横排 chip（点击移除；内置条目显示友好名），下方下拉追加可选
// key，声明条目右侧标注写入步骤（from archer）。写入步骤被删后的遗留 key 保留
// 显示（err 圆点），由保存校验提示；没有任何可选 key 时显示白话空态提示。

export interface ArtifactPickerProps {
  draft: TemplateDraft;
  /** 当前编辑的步骤 id（自身的产物不算可选项）。模板级场景传 "" 不排除。 */
  excludeStepId: string;
  values: string[];
  onChange: (next: string[]) => void;
}

export interface ArtifactChoice {
  key: string;
  label: string;
  sourceLabel: string;
  hint?: string;
}

function readableSourceName(value: string): string {
  const words = value.replaceAll(/[_-]+/g, " ");
  return words === "" ? value : `${words[0].toUpperCase()}${words.slice(1)}`;
}

/** Whether a template already owns the reserved key as a legacy declaration. */
export function hasDeclaredOriginalRequirement(draft: TemplateDraft): boolean {
  return (
    (draft.inputs ?? []).includes(ORIGINAL_REQUIREMENT_ARTIFACT) ||
    draft.steps.some((step) =>
      step.outputs.some((entry) => entry.name === ORIGINAL_REQUIREMENT_ARTIFACT),
    )
  );
}

/** Build the artifact choices shared by prompt inputs and final response. */
export function buildArtifactChoices(draft: TemplateDraft, excludeStepId: string): ArtifactChoice[] {
  const others = draft.steps.filter((step) => step.id !== excludeStepId);
  const choices = new Map<string, ArtifactChoice>();
  for (const step of others) {
    for (const entry of step.outputs) {
      if (entry.name !== "" && !choices.has(entry.name)) {
        choices.set(entry.name, {
          key: entry.name,
          label: entry.name,
          sourceLabel: `${readableSourceName(step.id)} · ${readableSourceName(entry.name)}`,
          hint: `from ${step.id}`,
        });
      }
    }
  }
  for (const option of builtinArtifactOptions(others)) {
    if (!choices.has(option.key)) {
      const step = others.find((item) => option.key.startsWith(`${item.id}.`));
      const suffix = step ? option.key.slice(step.id.length + 1) : "";
      const sourceLabel = step?.type === "for_each" && suffix === "item"
        ? "Current iteration item"
        : step?.type === "for_each" && suffix === "index"
          ? "Current iteration index"
          : step?.type === "for_each" && suffix === "total"
            ? "Iteration total"
            : step?.type === "auto_reply" && suffix === "auto_reply"
              ? `${readableSourceName(step.id)} · auto_reply`
              : step
                ? `${readableSourceName(step.id)} · StepResponse`
                : option.label;
      choices.set(option.key, {
        key: option.key,
        label: option.label,
        sourceLabel,
      });
    }
  }
  for (const name of draft.inputs ?? []) {
    choices.set(name, {
      key: name,
      label: name,
      sourceLabel: `Template input · ${name}`,
      hint: "from Template input",
    });
  }
  if (!hasDeclaredOriginalRequirement(draft)) {
    choices.set(ORIGINAL_REQUIREMENT_ARTIFACT, {
      key: ORIGINAL_REQUIREMENT_ARTIFACT,
      label: "Original requirement",
      sourceLabel: "Original requirement · Turn input",
      hint: "from Turn input",
    });
  }
  return [...choices.values()];
}

export function ArtifactPicker({ draft, excludeStepId, values, onChange }: ArtifactPickerProps) {
  const choices = buildArtifactChoices(draft, excludeStepId);
  const keyLabel = new Map(choices.map((choice) => [choice.key, choice.label]));
  const originalRequirementIsDeclared = hasDeclaredOriginalRequirement(draft);
  const stale = values.filter((key) => !keyLabel.has(key));
  const available = choices.filter((choice) => !values.includes(choice.key));

  return (
    <div className={styles.picker}>
      {values.length > 0 && (
        <div className={styles.chips}>
          {values.map((key) => (
            <Chip
              key={key}
              label={
                key === ORIGINAL_REQUIREMENT_ARTIFACT && !originalRequirementIsDeclared
                  ? keyLabel.get(key) ?? key
                  : key
              }
              selected
              dot={keyLabel.has(key) ? "none" : "err"}
              onClick={() => onChange(values.filter((item) => item !== key))}
              onRemove={() => onChange(values.filter((item) => item !== key))}
            />
          ))}
        </div>
      )}
      {available.length > 0 ? (
        <Select
          className={styles.addSelect}
          value={null}
          options={available.map((choice) => ({ value: choice.key, label: choice.label, hint: choice.hint }))}
          onChange={(key) => onChange([...values, key])}
          placeholder="add artifact…"
        />
      ) : (
        values.length === 0 &&
        stale.length === 0 && <div className="text-note">No artifacts available — declare an Artifact in another step first.</div>
      )}
      {!originalRequirementIsDeclared && (
        <div className="text-note">
          Select Original requirement to read the task&apos;s initial request.
        </div>
      )}
      <div className="text-note">
        The current turn&apos;s startup input is delivered only to its starting execution.
      </div>
    </div>
  );
}
