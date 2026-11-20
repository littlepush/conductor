import { useEffect, useRef, useState } from "react";

import { Chip } from "../../../components/Chip";
import { Icon } from "../../../components/icons";
import { IconButton } from "../../../components/IconButton";
import { Input } from "../../../components/Input";
import { Segmented } from "../../../components/Segmented";
import { Select } from "../../../components/Select";
import type { BranchDraft, BranchWhen, ConditionOperator, RoutingAtom, SignalEntry, StepDraft, ToSpec } from "./model";
import { operatorsForSignal, signalEntries } from "./model";
import { Field } from "./Field";
import { ListEditor } from "./ListEditor";
import styles from "./RuleEditor.module.css";

// 步骤规则表面板（协议 v4，#151）：由 TransitionPanel 挂载，展示选中步骤唯一的
// 有序规则表——一条规则 = 一个段落（if / else if / … / else），对应一根（或多根，
// 多目标）画布线；选中段落与画布选中线双向联动（onSelectBranch ←→
// selectedEdgeId）。
// 条件区 = routingCondition 行列表（合取）：每行一颗原子（条目选择器 + 操作符 +
// 值编辑），「+ 加条件（AND）」追加行；无条件规则（when: true）不渲染任何
// 运算符 / 值控件（#149——Always 段不得出现 = match 下拉）；else 段 = otherwise
// 默认规则（唯一、居末）。
// 顶部模式二态：Always = 整表一条无条件规则（true 只能独占一张表——多条规则时
// 禁用并提示，与服务端校验文案同口径）；Conditional = 条件规则。

export interface RuleEditorProps {
  /** 规则表所属的源步骤（条件条目词汇表来自它）。 */
  step: StepDraft | undefined;
  /** 当前表的全部规则（按声明序 = 评估序）。 */
  branches: BranchDraft[];
  /** 当前选中的规则 id（画布线选中联动；无选中为 null）。 */
  selectedBranchId: string | null;
  stepIds: string[];
  /** 被探测步骤 id 集合（全部 loop_count_detector 的 watch；reset 开关的可用性判定）。 */
  watchedStepIds: string[];
  /** 按规则 id 打补丁。 */
  onPatchBranch: (branchId: string, patch: Partial<BranchDraft>) => void;
  /** 段落选中（反向联动：面板 → 画布选中线）。 */
  onSelectBranch: (branchId: string) => void;
  /** 删除指定分支，与当前选中的画布连线无关。 */
  onRemoveBranch: (branchId: string) => void;
  /** 在指定下标前插入一条空条件规则。 */
  onAddBranch: (beforeIndex: number) => void;
  /** 追加一条 otherwise 默认规则（每表至多一条、居末）。 */
  onAddElse: () => void;
  /** 模式切换：true = 转 Always（整表一条无条件规则）；false = 转 Conditional。 */
  onSetMode: (always: boolean) => void;
}

/** Always 模式在多规则时禁用的提示文案（与服务端校验文案同口径：true 只能独占一张表）。 */
const ALWAYS_DISABLED_HINT = "when=true must be the only rule — delete the other rules first";

/** 原子行删除按钮的可访问名（行内无文本标签）。 */
const REMOVE_ROW_LABEL = "remove condition";

function BranchActions({ branchId, index, onRemove }: { branchId: string; index: number; onRemove: (branchId: string) => void }) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const itemRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    itemRef.current?.focus();
    const closeOnOutside = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", closeOnOutside);
    return () => document.removeEventListener("pointerdown", closeOnOutside);
  }, [open]);

  return (
    <div
      ref={rootRef}
      className={styles.branchActions}
      onClick={(event) => event.stopPropagation()}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOpen(false);
      }}
      onKeyDown={(event) => {
        event.stopPropagation();
        if (event.key === "Escape" && open) {
          setOpen(false);
          triggerRef.current?.focus();
        }
      }}
    >
      <button
        ref={triggerRef}
        type="button"
        className={styles.branchActionsButton}
        aria-label={`Actions for branch ${index + 1}`}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((current) => !current)}
      >
        <Icon name="ellipsis" size={13} />
      </button>
      {open && (
        <div className={styles.branchActionsMenu} role="menu" aria-label={`Branch ${index + 1} actions`}>
          <button
            ref={itemRef}
            type="button"
            role="menuitem"
            className={styles.branchDelete}
            onClick={() => onRemove(branchId)}
          >
            <Icon name="trash-2" size={11} /> Delete branch
          </button>
        </div>
      )}
    </div>
  );
}

