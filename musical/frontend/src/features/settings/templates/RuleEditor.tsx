import { Button } from "../../../components/Button";
import { Chip } from "../../../components/Chip";
import { Icon } from "../../../components/icons";
import { Input } from "../../../components/Input";
import { Segmented } from "../../../components/Segmented";
import { Select } from "../../../components/Select";
import type { StepDraft, ToSpec, TransitionDraft, WhenCondition, WhenSpec } from "./model";
import { Field } from "./Field";
import { ListEditor } from "./ListEditor";
import { ruleFieldOptions } from "./options";
import styles from "./RuleEditor.module.css";

// 转移规则编辑表单（面板形态，Issue #97 起唯一形态）：由 TransitionPanel 挂载
// （外壳三段结构与 Delete rule footer 由面板承担，本组件只渲染规则字段），
// 可见性由画布连线选中状态驱动（点线 = 改规则）。
// 2026-11-07 改版：字段行改堆叠（标签在上、控件在下）；条件值有明确取值范围
// 的改用选择组件——status 只有 4 个终态，marker 契约的值域就是 pattern 枚举；
// json 契约字段值自由，保持文本输入。
// 2026-11-11（Issue #121 第 13 条）：To 目标从全量 chips 平铺改为下拉添加 +
// 已选 chips（带 × 移除）——步骤多的模板下平铺不可扩展。END / FAILED 是
// 排他终态目标，进同一个下拉（步骤名全小写，大写 END / FAILED 不会重名），
// 已选后不再出现在下拉里；切换目标类型直接在下拉里选另一项。

export interface RuleEditorProps {
  transition: TransitionDraft;
  fromStep: StepDraft | undefined;
  stepIds: string[];
  onPatch: (patch: Partial<TransitionDraft>) => void;
}

const WHEN_ITEMS = [
  { key: "conditions", label: "Conditions" },
  { key: "always", label: "Always" },
  { key: "otherwise", label: "Otherwise" },
];

/** status 条件的合法取值（四种终态，templates.md §4.1.1）。 */
const TERMINAL_STATUSES = ["completed", "failed", "error", "cancelled"];

function opsForField(field: string, list: boolean): { value: WhenCondition["op"]; label: string }[] {
  if (field === "status" || !list) {
    return [
      { value: "match", label: "=  match" },
      { value: "in", label: "∈  in" },
    ];
  }
  return [
    { value: "contains", label: "∋  contains" },
    { value: "contains_any", label: "∩  contains_any" },
  ];
}

function patchWhen(transition: TransitionDraft, when: WhenSpec): Partial<TransitionDraft> {
  // otherwise 不得声明 continue；continue 规则的 to 不得为 null / failed（§9）
  const patch: Partial<TransitionDraft> = { when };
  if (when.kind === "otherwise" && transition.continue === true) {
    patch.continue = false;
  }
  if (transition.to.kind !== "steps" && transition.continue === true) {
    patch.continue = false;
  }
  return patch;
}

/** 枚举值多选 chips（值域明确的条件操作数：status 终态 / marker pattern）。 */
function ValueChips({ pool, values, onToggle }: { pool: string[]; values: string[]; onToggle: (value: string) => void }) {
  return (
    <div className={styles.valueChips}>
      {pool.map((value) => (
        <Chip key={value} label={value} selected={values.includes(value)} onClick={() => onToggle(value)} />
      ))}
    </div>
  );
}

