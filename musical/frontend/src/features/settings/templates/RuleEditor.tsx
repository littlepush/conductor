import { Chip } from "../../../components/Chip";
import { Input } from "../../../components/Input";
import { Segmented } from "../../../components/Segmented";
import { Select } from "../../../components/Select";
import type { BranchDraft, BranchWhen, StepDraft, ToSpec, WhenOperator } from "./model";
import { Field } from "./Field";
import { ListEditor } from "./ListEditor";
import styles from "./RuleEditor.module.css";

// 分支编辑表单（协议 v3，#134 §4.6）：由 TransitionPanel 挂载（外壳三段结构与
// Delete branch footer 由面板承担），可见性由画布连线选中状态驱动（点线 = 改
// 分支）。分支属于某个结果的路由表——面板第一个字段 "Result" 说明当前处理的
// 是哪个结果（response 或某个结构化条目），切换即把分支挪到那张表。
// When 三态：Value（对所属结果取值的条件）/ Always（when: true 无条件命中）/
// Otherwise（默认分支，表内最后、此前全不命中时生效）。
// 命中行为标题用名词短语 "On Match Action"（#129：不用动词 Continue 当标题，
// 且标题不得与选项值同名）。v3 无 status 条件 / to:"failed" / max_loops。

export interface RuleEditorProps {
  /** 分支所属的源步骤（结果清单与取值域来自它）。 */
  step: StepDraft | undefined;
  /** 当前分支所在的结果名（"response" 或条目名）。 */
  result: string;
  branch: BranchDraft;
  stepIds: string[];
  onPatch: (patch: Partial<BranchDraft>) => void;
  /** 把分支挪到同一步骤的另一张路由表（Result 字段切换时）。 */
  onMoveTable: (result: string) => void;
}

const WHEN_ITEMS = [
  { key: "value", label: "Value" },
  { key: "true", label: "Always" },
  { key: "otherwise", label: "Otherwise" },
];

/** 本步骤可挂路由表的结果：response + 结构化条目（origin / object 不带表）。 */
function routableResults(step: StepDraft | undefined): { value: string; label: string; list: boolean; enumValues: string[] | null }[] {
  if (!step) return [];
  const results: { value: string; label: string; list: boolean; enumValues: string[] | null }[] = [
    { value: "response", label: "response", list: false, enumValues: null },
  ];
  for (const entry of step.outputs) {
    if (entry.format === "origin" || typeof entry.format !== "object") continue;
    if (entry.format.type === "object") continue; // object 条目不支持路由（v3 校验拒绝）
    results.push({
      value: entry.name,
      label: entry.name,
      list: entry.format.type === "list",
      enumValues: entry.format.type === "enum" ? entry.format.values ?? [] : null,
    });
  }
  return results;
}

function opsForDomain(list: boolean): { value: WhenOperator; label: string }[] {
  if (list) {
    return [
      { value: "contains", label: "∋  contains" },
      { value: "contains_any", label: "∩  contains_any" },
    ];
  }
  return [
    { value: "match", label: "=  match" },
    { value: "in", label: "∈  in" },
  ];
}

function patchWhen(branch: BranchDraft, when: BranchWhen): Partial<BranchDraft> {
  // otherwise 不得声明 continue；continue 分支的 to 不得为 end（§9）
  const patch: Partial<BranchDraft> = { when };
  if (when.kind === "otherwise" && branch.continue === true) {
    patch.continue = false;
  }
  if (branch.to.kind !== "steps" && branch.continue === true) {
    patch.continue = false;
  }
  return patch;
}

/** 枚举值多选 chips（值域明确的结果：enum 条目取值）。 */
function ValueChips({ pool, values, onToggle }: { pool: string[]; values: string[]; onToggle: (value: string) => void }) {
  return (
    <div className={styles.valueChips}>
      {pool.map((value) => (
        <Chip key={value} label={value} selected={values.includes(value)} onClick={() => onToggle(value)} />
      ))}
    </div>
  );
}

