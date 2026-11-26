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












export interface RuleEditorProps {

  step: StepDraft | undefined;

  branches: BranchDraft[];

  selectedBranchId: string | null;
  stepIds: string[];

  watchedStepIds: string[];

  onPatchBranch: (branchId: string, patch: Partial<BranchDraft>) => void;

  onSelectBranch: (branchId: string) => void;

  onRemoveBranch: (branchId: string) => void;

  onAddBranch: (beforeIndex: number) => void;

  onAddElse: () => void;

  onSetMode: (always: boolean) => void;
}


const ALWAYS_DISABLED_HINT = "when=true must be the only rule — delete the other rules first";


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

  const patch: Partial<BranchDraft> = { when };
  if (when.kind === "otherwise" && branch.continue === true) {
    patch.continue = false;
  }
  if (branch.to.kind !== "steps" && branch.continue === true) {
    patch.continue = false;
  }
  return patch;
}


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

      value: nextMulti ? atom.value : atom.values[0] ?? "",
      values: nextMulti ? (atom.value !== "" ? [atom.value] : []) : [],
    });
  };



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



  const isAlwaysMode = branches.length === 1 && branches[0].when.kind === "true";
  const hasElse = branches.some((branch) => branch.when.kind === "otherwise");
  const alwaysAllowed = branches.length <= 1;
  const mode = isAlwaysMode ? "always" : "conditional";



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
              {

}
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
                    if (next && branch.to.kind === "end") return;


                    const patch: Partial<BranchDraft> = { continue: next };
                    if (next && branch.reset === true) patch.reset = false;
                    onPatchBranch(branch.id, patch);
                  }}
                />
              </Field>
            )}

            {




}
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
          {}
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
