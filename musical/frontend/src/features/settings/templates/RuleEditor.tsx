import { useEffect, useRef } from "react";

import { Button } from "../../../components/Button";
import { Chip } from "../../../components/Chip";
import { Icon } from "../../../components/icons";
import { Input } from "../../../components/Input";
import { Select } from "../../../components/Select";
import { Tabs } from "../../../components/Tabs";
import type { StepDraft, ToSpec, TransitionDraft, WhenCondition, WhenSpec } from "./model";
import { ListEditor } from "./ListEditor";
import { ruleFieldOptions } from "./options";
import styles from "./RuleEditor.module.css";

// 转移规则编辑浮层（点 ROUTES 行的 ✎ 弹出；design-spec §一.5：浮层绝对定位，
// 不挤压布局）。S3.3.3 定稿图把转移 in / contains_any 操作数列为 List Editor
// 复用点——值清单在这里用 ListEditor 编辑。

export interface RuleEditorProps {
  transition: TransitionDraft;
  fromStep: StepDraft | undefined;
  stepIds: string[];
  onPatch: (patch: Partial<TransitionDraft>) => void;
  onRemove: () => void;
  onClose: () => void;
}

const WHEN_TABS = [
  { key: "conditions", label: "CONDITIONS" },
  { key: "always", label: "ALWAYS" },
  { key: "otherwise", label: "OTHERWISE" },
];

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

export function RuleEditor({ transition, fromStep, stepIds, onPatch, onRemove, onClose }: RuleEditorProps) {
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onPointerDown = (event: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        onClose();
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [onClose]);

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

  const parsePositiveInt = (text: string): number | null => {
    if (text.trim() === "") return null;
    const value = Number(text);
    return Number.isInteger(value) && value > 0 ? value : null;
  };

  return (
    <div ref={rootRef} className={styles.editor} role="dialog" aria-label="edit rule">
      <div className={styles.head}>
        <span className="text-section-title">RULE · {transition.from}</span>
        <span className={styles.spacer} />
        <button type="button" className={styles.close} aria-label="close rule editor" onClick={onClose}>
          <Icon name="x" size={12} />
        </button>
      </div>

      <div className={styles.field}>
        <span className="text-field-label">WHEN</span>
        <Tabs
          fill
          tabs={WHEN_TABS}
          active={when.kind}
          onChange={(kind) => {
            if (kind === "conditions") {
              onPatch(patchWhen(transition, { kind: "conditions", conditions: [{ field: "status", op: "match", value: "completed", values: [] }] }));
            } else {
              onPatch(patchWhen(transition, { kind } as WhenSpec));
            }
          }}
        />
      </div>

      {isConditions &&
        when.conditions.map((condition, index) => {
          const fieldMeta = fieldOptions.find((option) => option.value === condition.field);
          const list = fieldMeta?.list ?? false;
          const multiValue = condition.op === "in" || condition.op === "contains_any";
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
                <ListEditor
                  values={condition.values}
                  onChange={(values) => patchCondition(index, { values })}
                  placeholder="+ value + ⏎ to add…"
                  ariaLabel={`condition ${index + 1} values`}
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
          <Icon name="plus" size={11} /> ADD CONDITION
        </Button>
      )}

      <div className={styles.field}>
        <span className="text-field-label">TO</span>
        <div className={styles.targets}>
          {stepIds.map((id) => (
            <Chip key={id} label={id} selected={targetIds.includes(id)} onClick={() => toggleStepTarget(id)} />
          ))}
          <Chip label="END" selected={transition.to.kind === "end"} onClick={() => setTarget("end", [])} />
          <Chip label="FAILED" selected={transition.to.kind === "failed"} onClick={() => setTarget("failed", [])} />
        </div>
      </div>

      <div className={styles.fieldPair}>
        <label className={styles.field}>
          <span className="text-field-label">MAX LOOPS · 回边迭代上限</span>
          <Input
            value={transition.maxLoops?.toString() ?? ""}
            onChange={(text) => {
              const value = parsePositiveInt(text);
              onPatch({ maxLoops: value === null ? undefined : Math.min(value, 10) });
            }}
            placeholder="default 3"
            ariaLabel="max loops"
          />
        </label>
        <label className={styles.field}>
          <span className="text-field-label">CONTINUE · 命中后继续评估</span>
          <Tabs
            fill
            tabs={[
              { key: "stop", label: "STOP" },
              { key: "continue", label: "CONTINUE" },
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
        </label>
      </div>

      {transition.to.kind === "failed" && (
        <label className={styles.field}>
          <span className="text-field-label">MESSAGE · 失败终止的错误信息</span>
          <Input
            value={transition.message ?? ""}
            onChange={(message) => onPatch({ message })}
            placeholder="optional"
            ariaLabel="failure message"
          />
        </label>
      )}

      <div className={styles.dangerZone}>
        <span className="text-note">删除同时移除画布上的对应连线</span>
        <Button variant="danger" onClick={onRemove}>
          <Icon name="trash-2" size={11} /> DELETE RULE
        </Button>
      </div>
    </div>
  );
}
