import { Chip } from "../../../components/Chip";
import { Icon } from "../../../components/icons";
import { Input } from "../../../components/Input";
import { Segmented } from "../../../components/Segmented";
import { Select } from "../../../components/Select";
import type { BranchDraft, BranchWhen, StepDraft, ToSpec, WhenOperator } from "./model";
import { Field } from "./Field";
import { ListEditor } from "./ListEditor";
import styles from "./RuleEditor.module.css";

// Result 分支总表面板（协议 v3，#143 改版）：由 TransitionPanel 挂载，一张
// Result 路由表的**全部分支**平铺为 if / else if / ... / else 段落列表——
// 一个段落对应一根（或多根，多目标）画布线；选中段落与画布选中线双向联动
// （onSelectBranch ←→ selectedEdgeId）。
// 顶部模式二态（用户定稿）：Conditional（值条件序列 + 可选 else）/ Always
// （when: true 唯一段）。多分支时 Always 禁用，提示「必须先把所有的
// conditional 分支删除，才能改成 always」。else = 协议默认分支
// （when: "otherwise"，表内最后、此前全不命中时生效）。
// 命中行为用名词短语 "On Match Action"（#129）。v3 无 status 条件 /
// to:"failed" / max_loops。

export interface RuleEditorProps {
  /** 分支表所属的源步骤（结果清单与取值域来自它）。 */
  step: StepDraft | undefined;
  /** 当前表的结果名（"response" 或条目名）。 */
  result: string;
  /** 当前表的全部分支（按声明序 = 评估序）。 */
  branches: BranchDraft[];
  /** 当前选中的分支 id（画布线选中联动；无选中为 null）。 */
  selectedBranchId: string | null;
  stepIds: string[];
  /** 按分支 id 打补丁。 */
  onPatchBranch: (branchId: string, patch: Partial<BranchDraft>) => void;
  /** 把整张表挪到同一步骤的另一张结果（Result 切换时）。 */
  onMoveTable: (result: string) => void;
  /** 段落选中（反向联动：面板 → 画布选中线）。 */
  onSelectBranch: (branchId: string) => void;
  /** 在指定下标前插入一个空值条件分支。 */
  onAddBranch: (beforeIndex: number) => void;
  /** 模式切换：true = 转 Always（丢弃条件保留 to）；false = 转 Conditional（首个 if 段条件置空）。 */
  onSetMode: (always: boolean) => void;
}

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

/** Always 模式在多分支时禁用的提示文案（用户定稿原文）。 */
const ALWAYS_DISABLED_HINT = "必须先把所有的 conditional 分支删除，才能改成 always";

