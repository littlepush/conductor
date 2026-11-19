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

export function ArtifactPicker({ draft, excludeStepId, values, onChange }: ArtifactPickerProps) {
  const others = draft.steps.filter((step) => step.id !== excludeStepId);
  const originalRequirementIsDeclared =
    (draft.inputs ?? []).includes(ORIGINAL_REQUIREMENT_ARTIFACT) ||
    draft.steps.some((step) =>
      step.outputs.some((entry) => entry.name === ORIGINAL_REQUIREMENT_ARTIFACT),
    );
  // key → 显示名：声明条目显示 key 本身，内置条目显示友好名（执行输出 / 提交文本）
  const keyLabel = new Map<string, string>();
  const declaredWriter = new Map<string, string>();
  for (const step of others) {
    for (const entry of step.outputs) {
      if (entry.name !== "") {
        keyLabel.set(entry.name, entry.name);
        declaredWriter.set(entry.name, step.id);
      }
    }
  }
  for (const option of builtinArtifactOptions(others)) {
    if (!keyLabel.has(option.key)) keyLabel.set(option.key, option.label);
  }
  for (const name of draft.inputs ?? []) {
    keyLabel.set(name, name);
    declaredWriter.set(name, "Template input");
  }
  if (!originalRequirementIsDeclared) {
    keyLabel.set(ORIGINAL_REQUIREMENT_ARTIFACT, "Original requirement");
    declaredWriter.set(ORIGINAL_REQUIREMENT_ARTIFACT, "Turn input");
  }
  const stale = values.filter((key) => !keyLabel.has(key));
  const available = [...keyLabel.keys()].filter((key) => !values.includes(key));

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
          options={available.map((key) => {
            const writer = declaredWriter.get(key);
            return { value: key, label: keyLabel.get(key) ?? key, ...(writer ? { hint: `from ${writer}` } : {}) };
          })}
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