function patchWhen(branch: BranchDraft, when: BranchWhen): Partial<BranchDraft> {
  // otherwise 不得声明 continue；continue 规则的 to 不得为 end（§9）
  const patch: Partial<BranchDraft> = { when };
  if (when.kind === "otherwise" && branch.continue === true) {
    patch.continue = false;
  }
  if (branch.to.kind !== "steps" && branch.continue === true) {
    patch.continue = false;
  }
  return patch;
}

/** 枚举值多选 chips（值域明确：enum 条目取值 / boolean 的 true-false）。 */
function ValueChips({ pool, values, onToggle }: { pool: string[]; values: string[]; onToggle: (value: string) => void }) {
  return (
    <div className={styles.valueChips}>
      {pool.map((value) => (
        <Chip key={value} label={value} selected={values.includes(value)} onClick={() => onToggle(value)} />
      ))}
    </div>
  );
}

/** One condition atom row: entry select + operator + value editor + row removal. */
function AtomRow({
  atom,
  index,
  signals,
  fixed,
  onPatch,
  onRemove,
}: {
  atom: RoutingAtom;
  index: number;
  signals: SignalEntry[];
  /** Protocol-fixed shape (auto_reply): pin the operator to match and hide the row removal. */
  fixed?: boolean;
  onPatch: (atom: RoutingAtom) => void;
  onRemove: () => void;
}) {
  const signal = signals.find((item) => item.name === atom.output);
  const signalKind = signal?.kind;
  const operandKind = signalKind === "list" ? signal?.itemKind : signalKind;
  const operators = fixed ? (["match"] as ConditionOperator[]) : signalKind !== undefined ? operatorsForSignal(signalKind) : ["match", "in"];
  const multiValue = atom.op === "in" || atom.op === "contains_any";

  const setOutput = (output: string) => {
    const next = signals.find((item) => item.name === output);
    const ops = next ? operatorsForSignal(next.kind) : (["match", "in"] as ConditionOperator[]);
    // 换条目后操作符按新类型重置；enum 取首枚举值，boolean 取 false，其余置空待填
    onPatch({
      output,
      op: ops[0],
      value: (next?.kind === "enum" || next?.itemKind === "enum") && next.enumValues && next.enumValues.length > 0
        ? next.enumValues[0]
        : (next?.kind === "boolean" || next?.itemKind === "boolean") ? "false" : "",
      values: [],
    });
  };

  const setOperator = (op: ConditionOperator) => {
    if (op === atom.op) return;
    const nextMulti = op === "in" || op === "contains_any";
    onPatch({
      ...atom,
      op,
      // 单值 ↔ 多值切换时尽量保留已填内容
      value: nextMulti ? atom.value : atom.values[0] ?? "",
      values: nextMulti ? (atom.value !== "" ? [atom.value] : []) : [],
    });
  };

  // 值编辑器按条目类型分派：enum 用 chips / 下拉，boolean 用 true/false，number 用数字输入，
  // string 用文本输入，list 用 contains（文本）/ contains_any（清单编辑器）
  let valueEditor: React.ReactNode;
  if (multiValue) {
    if (operandKind === "enum") {
      valueEditor =
        signal?.enumValues && signal.enumValues.length > 0 ? (
          <ValueChips
            pool={signal.enumValues}
            values={atom.values}
            onToggle={(value) => {
              const values = atom.values.includes(value)
                ? atom.values.filter((item) => item !== value)
                : [...atom.values, value];
              onPatch({ ...atom, values });
            }}
          />
        ) : (
          <div className="text-note">Define the enum values first (I/O tab → Outputs).</div>
        );
    } else if (operandKind === "boolean") {
      valueEditor = (
        <ValueChips
          pool={["true", "false"]}
          values={atom.values}
          onToggle={(value) => {
            const values = atom.values.includes(value)
              ? atom.values.filter((item) => item !== value)
              : [...atom.values, value];
            onPatch({ ...atom, values });
          }}
        />
      );
    } else {
      valueEditor = (
        <ListEditor values={atom.values} onChange={(values) => onPatch({ ...atom, values })} placeholder="value + ⏎ to add…" ariaLabel={`condition values ${index + 1}`} />
      );
    }
  } else if (operandKind === "enum") {
    const pool = signal?.enumValues ?? [];
    valueEditor = (
      <Select
        className={styles.valueSelect}
        value={atom.value}
        options={pool.map((value) => ({ value, label: value }))}
        onChange={(value) => onPatch({ ...atom, value })}
        placeholder={pool.length > 0 ? "—" : "define enum values first"}
        disabled={pool.length === 0}
      />
    );
  } else if (operandKind === "boolean") {
    valueEditor = (
      <Segmented
        className={styles.seg}
        ariaLabel={`condition value ${index + 1}`}
        items={[
          { key: "true", label: "true" },
          { key: "false", label: "false" },
        ]}
        active={atom.value === "true" ? "true" : "false"}
        onChange={(key) => onPatch({ ...atom, value: key })}
      />
    );
  } else {
    valueEditor = (
      <Input
        value={atom.value}
        onChange={(value) => onPatch({ ...atom, value })}
        placeholder={operandKind === "number" ? "number" : "value"}
        ariaLabel={`condition value ${index + 1}`}
      />
    );
  }

  return (
    <div className={styles.conditionRow}>
      <Select
        className={styles.conditionField}
        value={atom.output}
        options={signals.map((item) => ({ value: item.name, label: item.name }))}
        onChange={setOutput}
        placeholder="entry"
      />
      <Select
        className={styles.conditionOp}
        value={atom.op}
        options={operators.map((op) => ({
          value: op,
          // 操作符只显示符号（Issue #157，用户定稿）：= ∈ ∋ ∩——与画布连线标签
          // （conditionLabelFragment）同口径，给条目名与值让出宽度
          label: op === "match" ? "=" : op === "in" ? "∈" : op === "contains" ? "∋" : "∩",
        }))}
        onChange={(op) => setOperator(op as ConditionOperator)}
      />
      <div className={styles.conditionField}>{valueEditor}</div>
      {!fixed && <IconButton icon="x" size={11} label={`${REMOVE_ROW_LABEL} ${index + 1}`} onClick={onRemove} />}
    </div>
  );
}

