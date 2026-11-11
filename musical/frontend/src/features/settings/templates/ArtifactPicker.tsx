import { Chip } from "../../../components/Chip";
import { Select } from "../../../components/Select";
import type { TemplateDraft } from "./model";
import styles from "./ArtifactPicker.module.css";

// 产物 key 多选器（2026-11-07 改版新增）：I/O 页签的 Inputs（extra_inputs）与
// 模板设置抽屉的 Deliverables 共用。取值范围 = 本模板内其他步骤声明的产物 key
// （校验规则：每个 key 必须有写入步骤），不允许自由输入。
//
// 形态：已选 key 横排 chip（点击移除），下方下拉追加可选 key，条目右侧标注
// 写入步骤（from archer）。写入步骤被删后的遗留 key 保留显示（err 圆点），
// 由保存校验提示；没有任何可选 key 时显示白话空态提示。

export interface ArtifactPickerProps {
  draft: TemplateDraft;
  /** 当前编辑的步骤 id（自身的产物不算可选项）。Deliverables 场景传 "" 不排除。 */
  excludeStepId: string;
  values: string[];
  onChange: (next: string[]) => void;
}

export function ArtifactPicker({ draft, excludeStepId, values, onChange }: ArtifactPickerProps) {
  // key → 写入步骤 id（artifact key 模板内唯一，校验保证；取第一个写入者）
  const writers = new Map<string, string>();
  for (const step of draft.steps) {
    if (step.id === excludeStepId) continue;
    for (const entry of step.outputs) {
      if (entry.name !== "" && !writers.has(entry.name)) writers.set(entry.name, step.id);
    }
  }
  const stale = values.filter((key) => !writers.has(key));
  const available = [...writers.keys()].filter((key) => !values.includes(key));

  return (
    <div className={styles.picker}>
      {values.length > 0 && (
        <div className={styles.chips}>
          {values.map((key) => (
            <Chip
              key={key}
              label={key}
              selected
              dot={writers.has(key) ? "none" : "err"}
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
          options={available.map((key) => ({ value: key, label: key, hint: `from ${writers.get(key)}` }))}
          onChange={(key) => onChange([...values, key])}
          placeholder="add artifact…"
        />
      ) : (
        values.length === 0 &&
        stale.length === 0 && <div className="text-note">No artifacts available — declare an Artifact in another step first.</div>
      )}
    </div>
  );
}