export function RuleEditor({ step, result, branches, selectedBranchId, stepIds, onPatchBranch, onMoveTable, onSelectBranch, onAddBranch, onSetMode }: RuleEditorProps) {
  const results = routableResults(step);
  const resultMeta = results.find((item) => item.value === result) ?? results[0];
  const listDomain = resultMeta?.list ?? false;
  const enumPool = resultMeta?.enumValues ?? null;

  // 表模式：Always = 恰一个 when:true 分支；Conditional = 其余全部形态
  const isAlwaysMode =
    branches.length === 1 && branches[0].when.kind === "true";
  const hasElse = branches.some((branch) => branch.when.kind === "otherwise");
  // Always 可切换 = 全部是值条件段（无 else、无 true 段以外的形态）；有多分支或有 else 即禁止
  const alwaysAllowed = branches.every((branch) => branch.when.kind === "value") && !hasElse;
  const mode = isAlwaysMode ? "always" : "conditional";

  return (
    <div className={styles.editor} aria-label="edit branch table">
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

      <Field label="Mode">
        <Segmented
          className={styles.seg}
          ariaLabel="table mode"
          items={[
            { key: "conditional", label: "Conditional" },
            { key: "always", label: "Always" },
          ]}
          active={mode}
          disabledKeys={mode === "conditional" && !alwaysAllowed ? ["always"] : []}
          disabledHint={ALWAYS_DISABLED_HINT}
          onChange={(key) => onSetMode(key === "always")}
        />
      </Field>

      {branches.map((branch, index) => {
        const isDefault = branch.when.kind === "otherwise";
        const selected = selectedBranchId !== null && branch.id === selectedBranchId;
        const stage = isDefault ? "else" : index === 0 ? "if" : "else if";
        const when = branch.when;
        const whenValue = when.kind === "value" ? when : null;
        const multiValue = whenValue !== null && (whenValue.op === "in" || whenValue.op === "contains_any");
        const targetIds = branch.to.kind === "steps" ? branch.to.ids : [];

        const setTarget = (kind: ToSpec["kind"], ids: string[]) => {
          const to: ToSpec = kind === "end" ? { kind: "end" } : { kind: "steps", ids };
          const patch: Partial<BranchDraft> = { to };
          if (to.kind !== "steps" && branch.continue === true) patch.continue = false;
          onPatchBranch(branch.id, patch);
        };

        const toOptions = [
          ...stepIds.filter((id) => !targetIds.includes(id)).map((id) => ({ value: id, label: id })),
          ...(branch.to.kind !== "end" ? [{ value: "END", label: "END" }] : []),
        ];

        const addTarget = (value: string) => {
          if (value === "END") {
            setTarget("end", []);
            return;
          }
          const base = branch.to.kind === "steps" ? targetIds : [];
          setTarget("steps", [...base, value]);
        };

        const setValueWhen = (op: WhenOperator) => {
          onPatchBranch(branch.id, patchWhen(branch, { kind: "value", op, value: "", values: [] }));
        };



        return (
          <div
            key={branch.id}
            className={`${styles.branchRow} ${selected ? styles.branchRowSelected : ""}`}
            data-selected={selected || undefined}
            onClick={() => onSelectBranch(branch.id)}
            role="button"
            tabIndex={0}
            aria-pressed={selected}
            aria-label={`branch ${index + 1} (${stage})`}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                onSelectBranch(branch.id);
              }
            }}
          >
            <div className={styles.branchStageRow}>
              <span className={styles.branchStage}>{stage}</span>
              {branch.continue === true && <span className={styles.branchContinue}>→ next</span>}
            </div>
            {isDefault ? null : (
              <div className={styles.condition}>
                <div className={styles.conditionRow}>
                  <Select
                    className={styles.conditionOp}
                    value={when.kind === "value" ? when.op : "match"}
                    options={opsForDomain(listDomain)}
                    onChange={(op) => setValueWhen(op as WhenOperator)}
                  />
                </div>
                {whenValue !== null ? (
                  multiValue ? (
                    enumPool !== null ? (
                      enumPool.length > 0 ? (
                        <ValueChips
                          pool={enumPool}
                          values={whenValue.values}
                          onToggle={(value) => {
                            const values = whenValue.values.includes(value)
                              ? whenValue.values.filter((item) => item !== value)
                              : [...whenValue.values, value];
                            onPatchBranch(branch.id, patchWhen(branch, { ...whenValue, values }));
                          }}
                        />
                      ) : (
                        <div className="text-note">Define the enum values first (I/O tab → Outputs).</div>
                      )
                    ) : (
                      <ListEditor
                        values={whenValue.values}
                        onChange={(values) => onPatchBranch(branch.id, patchWhen(branch, { ...whenValue, values }))}
                        placeholder="value + ⏎ to add…"
                          />
                    )
                  ) : enumPool !== null ? (
                    <Select
                      className={styles.valueSelect}
                      value={whenValue.value}
                      options={enumPool.map((value) => ({ value, label: value }))}
                      onChange={(value) => onPatchBranch(branch.id, patchWhen(branch, { ...whenValue, value }))}
                      placeholder={enumPool.length > 0 ? "—" : "define enum values first"}
                      disabled={enumPool.length === 0}
                    />
                  ) : (
                    <Input
                      value={whenValue.value}
                      onChange={(value) => onPatchBranch(branch.id, patchWhen(branch, { ...whenValue, value }))}
                      placeholder="value"
                    />
                  )
                ) : null}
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
                  targetIds.map((id) => (
                    <Chip
                      key={id}
                      label={id}
                      selected
                      onRemove={() => setTarget("steps", targetIds.filter((item) => item !== id))}
                    />
                  ))}
                {branch.to.kind === "end" && <Chip label="END" selected />}
              </div>
            </Field>

            {!isDefault && (
              <Field label="On Match Action">
                <Segmented
                  className={styles.seg}
                  ariaLabel={`on match action ${index + 1}`}
                  items={[
                    { key: "stop", label: "Stop" },
                    { key: "continue", label: "Continue" },
                  ]}
                  active={branch.continue === true ? "continue" : "stop"}
                  onChange={(key) => {
                    const next = key === "continue";
                    if (next && branch.to.kind === "end") return; // continue 分支的 to 不得为 end（§9）
                    onPatchBranch(branch.id, { continue: next });
                  }}
                />
              </Field>
            )}
          </div>
        );
      })}

      {mode === "conditional" && (
        <div className={styles.addRow}>
          {/* 插在默认分支（else）之前；无 else 时追加为末段 */}
          <ButtonGhostAdd
            label="+ Add branch"
            onClick={() => onAddBranch(hasElse ? branches.length - 1 : branches.length)}
          />
        </div>
      )}
    </div>
  );
}

function ButtonGhostAdd({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button type="button" className={styles.addBranch} onClick={onClick}>
      <Icon name="plus" size={11} /> {label}
    </button>
  );
}