export function RuleEditor({ step, branches, selectedBranchId, stepIds, watchedStepIds, onPatchBranch, onSelectBranch, onRemoveBranch, onAddBranch, onAddElse, onSetMode }: RuleEditorProps) {
  const signals = signalEntries(step);

  // 表模式：Always = 整表恰一条 when:true 规则；Conditional = 其余全部形态。
  // true 只能独占一张表：多条规则时 Always 禁用（指引文案与服务端校验同口径）
  const isAlwaysMode = branches.length === 1 && branches[0].when.kind === "true";
  const hasElse = branches.some((branch) => branch.when.kind === "otherwise");
  const alwaysAllowed = branches.length <= 1;
  const mode = isAlwaysMode ? "always" : "conditional";

  // 多条同目标且不带 continue 的条件规则仅首条可达（排序即优先级；对应服务端
  // compute_warnings 的同名提示，面板内就地提醒）
  const shadowedTargets: string[] = [];
  {
    const seen = new Map<string, number>();
    branches.forEach((branch, index) => {
      if (branch.when.kind !== "conditions" || branch.continue === true) return;
      if (branch.to.kind !== "steps") return;
      for (const target of branch.to.ids) {
        const first = seen.get(target);
        if (first !== undefined && first !== index && !shadowedTargets.includes(target)) {
          shadowedTargets.push(target);
        } else if (first === undefined) {
          seen.set(target, index);
        }
      }
    });
  }

  const isDetector = step?.type === "loop_count_detector" || step?.type === "for_each" || step?.type === "auto_reply";
  // auto_reply routing is fixed by the protocol (templates.md §4.4.4): exactly
  // two rules, each a single {"output": "auto_reply", "op": "match", "value":
  // true/false} condition with one target — no AND, no continue, no else, no
  // third rule. The controls that would create any other shape are hidden.
  const isAutoReply = step?.type === "auto_reply";

  return (
    <div className={styles.editor} aria-label="edit branch table">
      {/* The Mode row is hidden for detector / auto_reply (Issue #169, user
         decision: no note text on pages, no disabled-state hints either): a
         detector is always a conditional table (branching on the built-in
         boolean loop), so Always mode is impossible and the toggle is
         meaningless; an auto_reply table is fixed to the two auto_reply
         condition rules and the server rejects unconditional rules
         (templates.md §4.4.4) */}
      {isDetector ? null : (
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
      )}

      {branches.map((branch, index) => {
        const isDefault = branch.when.kind === "otherwise";
        const selected = selectedBranchId !== null && branch.id === selectedBranchId;
        const stage = isDefault ? "else" : index === 0 ? "if" : "else if";
        const conditions = branch.when.kind === "conditions" ? branch.when : null;
        const targetIds = branch.to.kind === "steps" ? branch.to.ids : [];

        const setTarget = (kind: ToSpec["kind"], ids: string[]) => {
          const to: ToSpec = kind === "end" ? { kind: "end" } : { kind: "steps", ids };
          const patch: Partial<BranchDraft> = { to };
          if (to.kind === "end") patch.conversation = undefined;
          if (to.kind !== "steps" && branch.continue === true) patch.continue = false;
          // reset 只在「单目标 + 目标是被探测步骤」时合法（服务端校验同口径）：
          // 目标变化导致不再合法时自动清除，避免保存被拒
          const resetEligible = to.kind === "steps" && to.ids.length === 1 && watchedStepIds.includes(to.ids[0]);
          if (!resetEligible && branch.reset === true) patch.reset = false;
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

        const patchAtoms = (atoms: RoutingAtom[]) => {
          onPatchBranch(branch.id, patchWhen(branch, { kind: "conditions", atoms }));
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
              <BranchActions branchId={branch.id} index={index} onRemove={onRemoveBranch} />
            </div>
            {conditions !== null ? (
              <div className={styles.condition}>
                {conditions.atoms.map((atom, atomIndex) => (
                  <AtomRow
                    key={atomIndex}
                    atom={atom}
                    index={atomIndex}
                    signals={signals}
                    fixed={isAutoReply && conditions.atoms.length === 1}
                    onPatch={(next) => patchAtoms(conditions.atoms.map((item, i) => (i === atomIndex ? next : item)))}
                    onRemove={() => patchAtoms(conditions.atoms.filter((_, i) => i !== atomIndex))}
                  />
                ))}
                {/* auto_reply allows exactly one condition per rule; the AND
                    entry would create a shape the server rejects */}
                {!isAutoReply && (
                  <button
                    type="button"
                    className={`${styles.addBranch} ${styles.addCondition}`}
                    onClick={(event) => {
                      event.stopPropagation();
                      // Append an empty atom defaulting to the first condition-eligible
                      // entry (enum takes its first value)
                      const first = signals[0];
                      patchAtoms([
                        ...conditions.atoms,
                        {
                          output: first?.name ?? "",
                          op: first ? operatorsForSignal(first.kind)[0] : "match",
                          value: (first?.kind === "enum" || first?.itemKind === "enum") && first.enumValues && first.enumValues.length > 0
                            ? first.enumValues[0]
                            : (first?.kind === "boolean" || first?.itemKind === "boolean") ? "false" : "",
                          values: [],
                        },
                      ]);
                    }}
                  >
                    <Icon name="plus" size={11} /> Add condition (AND)
                  </button>
                )}
              </div>
            ) : null}

            <Field label="To">
              {/* 单选为主形态（Issue #156，用户定稿）：当前目标值在位直接显示（含
                 END），点开即改选；多目标（fan-out）是少数场景，以 Add target 显式
                 进入追加模式，追加目标用 chips 行展示 */}
              {targetIds.length <= 1 ? (
                <Select
                  className={styles.selectBox}
                  value={targetIds[0] ?? (branch.to.kind === "end" ? "END" : null)}
                  options={[
                    ...stepIds.map((id) => ({ value: id, label: id })),
                    { value: "END", label: "END" },
                  ]}
                  onChange={(value) => {
                    if (value === "END") setTarget("end", []);
                    else setTarget("steps", [value]);
                  }}
                  placeholder="add target…"
                />
              ) : (
                <>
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
                  </div>
                </>
              )}
            </Field>

            {branch.to.kind === "steps" && <Field label="Conversation">
              <Segmented className={styles.seg} ariaLabel={`target conversation ${index + 1}`}
                items={[{ key: "reuse", label: "Reuse" }, { key: "new", label: "New" }]}
                active={branch.conversation ?? "reuse"}
                onChange={(key) => onPatchBranch(branch.id, { conversation: key as "new" | "reuse" })} />
            </Field>}

            {/* On Match Action: continue is not offered for auto_reply rules
                (the server rejects it; templates.md §4.4.4) */}
            {!isDefault && !isAutoReply && (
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
                    if (next && branch.to.kind === "end") return; // continue 规则的 to 不得为 end（§9）
                    // reset 与 continue 不得组合（服务端校验同口径）：continue
                    // 转向 on 时自动清除 reset
                    const patch: Partial<BranchDraft> = { continue: next };
                    if (next && branch.reset === true) patch.reset = false;
                    onPatchBranch(branch.id, patch);
                  }}
                />
              </Field>
            )}

            {/* reset 开关（Issue #158）：进入被探测步骤的单目标规则可宣告新一轮
               循环（走这条边时 watch 该目标的 detector 轮内计数归零）。目标非
               单一步骤、不是任何 detector 的 watch、或规则声明 continue 时都不
               渲染（组合非法或声明无意义；与服务端校验同口径）；detector 判
               false 回 watch 的规则同样可用（服务端 warnings 会提示 limit ≥ 2
               时恒判 false） */}
            {branch.continue === true ? null : branch.to.kind === "steps" && targetIds.length === 1 && watchedStepIds.includes(targetIds[0]) ? (
              <Field label="Reset Loop Count">
                <Segmented
                  className={styles.seg}
                  ariaLabel={`reset loop count ${index + 1}`}
                  items={[
                    { key: "off", label: "Off" },
                    { key: "on", label: "On" },
                  ]}
                  active={branch.reset === true ? "on" : "off"}
                  onChange={(key) => onPatchBranch(branch.id, { reset: key === "on" })}
                />
              </Field>
            ) : null}
          </div>
        );
      })}

      {mode === "conditional" && (!isAutoReply || branches.length < 2) && (
        <div className={styles.addRow}>
          {/* 插在默认规则（else）之前；无 else 时追加为末段 */}
          <ButtonGhostAdd
            label="Add branch"
            onClick={() => onAddBranch(hasElse ? branches.length - 1 : branches.length)}
          />
          {/* auto_reply has no otherwise rule: the table is exactly the two
              auto_reply condition rules */}
          {!hasElse && !isAutoReply && (
            <ButtonGhostAdd
              label="Add else"
              onClick={() => onAddElse()}
            />
          )}
        </div>
      )}

      {shadowedTargets.length > 0 && (
        <div className="text-note" role="note">
          {shadowedTargets.map((target) => (
            <div key={target}>
              {`Target ${target} has multiple rules without continue; only the first is reachable (order is priority)`}
            </div>
          ))}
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