export function RuleEditor({ transition, fromStep, stepIds, onPatch }: RuleEditorProps) {
  const fieldOptions = ruleFieldOptions(fromStep);
  const when = transition.when;
  const isConditions = when.kind === "conditions";
  const multiTarget = transition.to.kind === "steps";
  const targetIds = transition.to.kind === "steps" ? transition.to.ids : [];

  const setTarget = (kind: ToSpec["kind"], ids: string[]) => {
    const to: ToSpec = kind === "end" ? { kind: "end" } : kind === "failed" ? { kind: "failed" } : { kind: "steps", ids };
    const patch: Partial<TransitionDraft> = { to };
    if (to.kind !== "steps" && transition.continue === true) patch.continue = false;
    onPatch(patch);
  };

  const toggleStepTarget = (id: string) => {
    const next = targetIds.includes(id) ? targetIds.filter((item) => item !== id) : [...targetIds, id];
    setTarget("steps", next);
  };

  // To 下拉池：未选中的步骤 + 未选中的终态（选中过的不再出现）
  const toOptions = [
    ...stepIds.filter((id) => !targetIds.includes(id)).map((id) => ({ value: id, label: id })),
    ...(transition.to.kind !== "end" ? [{ value: "END", label: "END" }] : []),
    ...(transition.to.kind !== "failed" ? [{ value: "FAILED", label: "FAILED" }] : []),
  ];

  const addTarget = (value: string) => {
    if (value === "END") {
      setTarget("end", []);
      return;
    }
    if (value === "FAILED") {
      setTarget("failed", []);
      return;
    }
    // 从终态切换到步骤目标：以空清单起步加入第一个目标
    const base = transition.to.kind === "steps" ? targetIds : [];
    setTarget("steps", [...base, value]);
  };

  const patchCondition = (index: number, patch: Partial<WhenCondition>) => {
    if (when.kind !== "conditions") return;
    const conditions = when.conditions.map((condition, i) => (i === index ? { ...condition, ...patch } : condition));
    // 字段类型变了操作符要跟着换（标量 ↔ 清单）
    const field = patch.field ?? conditions[index].field;
    const list = fieldOptions.find((option) => option.value === field)?.list ?? false;
    if (patch.field !== undefined) {
      const allowed = opsForField(field, list).map((op) => op.value);
      if (!allowed.includes(conditions[index].op)) {
        conditions[index] = {
          ...conditions[index],
          op: allowed[0],
          value: "",
          values: [],
        };
      }
    }
    onPatch(patchWhen(transition, { kind: "conditions", conditions }));
  };

  const toggleConditionValue = (index: number, value: string) => {
    if (when.kind !== "conditions") return;
    const condition = when.conditions[index];
    const values = condition.values.includes(value) ? condition.values.filter((item) => item !== value) : [...condition.values, value];
    patchCondition(index, { values });
  };

  const parsePositiveInt = (text: string): number | null => {
    if (text.trim() === "") return null;
    const value = Number(text);
    return Number.isInteger(value) && value > 0 ? value : null;
  };

  return (
    <div className={styles.editor} aria-label="edit rule">
      <Field label="When">
        <Segmented
          className={styles.seg}
          ariaLabel="when"
          items={WHEN_ITEMS}
          active={when.kind}
          onChange={(kind) => {
            if (kind === "conditions") {
              onPatch(patchWhen(transition, { kind: "conditions", conditions: [{ field: "status", op: "match", value: "completed", values: [] }] }));
            } else {
              onPatch(patchWhen(transition, { kind } as WhenSpec));
            }
          }}
        />
      </Field>

      {isConditions &&
        when.conditions.map((condition, index) => {
          const fieldMeta = fieldOptions.find((option) => option.value === condition.field);
          const list = fieldMeta?.list ?? false;
          const multiValue = condition.op === "in" || condition.op === "contains_any";
          // 值域：status = 四种终态；enum 条目 = 枚举值；其余（object 字段等）自由输入
          const enumEntry =
            condition.field !== "status"
              ? fromStep?.outputs.find(
                  (entry) => entry.format !== "origin" && entry.format.type === "enum" && condition.field === `output.${entry.name}`,
                )
              : undefined;
          const pool =
            condition.field === "status"
              ? TERMINAL_STATUSES
              : enumEntry && enumEntry.format !== "origin" && enumEntry.format.type === "enum"
                ? enumEntry.format.values ?? null
                : null;
          return (
            <div key={index} className={styles.condition}>
              <div className={styles.conditionRow}>
                <Select
                  className={styles.conditionField}
                  value={condition.field}
                  options={fieldOptions}
                  onChange={(field) => patchCondition(index, { field })}
                />
                <Select
                  className={styles.conditionOp}
                  value={condition.op}
                  options={opsForField(condition.field, list)}
                  onChange={(op) =>
                    patchCondition(index, {
                      op: op as WhenCondition["op"],
                      value: "",
                      values: [],
                    })
                  }
                />
                {when.conditions.length > 1 && (
                  <button
                    type="button"
                    className={styles.conditionRemove}
                    aria-label={`remove condition ${index + 1}`}
                    onClick={() =>
                      onPatch(
                        patchWhen(transition, {
                          kind: "conditions",
                          conditions: when.conditions.filter((_, i) => i !== index),
                        }),
                      )
                    }
                  >
                    <Icon name="x" size={11} />
                  </button>
                )}
              </div>
              {multiValue ? (
                pool !== null ? (
                  pool.length > 0 ? (
                    <ValueChips pool={pool} values={condition.values} onToggle={(value) => toggleConditionValue(index, value)} />
                  ) : (
                    <div className="text-note">Define the enum values first (I/O tab → Outputs).</div>
                  )
                ) : (
                  <ListEditor
                    values={condition.values}
                    onChange={(values) => patchCondition(index, { values })}
                    placeholder="value + ⏎ to add…"
                    ariaLabel={`condition ${index + 1} values`}
                  />
                )
              ) : pool !== null ? (
                <Select
                  className={styles.valueSelect}
                  value={condition.value}
                  options={(pool as string[]).map((value: string) => ({ value, label: value }))}
                  onChange={(value) => patchCondition(index, { value })}
                  placeholder={pool.length > 0 ? "—" : "define enum values first"}
                  disabled={pool.length === 0}
                />
              ) : (
                <Input
                  value={condition.value}
                  onChange={(value) => patchCondition(index, { value })}
                  placeholder={condition.field === "status" ? "completed" : "value"}
                  ariaLabel={`condition ${index + 1} value`}
                />
              )}
            </div>
          );
        })}
      {isConditions && (
        <Button
          variant="ghost"
          className={styles.addCondition}
          onClick={() =>
            onPatch(
              patchWhen(transition, {
                kind: "conditions",
                conditions: [...when.conditions, { field: "status", op: "match", value: "", values: [] }],
              }),
            )
          }
        >
          <Icon name="plus" size={11} /> Add condition
        </Button>
      )}

      <Field label="To">
        <Select
          className={styles.selectBox}
          value={null}
          options={toOptions}
          onChange={addTarget}
          placeholder={toOptions.length > 0 ? "add target…" : "all targets selected"}
          disabled={toOptions.length === 0}
        />
        <div className={styles.targets}>
          {transition.to.kind === "steps" &&
            targetIds.map((id) => <Chip key={id} label={id} selected onRemove={() => toggleStepTarget(id)} />)}
          {transition.to.kind === "end" && <Chip label="END" selected />}
          {transition.to.kind === "failed" && <Chip label="FAILED" selected />}
        </div>
      </Field>

      <Field label="Max loops">
        <Input
          className={styles.box}
          value={transition.maxLoops?.toString() ?? ""}
          onChange={(text) => {
            const value = parsePositiveInt(text);
            onPatch({ maxLoops: value === null ? undefined : Math.min(value, 10) });
          }}
          placeholder="3"
          ariaLabel="max loops"
        />
      </Field>
      <Field label="Continue">
        <Segmented
          className={styles.seg}
          ariaLabel="continue"
          items={[
            { key: "stop", label: "Stop" },
            { key: "continue", label: "Continue" },
          ]}
          active={transition.continue === true ? "continue" : "stop"}
          onChange={(key) => {
            if (key === "continue" && multiTarget) {
              onPatch({ continue: true });
            } else {
              onPatch({ continue: false });
            }
          }}
        />
      </Field>

      {transition.to.kind === "failed" && (
        <Field label="Message">
          <Input
            className={styles.box}
            value={transition.message ?? ""}
            onChange={(message) => onPatch({ message })}
            placeholder="optional"
            ariaLabel="failure message"
          />
        </Field>
      )}
    </div>
  );
}