export function RuleEditor({ step, result, branch, stepIds, onPatch, onMoveTable }: RuleEditorProps) {
  const results = routableResults(step);
  const resultMeta = results.find((item) => item.value === result) ?? results[0];
  const when = branch.when;
  const isValue = when.kind === "value";
  const listDomain = resultMeta?.list ?? false;
  const enumPool = resultMeta?.enumValues ?? null;
  const multiValue = isValue && (when.op === "in" || when.op === "contains_any");
  const targetIds = branch.to.kind === "steps" ? branch.to.ids : [];

  const setTarget = (kind: ToSpec["kind"], ids: string[]) => {
    const to: ToSpec = kind === "end" ? { kind: "end" } : { kind: "steps", ids };
    const patch: Partial<BranchDraft> = { to };
    if (to.kind !== "steps" && branch.continue === true) patch.continue = false;
    onPatch(patch);
  };

  const toggleStepTarget = (id: string) => {
    const next = targetIds.includes(id) ? targetIds.filter((item) => item !== id) : [...targetIds, id];
    setTarget("steps", next);
  };

  // To 下拉池：未选中的步骤 + 未选中的 END 终态（选中过的不再出现）
  const toOptions = [
    ...stepIds.filter((id) => !targetIds.includes(id)).map((id) => ({ value: id, label: id })),
    ...(branch.to.kind !== "end" ? [{ value: "END", label: "END" }] : []),
  ];

  const addTarget = (value: string) => {
    if (value === "END") {
      setTarget("end", []);
      return;
    }
    // 从终态切换到步骤目标：以空清单起步加入第一个目标
    const base = branch.to.kind === "steps" ? targetIds : [];
    setTarget("steps", [...base, value]);
  };

  const setValueWhen = (op: WhenOperator) => {
    onPatch(patchWhen(branch, { kind: "value", op, value: "", values: [] }));
  };

  const toggleValue = (value: string) => {
    if (when.kind !== "value") return;
    if (when.op === "in" || when.op === "contains_any") {
      const values = when.values.includes(value) ? when.values.filter((item) => item !== value) : [...when.values, value];
      onPatch(patchWhen(branch, { ...when, values }));
    } else {
      onPatch(patchWhen(branch, { ...when, value }));
    }
  };

  return (
    <div className={styles.editor} aria-label="edit branch">
      <Field label="Result">
        <Select
          className={styles.selectBox}
          value={result}
          options={results.map((item) => ({ value: item.value, label: item.label }))}
          onChange={(next) => {
            if (next !== result) onMoveTable(next);
          }}
        />
      </Field>

      <Field label="When">
        <Segmented
          className={styles.seg}
          ariaLabel="when"
          items={WHEN_ITEMS}
          active={when.kind}
          onChange={(kind) => {
            if (kind === "value") {
              setValueWhen(listDomain ? "contains" : "match");
            } else {
              onPatch(patchWhen(branch, { kind } as BranchWhen));
            }
          }}
        />
      </Field>

      {isValue && (
        <div className={styles.condition}>
          <div className={styles.conditionRow}>
            <Select
              className={styles.conditionOp}
              value={when.op}
              options={opsForDomain(listDomain)}
              onChange={(op) => setValueWhen(op as WhenOperator)}
            />
          </div>
          {multiValue ? (
            enumPool !== null ? (
              enumPool.length > 0 ? (
                <ValueChips pool={enumPool} values={when.values} onToggle={toggleValue} />
              ) : (
                <div className="text-note">Define the enum values first (I/O tab → Outputs).</div>
              )
            ) : (
              <ListEditor
                values={when.values}
                onChange={(values) => onPatch(patchWhen(branch, { ...when, values }))}
                placeholder="value + ⏎ to add…"
                ariaLabel="condition values"
              />
            )
          ) : enumPool !== null ? (
            <Select
              className={styles.valueSelect}
              value={when.value}
              options={enumPool.map((value) => ({ value, label: value }))}
              onChange={(value) => onPatch(patchWhen(branch, { ...when, value }))}
              placeholder={enumPool.length > 0 ? "—" : "define enum values first"}
              disabled={enumPool.length === 0}
            />
          ) : (
            <Input
              value={when.value}
              onChange={(value) => onPatch(patchWhen(branch, { ...when, value }))}
              placeholder="value"
            />
          )}
        </div>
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
          {branch.to.kind === "steps" &&
            targetIds.map((id) => <Chip key={id} label={id} selected onRemove={() => toggleStepTarget(id)} />)}
          {branch.to.kind === "end" && <Chip label="END" selected />}
        </div>
      </Field>

      <Field label="On Match Action">
        <Segmented
          className={styles.seg}
          ariaLabel="on match action"
          items={[
            { key: "stop", label: "Stop" },
            { key: "continue", label: "Continue" },
          ]}
          active={branch.continue === true ? "continue" : "stop"}
          onChange={(key) => onPatch({ continue: key === "continue" })}
        />
      </Field>
    </div>
  );
}
