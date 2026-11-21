"""Orchestration template data model and static validation (protocol v4, Issue #151).

The v4 model is step-owned routing with self-describing conditions:

- Step = action + post process. The action binds an executor (baton agent
  task / human_executor waiting for the user's submit / the in-memory
  expression executor behind loop_count_detector / the engine-side auto-reply
  evaluator behind auto_reply); every executor writes its execution output as
  the built-in artifact `<step_id>.step_response` (a plain string entry,
  engine-inserted, undeletable).
- post process = the formatter rules over step_response: declared entries
  (`outputs`) are typed extractions (enum / list / number / boolean / string /
  object). The formatter kinds are an engine concern (semantic via the
  configured llm endpoint with agent-job fallback, human_enum_choice bound to
  human steps, hidden code-level conversions bound to expression steps) and
  carry no template-level field.
- `step.routing` is the step's single ordered rule table. One rule =
  `{"when": <true | "otherwise" | [routingCondition, …]>, "to": …,
  "continue": bool?}` where a routingCondition is an atomic predicate
  `{"output": "<entry name>", "op": …, "value"/"values": …}` and a rule's
  list is a conjunction (AND). OR lives in the table: several rules with the
  continue union, the ordering priority, value-level in / contains_any, and
  the otherwise default. `when: true` must be the table's only rule.
- The artifacts pool = every step's built-in entry plus all declared entries;
  the three consumers (routingCondition / extra_inputs / final_response)
  reference pool keys. deliverables is gone.

Gone from v3 (protocol v4, Issue #151): per-entry `routing`, the `origin`
format, the per-entry `via` channel field, text conditions on the response
(the raw layer is data, never a routing signal), the mixed
`[conditions…, true]` spelling (true is exclusive; the catch-all is
otherwise), the `<step_id>.response` auto-artifact key (renamed to
`<step_id>.step_response`), deliverables, and the detector's string-literal
conditions (its built-in boolean entry `loop` takes standard atoms).

This module is responsible for:
- template structure validation (validate_template): raises TemplateInvalid
  with all rule violations (for the API to turn into 400 template_invalid);
- the per-output coverage warnings (compute_warnings);
- the one-shot migration of legacy bodies (migrate_template_body: v2
  transitions → v3 tables → v4 single tables);
- graph checks for read/write keys and final_response.

Usage examples:
    try:
        validate_template(body)
    except TemplateInvalid as exc:
        print(exc.errors)  # all violation descriptions
"""

from __future__ import annotations

import copy
import math
import re
import unicodedata
from typing import Any

from podium.conductor.formats import FORMAT_TYPES
from podium.conductor.formats import validate_format_schema as _validate_format_schema
from podium.conductor.human_request import (
    SUPPORTED_ON_HUMAN_REQUEST_MODES,
    first_enum_entry,
)
from podium.conductor.input_protocol import (
    ORIGINAL_REQUIREMENT_ARTIFACT,
    original_requirement_declarations,
)
from podium.conductor.resume import (
    SUPPORTED_ON_ABNORMAL_EXIT_MODES,
)

# ---- naming and size limits ----

STEP_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
# Reserved step names: main / _main are reserved conversation slot names; failed is the
# removed v2 failed-termination target (kept reserved so an old habit can not smuggle it
# back as a step id); end is the success-terminal target
RESERVED_STEP_IDS = frozenset({"main", "_main", "failed", "end"})
# The __formatter suffix is reserved for the slot naming of formatter executions (<step_id>__formatter)
FORMATTER_SLOT_SUFFIX = "__formatter"

# ---- value domains ----

STEP_TYPES = ("agent", "human", "loop_count_detector", "for_each", "sub_template", "auto_reply")
UPDATE_MODES = ("overwrite", "append")
# The two consume behaviors of an output entry (declared by the writer): always = readable
# long-term (default); once = consumed by one scheduling wave (the prompt read marks it)
CONSUME_ALWAYS = "always"
CONSUME_ONCE = "once"
CONSUME_MODES = (CONSUME_ALWAYS, CONSUME_ONCE)
# The built-in execution-output entry every step carries: the executor's output text,
# engine-inserted on completion, a plain string artifact at `<step_id>.step_response`.
# Declared entries may not take this name (nor collide with any step's built-in key).
BUILTIN_RESPONSE_NAME = "step_response"
BUILTIN_RESPONSE_KEY_SUFFIX = f".{BUILTIN_RESPONSE_NAME}"
# The loop-count detector's built-in boolean entry (hidden string→bool formatter over
# the detector's step_response): routing references it by the bare name "loop"
DETECTOR_LOOP_ENTRY = "loop"
DETECTOR_LOOP_KEY = f".{DETECTOR_LOOP_ENTRY}"
# list items only allow the four scalar types (no list inside a list)
# The success terminal target of a rule (the only terminal target in v4)
END_LITERAL = "end"
# The reserved marker of the default rule (at most one per table, must be its last rule)
DEFAULT_BRANCH_WHEN = "otherwise"
# The loop-count detector step type: an in-memory expression executor instance —
# counts the watched step's iterations and writes its built-in boolean entry `loop`
LOOP_COUNT_DETECTOR_TYPE = "loop_count_detector"
FOR_EACH_TYPE = "for_each"
FOR_EACH_ENTRIES = ("item", "index", "total", "has_item")
# The built-in auto-reply step type (GitLab #276): an engine-side synchronous
# step — no agent / human / formatter call. The author declares the maximum
# reply count and the reply text; the engine keeps the internal replied_count
# runtime state and writes the built-in boolean entry `auto_reply` that routing
# conditions reference by the bare name "auto_reply".
AUTO_REPLY_TYPE = "auto_reply"
AUTO_REPLY_ENTRY = "auto_reply"
AUTO_REPLY_KEY = f".{AUTO_REPLY_ENTRY}"
# JavaScript's Number.MAX_SAFE_INTEGER (2**53 - 1): max_reply_count must stay
# within it so a saved template round-trips through the web UI without loss.
MAX_SAFE_INTEGER = 9007199254740991
# The only fields an auto_reply step accepts (everything else is rejected at
# the write entry; replied_count is runtime state and never a template field)
AUTO_REPLY_STEP_FIELDS = frozenset(
    {"type", "max_reply_count", "auto_reply_content", "step_response", "routing"}
)
# The condition operators: match is the equality spelling, in / contains_any take value lists
CONDITION_OPERATORS = ("match", "in", "contains", "contains_any")
# The atom keys of a routingCondition (a single value op or a value-list op)
ATOM_KEYS = frozenset({"output", "op", "value", "values"})
# The default in-flight job cap per turn. Saved templates may choose any
# positive integer; deployment resource limits remain independent.
DEFAULT_MAX_PARALLEL = 3
# The values of join: all (default) / any (parallel waves only)
JOIN_VALUES = ("all", "any")
# Step-level execution mode (an attribute of fan-out waves)
MODE_VALUES = ("serial", "parallel")
# The per-candidate keys of an agent step's providers list: provider is required
# per item; agent / model / thought_level are optional per-provider overrides.
# The list format and the four single-candidate fields are mutually exclusive.
PROVIDER_CANDIDATE_KEYS = frozenset({"provider", "agent", "model", "thought_level"})


class TemplateInvalid(Exception):
    """Template validation failure (carries all violation descriptions; the API layer turns it into 400 template_invalid)."""

    def __init__(self, errors: list[str], issues: list[dict[str, Any]] | None = None) -> None:
        self.errors = errors
        self.issues = issues or []
        super().__init__("; ".join(errors))


class ValidationMessages(list[str]):
    """Validation messages paired with locations chosen by the rule that emits them."""

    def __init__(self, severity: str) -> None:
        super().__init__()
        self.severity = severity
        self.issues: list[dict[str, Any]] = []
        self._location: dict[str, Any] = {"path": []}

    def set_location(
        self,
        *,
        path: list[str | int] | None = None,
        step_id: str | None = None,
        field: str | None = None,
        rule_index: int | None = None,
        reference_path: list[str] | None = None,
    ) -> None:
        """Set the location applied to subsequent messages."""
        location: dict[str, Any] = {"path": list(path or [])}
        if step_id is not None:
            location["step_id"] = step_id
        if field is not None:
            location["field"] = field
        if rule_index is not None:
            location["rule_index"] = rule_index
        if reference_path is not None:
            location["reference_path"] = list(reference_path)
        self._location = location

    def append(self, message: str) -> None:
        """Record one message and its semantic location."""
        super().append(message)
        self.issues.append(
            {
                "severity": self.severity,
                "code": ("template_warning" if self.severity == "warning" else "template_invalid"),
                "message": message,
                **self._location,
            }
        )

    def extend(self, messages: Any) -> None:
        """Record messages at the current semantic location."""
        for message in messages:
            self.append(message)


def _type_name(value: Any) -> str:
    """The type name used in error messages (plain words)."""
    return type(value).__name__


def _is_blank(value: Any) -> bool:
    return not isinstance(value, str) or value.strip() == ""


def _is_valid_prompt_title(value: Any) -> bool:
    """Return whether a configured prompt title is non-empty plain text on one line."""
    return (
        isinstance(value, str)
        and value.strip() != ""
        and all(
            character not in {"\u2028", "\u2029"}
            and unicodedata.category(character) not in {"Cc", "Cf"}
            for character in value
        )
    )


# ---- the step's routing table: extraction and shape helpers (shared by validation / engine / resume) ----


def _entry_signal(entry: dict[str, Any]) -> dict[str, Any] | None:
    """The routing signal descriptor of a declared entry: {"domain": "enum"/"scalar"/"list", …} or None when the entry cannot be a signal (object entries and malformed declarations)."""
    fmt = entry.get("format")
    if not isinstance(fmt, dict) or fmt.get("type") not in FORMAT_TYPES:
        return None
    ftype = fmt.get("type")
    if ftype == "object":
        return None  # object entries carry structured values, never a routing signal
    if ftype == "enum":
        values = fmt.get("values")
        return {
            "domain": "enum",
            "scalar_type": "enum",
            "enum_values": [str(v) for v in values] if isinstance(values, list) else None,
        }
    if ftype == "list":
        items = fmt.get("items")
        if not isinstance(items, dict):
            return None
        item_type = items.get("type")
        return {
            "domain": "list",
            "scalar_type": item_type,
            "enum_values": (
                [str(value) for value in items.get("values", [])]
                if item_type == "enum" and isinstance(items.get("values"), list)
                else None
            ),
        }
    return {"domain": "scalar", "scalar_type": ftype, "enum_values": None}


def step_signal_map(step: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The routing-condition vocabulary of one step: bare name → signal descriptor.

    = the step's declared non-object entries, plus the built-in boolean
    entries of the engine-evaluated step types (the detector's `loop`,
    for_each's `has_item`, auto_reply's `auto_reply`; those declare no
    outputs of their own). The built-in step_response is deliberately
    absent — the raw layer is data, never a routing signal (protocol v4).
    """
    signals: dict[str, dict[str, Any]] = {}
    if step.get("type") == LOOP_COUNT_DETECTOR_TYPE:
        signals[DETECTOR_LOOP_ENTRY] = {
            "domain": "scalar",
            "scalar_type": "boolean",
            "enum_values": None,
        }
        return signals
    if step.get("type") == FOR_EACH_TYPE:
        return {"has_item": {"domain": "scalar", "scalar_type": "boolean", "enum_values": None}}
    if step.get("type") == AUTO_REPLY_TYPE:
        # the built-in boolean the engine writes on every auto_reply completion
        return {
            AUTO_REPLY_ENTRY: {"domain": "scalar", "scalar_type": "boolean", "enum_values": None}
        }
    for entry in step.get("outputs") or []:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name")
        signal = _entry_signal(entry)
        if signal is not None and isinstance(name, str) and name != "":
            signals[name] = signal
    return signals


# The engine-evaluated step types: each one's routing vocabulary is exactly its
# built-in boolean (see step_signal_map); used to derive the bare signal names
ENGINE_EVALUATED_TYPES = (LOOP_COUNT_DETECTOR_TYPE, FOR_EACH_TYPE, AUTO_REPLY_TYPE)


def built_in_signal_names() -> frozenset[str]:
    """The bare routing-signal names of the engine-evaluated step types.

    One source of truth for "which routing-condition output names are step-local
    built-in booleans, not artifact entry names": the sub-template namespace
    rewriter must never prefix these (a bare signal resolves against the step's
    own extracted values, not the artifact pool). Derived from step_signal_map
    so a new engine-evaluated step type updates the vocabulary exactly once —
    a hand-copied second list in the rewriter went stale exactly this way
    (auto_reply, Issue #285).
    """
    names: set[str] = set()
    for step_type in ENGINE_EVALUATED_TYPES:
        names.update(step_signal_map({"type": step_type}))
    return frozenset(names)


def step_routing_table(step_id: str, step: dict[str, Any]) -> dict[str, Any] | None:
    """The step's single routing table: {"rules": [...], "where": <error prefix>} or None when the step declares none.

    A table-less step is a terminal step (completing it is a successful
    ending). Malformed declarations are skipped here (validation reports
    them); this reader only serves evaluation / graph checks on
    already-validated bodies.
    """
    routing = step.get("routing")
    if isinstance(routing, list) and routing:
        return {"rules": routing, "where": f"step {step_id} routing"}
    return None


def step_routing_tables(step_id: str, step: dict[str, Any]) -> list[dict[str, Any]]:
    """Backward-compatible plural reader: the step's table as a 0/1-element list (graph helpers iterate it)."""
    table = step_routing_table(step_id, step)
    return [table] if table else []


def branch_step_targets(branch: dict[str, Any]) -> list[str]:
    """The step target list of a rule ("end" and unknown shapes produce no edge; a single-value string is normalized to a one-element list)."""
    to = branch.get("to")
    if isinstance(to, list):
        return [t for t in to if isinstance(t, str)]
    if isinstance(to, str) and to != END_LITERAL:
        return [to]
    return []


def is_fanout_branch(branch: dict[str, Any]) -> bool:
    """The fan-out rule judgment: to is an array (single-element counts), or continue is declared (a multi-hit union is possible)."""
    return isinstance(branch.get("to"), list) or bool(branch.get("continue"))


def _validate_output_entry(entry: Any, errors: list[str], where: str) -> str | None:
    """The output entry validation (name / format / update_mode / consume). Returns the entry name; None when the declaration is invalid."""
    if not isinstance(entry, dict):
        errors.append(f"{where}: every item of outputs must be an object")
        return None
    name = entry.get("name")
    if not isinstance(name, str) or name == "":
        errors.append(f"{where}: outputs.name must be a non-empty string")
    elif name == BUILTIN_RESPONSE_NAME or name.endswith(BUILTIN_RESPONSE_KEY_SUFFIX):
        errors.append(
            f"{where}: outputs.name must not be {BUILTIN_RESPONSE_NAME} or end with"
            f" {BUILTIN_RESPONSE_KEY_SUFFIX} (reserved for the built-in entry"
            f" <step_id>{BUILTIN_RESPONSE_KEY_SUFFIX} the engine writes on step completion)"
        )
    fmt = entry.get("format")
    if fmt is None:
        errors.append(f"{where}: outputs.format is required (a schema object)")
    elif isinstance(fmt, dict):
        _validate_format_schema(fmt, errors, where)
        if entry.get("via") is not None:
            errors.append(
                f"{where}: outputs.via is removed (protocol v4) - the engine picks the formatter"
                " channel (direct on the configured llm endpoint, agent-job fallback when none"
                " is configured; the template-level formatter may pick the fallback executor)"
            )
    else:
        errors.append(
            f"{where}: outputs.format only allows a schema object (origin is removed - the raw"
            f" text lives in the built-in entry <step_id>{BUILTIN_RESPONSE_KEY_SUFFIX}),"
            f" got {fmt!r}"
        )
    if entry.get("routing") is not None:
        errors.append(
            f"{where}: outputs.routing is removed (protocol v4) - the routing table lives on"
            " the step (step.routing); branch conditions reference entries by name via the"
            " routingCondition output field"
        )
    update_mode = entry.get("update_mode", "overwrite")
    if update_mode not in UPDATE_MODES:
        errors.append(
            f"{where}: outputs.update_mode must be one of {'/'.join(UPDATE_MODES)},"
            f" got {update_mode!r}"
        )
    consume = entry.get("consume", CONSUME_ALWAYS)
    if consume not in CONSUME_MODES:
        errors.append(
            f"{where}: outputs.consume must be one of {'/'.join(CONSUME_MODES)}, got {consume!r}"
        )
    return name if isinstance(name, str) and name != "" else None


def _entry_enum_values(entry: dict[str, Any]) -> list[str] | None:
    """The enum value list of an enum entry (validation guarantees a non-empty string list)."""
    fmt = entry.get("format")
    if isinstance(fmt, dict) and fmt.get("type") == "enum" and isinstance(fmt.get("values"), list):
        return [str(v) for v in fmt["values"]]
    return None


def _operand_list(value: Any, *, where: str, label: str, errors: list[str]) -> list[Any] | None:
    """Validate that in / contains_any operands are a non-empty unique list."""
    if not isinstance(value, list) or not value:
        errors.append(f"{where}: the operands of {label} must be a non-empty list")
        return None
    if len({repr(v) for v in value}) != len(value):
        errors.append(f"{where}: the operands of {label} must not contain duplicates")
        return None
    return value


def _validate_signal_values(
    values: list[Any],
    *,
    signal: dict[str, Any],
    output: str,
    label: str,
    errors: list[str],
    where: str,
) -> None:
    """Validate literal operands against one scalar or list-item signal schema."""
    scalar_type = signal.get("scalar_type")
    if scalar_type == "enum":
        enum_values = signal.get("enum_values") or []
        bad = [value for value in values if value not in enum_values]
        if bad:
            errors.append(
                f"{where}: the {label} values {bad} are not in the enum {enum_values}"
                f" of the entry {output!r}"
            )
    elif scalar_type == "number" and any(
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or (isinstance(value, float) and not math.isfinite(value))
        for value in values
    ):
        errors.append(
            f"{where}: entry {output!r} is number; every {label} operand must be a number"
        )
    elif scalar_type == "boolean" and any(not isinstance(value, bool) for value in values):
        errors.append(
            f"{where}: entry {output!r} is boolean; every {label} operand must be a boolean"
        )
    elif scalar_type == "string" and any(not isinstance(value, str) for value in values):
        errors.append(
            f"{where}: entry {output!r} is string; every {label} operand must be a string"
        )


def _validate_routing_atom(
    atom: Any,
    *,
    signals: dict[str, dict[str, Any]],
    errors: list[str],
    where: str,
) -> None:
    """One routingCondition atom's validation: {"output", "op", "value"/"values"} scoped to the step's signal map."""
    if not isinstance(atom, dict):
        errors.append(f"{where}: routingCondition must be an object, got {_type_name(atom)}")
        return
    unknown = set(atom) - ATOM_KEYS
    if unknown:
        errors.append(
            f"{where}: routingCondition only allows the keys output / op / value / values;"
            f" unexpected keys: {sorted(unknown)}"
        )
        return
    output = atom.get("output")
    if not isinstance(output, str) or output == "":
        errors.append(f"{where}: routingCondition.output must be a non-empty string")
        return
    signal = signals.get(output)
    if signal is None:
        errors.append(
            f"{where}: routingCondition.output references the entry {output!r}, which cannot"
            f" be a condition (usable: {', '.join(sorted(signals)) or 'this step has none'};"
            " built-in entries and object entries are not routing conditions)"
        )
        return
    op = atom.get("op")
    if op not in CONDITION_OPERATORS:
        errors.append(
            f"{where}: routingCondition.op must be one of"
            f" {'/'.join(CONDITION_OPERATORS)}, got {op!r}"
        )
        return
    domain = signal["domain"]
    has_values = "values" in atom
    has_value = "value" in atom
    if domain == "list":
        if op in ("match", "in"):
            errors.append(f"{where}: the list entry {output!r} only allows contains / contains_any")
            return
        if op == "contains":
            if not has_value:
                errors.append(f"{where}: contains requires value")
            else:
                _validate_signal_values(
                    [atom.get("value")],
                    signal=signal,
                    output=output,
                    label="contains",
                    errors=errors,
                    where=where,
                )
            return
        items = atom.get("values") if has_values else None
        checked = _operand_list(items, where=where, label="contains_any", errors=errors)
        if checked is not None:
            _validate_signal_values(
                checked,
                signal=signal,
                output=output,
                label="contains_any",
                errors=errors,
                where=where,
            )
        return
    # scalar-ish domains (enum / number / boolean / string)
    if op in ("contains", "contains_any"):
        errors.append(
            f"{where}: the scalar entry {output!r} does not allow contains / contains_any"
            " (list entries only)"
        )
        return
    if op == "in":
        items = atom.get("values") if has_values else None
        checked = _operand_list(items, where=where, label="in", errors=errors)
        if checked is None:
            return
        _validate_signal_values(
            checked,
            signal=signal,
            output=output,
            label="in",
            errors=errors,
            where=where,
        )
        return
    # match
    operand = atom.get("value") if has_value else None
    if signal["domain"] == "enum":
        enum_values = signal.get("enum_values") or []
        if operand not in enum_values:
            errors.append(
                f"{where}: the literal {operand!r} is not in the enum {enum_values}"
                f" of the entry {output!r}"
            )
    else:
        scalar_type = signal.get("scalar_type")
        if scalar_type == "number" and (
            not isinstance(operand, (int, float)) or isinstance(operand, bool)
        ):
            errors.append(f"{where}: entry {output!r} is number; the match value must be a number")
        elif scalar_type == "boolean" and not isinstance(operand, bool):
            errors.append(
                f"{where}: entry {output!r} is boolean; the match value must be a boolean"
            )
        elif scalar_type == "string" and not isinstance(operand, str):
            errors.append(f"{where}: entry {output!r} is string; the match value must be a string")


def _validate_routing_table(
    rules: Any,
    *,
    step_id: str,
    signals: dict[str, dict[str, Any]],
    steps: dict[str, dict[str, Any]],
    errors: list[str],
    where: str,
) -> None:
    """The step's single routing table validation: rule shapes, the structural rules of the default / true rules, target legality."""
    if not isinstance(rules, list) or not rules:
        errors.append(f"{where}: routing must be a non-empty list of rules")
        return
    is_detector = steps.get(step_id, {}).get("type") in (LOOP_COUNT_DETECTOR_TYPE, FOR_EACH_TYPE)
    default_positions: list[int] = []
    for index, rule in enumerate(rules):
        if isinstance(errors, ValidationMessages):
            errors.set_location(
                path=["steps", step_id, "routing", index],
                step_id=step_id,
                field="routing",
                rule_index=index,
            )
        rule_where = f"{where}[{index}]"
        if not isinstance(rule, dict):
            errors.append(f"{rule_where}: a rule must be an object")
            continue
        unknown = set(rule) - {"when", "to", "continue", "reset", "conversation"}
        if unknown:
            errors.append(
                f"{rule_where}: a rule only allows the keys when / to / continue / reset / conversation;"
                f" unexpected keys: {sorted(unknown)}"
            )
        if "conversation" in rule:
            if rule["conversation"] not in ("new", "reuse"):
                errors.append(f"{rule_where}: conversation must be new or reuse")
            if rule.get("to") == END_LITERAL:
                errors.append(f"{rule_where}: conversation requires a step target")
        when = rule.get("when", ...)
        if when is ...:
            errors.append(f"{rule_where}: the when field is missing")
        elif when is True:
            # detector 拒收 when:true（Issue #169）：detector 的存在意义就是对
            # 内置布尔条目 loop 分支，无条件表 = 建了检测器却不看结果
            if is_detector:
                if steps.get(step_id, {}).get("type") == FOR_EACH_TYPE:
                    errors.append(f"{rule_where}: for_each must route on the has_item boolean")
                else:
                    errors.append(
                        f"{rule_where}: the routing rules of a loop_count_detector only allow"
                        ' conditions on loop ({"output": "loop", "op": "match",'
                        ' "value": true/false}); when=true is not allowed (an unconditional'
                        " table means the detector's result is never checked)"
                    )
            # true is exclusive: an unconditional table admits no other when
            elif len(rules) != 1:
                errors.append(
                    f"{rule_where}: when=true must be a table's only rule (a pure always step);"
                    " use otherwise as the fallback rule of a mixed table, and a to list for"
                    " conditional parallel plus unconditional parallel"
                )
        elif when == DEFAULT_BRANCH_WHEN:
            default_positions.append(index)
        elif isinstance(when, list):
            if not when:
                errors.append(
                    f"{rule_where}: the when condition list must not be empty"
                    " (use true when unconditional)"
                )
            else:
                for atom in when:
                    _validate_routing_atom(atom, signals=signals, errors=errors, where=rule_where)
        else:
            errors.append(
                f'{rule_where}: when only allows true / "otherwise" / a routingCondition'
                f" list, got {when!r}"
            )
        continue_flag = rule.get("continue")
        if continue_flag is not None and not isinstance(continue_flag, bool):
            errors.append(f"{rule_where}: continue must be a boolean")
        target = rule.get("to", ...)
        if target is ...:
            errors.append(f"{rule_where}: the to field is missing")
        elif target == END_LITERAL:
            if continue_flag is True:
                errors.append(
                    f'{rule_where}: a rule with continue must not use to "end"'
                    " (a hit ends the run; nothing follows)"
                )
        elif isinstance(target, list):
            if not target:
                errors.append(f"{rule_where}: the to list must not be empty")
            else:
                for item in target:
                    if item == END_LITERAL:
                        errors.append(
                            f'{rule_where}: the to list must not mix in "end" (a fan-out'
                            " either enters steps or ends the run, never both)"
                        )
                    elif not isinstance(item, str):
                        errors.append(
                            f"{rule_where}: every item of the to list must be a step id,"
                            f" got {_type_name(item)}"
                        )
                    elif item not in steps:
                        errors.append(
                            f"{rule_where}: the to list references an undeclared step: {item!r}"
                        )
                string_items = [t for t in target if isinstance(t, str)]
                if len(set(string_items)) != len(string_items):
                    errors.append(f"{rule_where}: the to list must not contain duplicate step ids")
        elif isinstance(target, str) and target in steps:
            pass
        else:
            errors.append(
                f'{rule_where}: to only allows a declared step id / a list of step ids / "end",'
                f" got {target!r}"
            )
        # reset 声明校验（Issue #158）：在进入被探测步骤的转移上宣告新一轮循环
        # 开始（走这条边时把 watch 该目标的 detector 轮内计数归零）
        reset_flag = rule.get("reset")
        if reset_flag is not None and not isinstance(reset_flag, bool):
            errors.append(f"{rule_where}: reset must be a boolean")
        elif reset_flag is True:
            if continue_flag is True:
                errors.append(
                    f"{rule_where}: reset must not combine with continue"
                    " (a reset applies to entering a single target)"
                )
            if isinstance(target, list):
                errors.append(
                    f"{rule_where}: reset only allows a single-target rule (to is a single"
                    " step id), not a target list"
                )
            elif target == END_LITERAL:
                errors.append(
                    f'{rule_where}: reset must not point to "end" (ending the run enters nothing)'
                )
            elif isinstance(target, str) and target in steps:
                watched = any(
                    isinstance(s, dict)
                    and s.get("type") == LOOP_COUNT_DETECTOR_TYPE
                    and s.get("watch") == target
                    for s in steps.values()
                )
                if not watched:
                    errors.append(
                        f"{rule_where}: the reset target {target!r} is not the watch of any"
                        " loop_count_detector (a reset only makes sense on a transition into"
                        " the watched step)"
                    )
    # The structural rules of the default rule
    if len(default_positions) > 1:
        errors.append(
            f"{where}: at most one otherwise rule is allowed, got {len(default_positions)}"
        )
    for pos in default_positions:
        if pos != len(rules) - 1:
            errors.append(f"{where}: the otherwise rule must be the last rule of the table")
        if isinstance(rules[pos], dict) and rules[pos].get("continue") is not None:
            errors.append(f"{where}: the otherwise rule must not declare continue")


def _validate_loop_count_detector(
    step: dict[str, Any],
    *,
    step_id: str,
    steps: dict[str, dict[str, Any]],
    errors: list[str],
    where: str,
) -> None:
    """The loop-count detector validation (Issue #137 flat form; Issue #151 v4 signals).

    The output shape is the mechanism's own — the built-in boolean entry
    `loop` (hidden string→bool formatter over the detector's step_response);
    routing conditions reference it by the bare name (`{"output": "loop",
    "op": "match", "value": true}`). There is nothing for the author to
    declare, so declaring outputs (or the legacy nested condition object) is
    rejected.
    """
    watch = step.get("watch")
    if not isinstance(watch, str) or watch not in steps:
        errors.append(f"{where}: watch must be a declared step id, got {watch!r}")
    elif watch == step_id:
        errors.append(
            f"{where}: watch must not be the step itself"
            " (a self-check inside the loop never advances)"
        )
    limit = step.get("limit")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        errors.append(f"{where}: limit must be a positive integer")
    if step.get("outputs") is not None:
        errors.append(
            f"{where}: loop_count_detector declares no outputs (its decision output is the"
            ' built-in boolean entry loop; write the routing condition as {"output": "loop",'
            ' "op": "match", "value": true/false})'
        )
    if step.get("condition") is not None:
        errors.append(
            f"{where}: the nested condition declaration is removed; the fields are flattened"
            " into watch / limit (Issue #137)"
        )


def _validate_auto_reply(
    step: dict[str, Any],
    *,
    step_id: str,
    errors: list[str],
    where: str,
) -> None:
    """The built-in auto-reply step validation (GitLab #276, templates.md §4.4.4).

    The step is engine-evaluated: the author declares only the maximum reply
    count and the reply text; the engine keeps the internal replied_count
    runtime state (never a template field), so every field outside the five
    accepted ones is rejected at the write entry. max_reply_count stays within
    the JavaScript safe integer so a saved template survives a web UI round
    trip; auto_reply_content must contain at least one non-whitespace
    character and is saved verbatim.
    """
    for field in sorted(set(step) - AUTO_REPLY_STEP_FIELDS):
        if isinstance(errors, ValidationMessages):
            errors.set_location(path=["steps", step_id, field], step_id=step_id, field=field)
        errors.append(
            f"{where}: an auto_reply step must not declare {field!r} (only the keys type /"
            " max_reply_count / auto_reply_content / step_response / routing are allowed)"
        )
    if isinstance(errors, ValidationMessages):
        errors.set_location(
            path=["steps", step_id, "max_reply_count"], step_id=step_id, field="max_reply_count"
        )
    max_reply_count = step.get("max_reply_count")
    if (
        not isinstance(max_reply_count, int)
        or isinstance(max_reply_count, bool)
        or not 0 <= max_reply_count <= MAX_SAFE_INTEGER
    ):
        errors.append(
            f"{where}: max_reply_count must be an integer from 0 to {MAX_SAFE_INTEGER}"
            " (a boolean is not an integer)"
        )
    if isinstance(errors, ValidationMessages):
        errors.set_location(
            path=["steps", step_id, "auto_reply_content"],
            step_id=step_id,
            field="auto_reply_content",
        )
    if _is_blank(step.get("auto_reply_content")):
        errors.append(
            f"{where}: auto_reply_content must be a string with at least one non-whitespace"
            " character (saved verbatim, not trimmed)"
        )


def _validate_auto_reply_routing(
    rules: list[Any],
    *,
    step_id: str,
    errors: list[str],
    where: str,
) -> None:
    """The auto_reply routing table (templates.md §4.4.4): exactly two rules.

    The step exists to branch on its built-in boolean entry, so the table must
    be two single-condition rules — one {"output": "auto_reply", "op": "match",
    "value": true} and one with value false — each routing to a declared step
    or "end" (the author's choice, in any order). Unconditional rules,
    otherwise, continue and fan-out target lists are rejected (an unconditional
    table would auto reply without ever looking at the result). Every message
    is located at its routing rule so the UI can mark the offending control.
    """
    seen: dict[bool, int] = {}
    for index, rule in enumerate(rules):
        rule_where = f"{where}[{index}]"
        if isinstance(errors, ValidationMessages):
            errors.set_location(
                path=["steps", step_id, "routing", index],
                step_id=step_id,
                field="routing",
                rule_index=index,
            )
        if not isinstance(rule, dict):
            continue  # the shape error is already reported by the general table check
        if rule.get("continue") is not None:
            errors.append(f"{rule_where}: an auto_reply rule must not declare continue")
        if not isinstance(rule.get("to"), str):
            errors.append(
                f"{rule_where}: an auto_reply rule only allows a single target (a declared step"
                f' id or "end")'
            )
        when = rule.get("when")
        atom = when[0] if isinstance(when, list) and len(when) == 1 else None
        if (
            isinstance(atom, dict)
            and atom.get("output") == AUTO_REPLY_ENTRY
            and atom.get("op") == "match"
            and type(atom.get("value")) is bool
        ):
            seen[atom["value"]] = index
            continue
        errors.append(
            f"{rule_where}: an auto_reply rule only allows the single condition"
            f' {{"output": "auto_reply", "op": "match", "value": true/false}}'
            " (unconditional rules and otherwise are not accepted)"
        )
    if len(rules) != 2 or set(seen) != {True, False}:
        if isinstance(errors, ValidationMessages):
            errors.set_location(
                path=["steps", step_id, "routing"], step_id=step_id, field="routing"
            )
        errors.append(
            f"{where}: an auto_reply step requires exactly two routing rules, one with the"
            ' condition {"output": "auto_reply", "op": "match", "value": true} and one with'
            ' {"output": "auto_reply", "op": "match", "value": false}'
        )


def step_provider_candidates(step: dict[str, Any]) -> list[dict[str, Any]]:
    """The ordered provider candidates of an agent step (a pure reader of saved templates; no validation).

    The old single format reads as one candidate built from the step's four
    fields; the providers list format reads as the declared list. Both shapes
    were validated at the write entries; the runtime consumes the result as-is.
    Malformed items cannot exist in validated data; dropping them keeps a
    corrupted body failing as provider_missing instead of crashing.
    """
    declared = step.get("providers")
    if isinstance(declared, list) and declared:
        return [dict(item) for item in declared if isinstance(item, dict)]
    provider = step.get("provider")
    if isinstance(provider, str) and provider != "":
        return [
            {
                "provider": provider,
                "agent": step.get("agent"),
                "model": step.get("model"),
                "thought_level": step.get("thought_level"),
            }
        ]
    return []


# 无响应双计时默认值（Issue #278）。首 token 超时按剩余候选区分：还有后续
# 候选时用短值——超时即切换（用户等待时长优先，代价只是放弃一次没有产出的
# 请求）；最后一个候选用长值——没有可切换的目标，多等优于早失败。事件间隔
# 超时统一长值：健康步骤内部实测最长事件间隔 373 秒（codex thought_level=
# high 的最后一段长输出），短于此值会误杀正常步骤。
FIRST_TOKEN_TIMEOUT_WITH_CANDIDATES = 180.0
FIRST_TOKEN_TIMEOUT_LAST_CANDIDATE = 600.0
EVENT_GAP_TIMEOUT_SECONDS = 600.0


def resolve_first_token_timeout_seconds(
    step: dict[str, Any], candidates: list[dict[str, Any]], attempt_no: int
) -> float:
    """The first-token timeout of one attempt (a pure reader of saved templates).

    Override order: the step's own ``first_token_timeout_seconds`` declaration
    (write-time validated: positive finite number or null) wins; otherwise the
    candidate-aware default — the short value while another candidate remains
    after this attempt, the long value for the last one.
    """
    declared = step.get("first_token_timeout_seconds")
    if (
        isinstance(declared, (int, float))
        and not isinstance(declared, bool)
        and math.isfinite(declared)
        and declared > 0
    ):
        return float(declared)
    if attempt_no < len(candidates):
        return FIRST_TOKEN_TIMEOUT_WITH_CANDIDATES
    return FIRST_TOKEN_TIMEOUT_LAST_CANDIDATE


def _validate_provider_candidates(
    step: dict[str, Any],
    *,
    errors: list[str],
    where: str,
) -> None:
    """The providers list of an agent step: the ordered candidates, executed in
    the listed order at runtime.

    Each candidate is an object: provider is a required non-empty string;
    agent / model / thought_level are optional overrides that fall back to the
    provider's own defaults when unset. The provider order is meaningful, so
    duplicates are rejected. Same as every other template rule, this runs at
    the write entries only; the runtime consumes the validated list as-is.
    """
    candidates = step.get("providers")
    if not isinstance(candidates, list):
        errors.append(f"{where}: providers must be a list of candidate objects")
        return
    if not candidates:
        errors.append(f"{where}: providers must declare at least one candidate")
        return
    seen_providers: set[str] = set()
    for index, item in enumerate(candidates):
        item_where = f"{where}: providers[{index}]"
        if not isinstance(item, dict):
            errors.append(f"{item_where}: the candidate must be an object")
            continue
        unknown = set(item) - PROVIDER_CANDIDATE_KEYS
        if unknown:
            errors.append(
                f"{item_where}: only allows the provider / agent / model / thought_level"
                f" keys; unexpected keys: {sorted(unknown)}"
            )
        provider_value = item.get("provider")
        if not isinstance(provider_value, str) or provider_value == "":
            errors.append(f"{item_where}: provider must be a non-empty string")
            provider_value = None
        elif provider_value in seen_providers:
            errors.append(f"{item_where}: duplicate provider {provider_value!r} in providers")
        else:
            seen_providers.add(provider_value)
        for field in ("agent", "model", "thought_level"):
            if item.get(field) is not None and not isinstance(item.get(field), str):
                errors.append(f"{item_where}: {field} must be a string or null")


def _reachable_steps(entry: str, edges: dict[str, set[str]]) -> set[str]:
    """All steps reachable from entry along the routing graph (including entry itself)."""
    seen: set[str] = set()
    stack = [entry]
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        stack.extend(edges.get(node, set()) - seen)
    return seen


def _table_edges(tables_by_step: dict[str, list[dict[str, Any]]]) -> dict[str, set[str]]:
    """The step graph of all routing tables (for reachability checks)."""
    edges: dict[str, set[str]] = {}
    for from_id, tables in tables_by_step.items():
        for table in tables:
            for rule in table["rules"]:
                edges.setdefault(from_id, set()).update(branch_step_targets(rule))
    return edges


def _pruned_edges(
    tables_by_step: dict[str, list[dict[str, Any]]], removed_steps: set[str]
) -> dict[str, set[str]]:
    """The routing graph after removing steps per the deletion semantics.

    A rule whose target list contains a removed step is removed wholesale
    (targets are indivisible); a single-target rule only loses that target
    (the rule stays but produces no outgoing edge).
    """
    edges: dict[str, set[str]] = {}
    for from_id, tables in tables_by_step.items():
        for table in tables:
            for rule in table["rules"]:
                targets = branch_step_targets(rule)
                if not targets:
                    continue
                if isinstance(rule.get("to"), list):
                    if any(t in removed_steps for t in targets):
                        continue
                    edges.setdefault(from_id, set()).update(targets)
                else:
                    if targets[0] in removed_steps:
                        continue
                    edges.setdefault(from_id, set()).add(targets[0])
    return edges


def _atom_literal_texts(when: list[Any]) -> list[tuple[str, list[Any]]]:
    """(output, operand list) of an atom list's enum-relevant atoms (coverage bookkeeping)."""
    out: list[tuple[str, list[Any]]] = []
    for atom in when:
        if not isinstance(atom, dict):
            continue
        op = atom.get("op")
        if op == "match" and "value" in atom:
            out.append((str(atom.get("output")), [atom.get("value")]))
        elif op == "in" and isinstance(atom.get("values"), list):
            out.append((str(atom.get("output")), atom["values"]))
    return out


def compute_warnings(body: dict[str, Any]) -> list[str]:
    """The hint-level coverage check (does not block creation).

    One warning subject = one signal (one declared entry referenced by the
    step's routing conditions):
    - enum and boolean signals: the union of the atoms' literals must cover
      every possible value, or the table must carry a default / true rule;
      the missing values are named in the warning;
    - an open-domain signal (string / number / list): the table must carry a default
      rule or a true rule (contains can not enumerate);
    - several same-target rules without continue: only the first is reachable
      (ordering priority — spelled out so the author notices);
    - steps unreachable from entry still warn (kept from v2).
    """
    steps = body.get("steps") or {}
    if not isinstance(steps, dict):
        return []
    warnings = ValidationMessages("warning")
    entry = body.get("entry")
    tables_by_step: dict[str, list[dict[str, Any]]] = {}
    for step_id, step in steps.items():
        if not isinstance(step_id, str) or not isinstance(step, dict):
            continue
        table = step_routing_table(step_id, step)
        if table is None:
            continue
        warnings.set_location(path=["steps", step_id, "routing"], step_id=step_id, field="routing")
        tables_by_step[step_id] = [table]
        rules = [r for r in table["rules"] if isinstance(r, dict)]
        if not rules:
            continue
        has_default = any(r.get("when") == DEFAULT_BRANCH_WHEN for r in rules)
        has_true = any(r.get("when") is True for r in rules)
        signals = step_signal_map(step)
        # detector 在判 false 回 watch 的转移上声明 reset：每次回循环体都重新
        # 计数，limit ≥ 2 时轮内计数永远达不到上限，检测器恒判 false（作者
        # 显式制造无限循环时提示确认，不拒收）
        if step.get("type") == LOOP_COUNT_DETECTOR_TYPE:
            watch = step.get("watch")
            limit = step.get("limit")
            self_reset = any(
                isinstance(r, dict) and r.get("reset") is True and watch in branch_step_targets(r)
                for r in rules
            )
            if self_reset and isinstance(limit, int) and limit >= 2:
                warnings.append(
                    f"step {step_id}: the rule that returns to {watch!r} on false declares reset"
                    f" (with limit={limit} the per-round count resets on every pass, the"
                    " detector always judges false, and the loop never reaches its limit)"
                )
        # Per-signal coverage over the rules' atoms
        covered: dict[str, set[str]] = {}
        referenced: set[str] = set()
        for rule in rules:
            when = rule.get("when")
            if not isinstance(when, list):
                continue
            for output, literals in _atom_literal_texts(when):
                referenced.add(output)
                covered.setdefault(output, set()).update(str(v) for v in literals)
        for output in sorted(referenced):
            signal = signals.get(output)
            if signal is None:
                continue
            if has_default or has_true:
                continue  # full coverage by construction
            possible_values: list[tuple[str, str]] | None = None
            if signal["domain"] == "enum" and signal.get("enum_values"):
                possible_values = [(value, value) for value in signal["enum_values"]]
            elif signal.get("scalar_type") == "boolean":
                possible_values = [("True", "true"), ("False", "false")]
            if possible_values is not None:
                missing = [
                    display
                    for stored, display in possible_values
                    if stored not in covered.get(output, set())
                ]
                if missing:
                    warnings.append(
                        f"step {step_id}: branches on entry {output!r} do not cover the values:"
                        f" {', '.join(missing)} (when such a value appears no rule fires and"
                        " the whole round fails)"
                    )
            else:
                warnings.append(
                    f"step {step_id}: entry {output!r} has open values; the branches carry"
                    " neither an otherwise default rule nor a when=true rule (an uncovered"
                    " value fails the whole round)"
                )
        # Same-target ordering shadowing (only the first no-continue rule fires)
        seen_targets: dict[str, int] = {}
        for index, rule in enumerate(rules):
            if rule.get("when") in (True, DEFAULT_BRANCH_WHEN) or rule.get("continue"):
                continue
            targets = branch_step_targets(rule)
            for target in targets:
                if target in seen_targets and seen_targets[target] != index:
                    warnings.set_location(
                        path=["steps", step_id, "routing", index],
                        step_id=step_id,
                        field="routing",
                        rule_index=index,
                    )
                    warnings.append(
                        f"step {step_id}: target {target!r} has multiple rules without continue;"
                        f" only the first (rule {seen_targets[target] + 1}) is reachable"
                        " (order is priority)"
                    )
                    break
                seen_targets.setdefault(target, index)
    if isinstance(entry, str) and entry in steps:
        reachable = _reachable_steps(entry, _table_edges(tables_by_step))
        for step_id in sorted(set(steps) - reachable):
            warnings.set_location(path=["steps", step_id], step_id=step_id)
            warnings.append(f"step {step_id}: not reachable from entry (never runs)")
    return warnings


# ---- the one-shot migration of legacy bodies ----


def migrate_template_body(body: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Migrate legacy bodies to the current form, best effort (notes record every drop).

    Passes:
    1. v2→v3 top-level transitions (see the mapping table below);
    2. the loop-count detector rename (Issue #137): the early-v3
       `type: "condition"` nested form becomes the flat loop_count_detector;
    3. v3→v4 (Issue #151): per-entry tables merge into the step's single
       table with self-describing routingConditions; response-table text
       conditions drop; trailing `true` in a mixed table becomes otherwise;
       detector literals become boolean atoms on `loop`; origin entries
       resolve (rename → built-in key reference, append/once → string
       extraction); via / deliverables drop; `<step_id>.response`
       references rewrite to `<step_id>.step_response`.
    """
    if not isinstance(body, dict):
        return body, []
    migrated, notes = _migrate_v2_transitions(body)
    detector_notes = _migrate_detector(migrated)
    notes.extend(detector_notes)
    migrated, v4_notes = _migrate_v3_to_v4(migrated)
    notes.extend(v4_notes)
    return migrated, notes


def _migrate_v2_transitions(body: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """The v2 → v3 pass of the flat top-level transitions.

    Mechanical mapping, best effort:
    - `when: "always"` → a when=true rule on step.routing (the response table);
    - output.<name> conditions → rules on that entry's routing (a multi-key
      AND keeps its first output key only — noted);
    - `when: "otherwise"` → the default rule of the last entry table when the
      step gained entry tables, else the response table;
    - to null → "end"; status conditions / to "failed" / max_loops / message are
      dropped — each drop is recorded in the returned notes.
    A body without top-level transitions is returned unchanged (empty notes).
    """
    if "transitions" not in body:
        return body, []
    migrated = copy.deepcopy(body)
    old_rules = migrated.pop("transitions")
    notes: list[str] = []
    if not isinstance(old_rules, list):
        return migrated, ["the legacy transitions field is not a list; removed outright"]
    steps = migrated.get("steps") or {}
    for rule in old_rules:
        if not isinstance(rule, dict):
            notes.append("a legacy rule is not an object; dropped")
            continue
        from_id = rule.get("from")
        step = steps.get(from_id) if isinstance(from_id, str) else None
        if not isinstance(step, dict):
            notes.append(f"legacy rule from={from_id!r} is not a declared step; dropped")
            continue
        when = rule.get("when")
        target = rule.get("to")
        if target == "failed":
            notes.append(
                f'the to:"failed" rule of step {from_id} was dropped (v3 has no'
                " failed-termination target; business termination moved to routing on the"
                " Result value)"
            )
            continue
        if target is None:
            target = END_LITERAL
        # when mapping
        result_name: str | None = None  # None = the response table
        rule_when: Any = True
        if when == "always":
            rule_when = True
        elif when == "otherwise":
            rule_when = DEFAULT_BRANCH_WHEN
        elif isinstance(when, dict):
            output_keys = [k for k in when if k.startswith("output.")]
            if "status" in when:
                notes.append(
                    f"the status condition of step {from_id} was dropped (in v3 a job failure"
                    " does not enter routing; on_abnormal_exit handles it)"
                )
            if not output_keys:
                if "status" not in when:
                    notes.append(f"a condition rule of step {from_id} was unrecognized; dropped")
                    continue
                # A status-only rule degrades to an unconditional rule — but never a
                # duplicate: a when=true rule already present covers it (two status
                # rules would otherwise produce an invalid double-true table)
                existing = step.get("routing")
                if isinstance(existing, list) and any(
                    isinstance(b, dict) and b.get("when") is True for b in existing
                ):
                    notes.append(
                        f"a status condition of step {from_id} was dropped (the step already"
                        " has a when=true rule; no duplicate downgrade is needed)"
                    )
                    continue
                rule_when = True  # a status-only rule degrades to unconditional
            else:
                result_name = output_keys[0][len("output.") :]
                if len(output_keys) > 1:
                    notes.append(
                        f"a multi-key AND condition of step {from_id} was migrated by its"
                        f" first key {result_name!r} (a v3 branch condition acts on a single"
                        " result only)"
                    )
                rule_when = when[output_keys[0]]
        # max_loops / message are not representable in v3
        if rule.get("max_loops") is not None:
            notes.append(
                f"max_loops={rule.get('max_loops')} of step {from_id} was dropped"
                " (in v3 a loop cap is spelled explicitly with a type=condition loop check"
                " step)"
            )
        if rule.get("message") is not None:
            notes.append(
                f"the message on a rule of step {from_id} was dropped"
                " (v3 has no failed-termination target)"
            )
        branch = {"when": rule_when, "to": target}
        if rule.get("continue"):
            branch["continue"] = True
        # The routing list the rule lands on: a default rule joins the
        # entry tables when the step gained any (preserving the v2 reading
        # "otherwise caught the flat rule list's misses"), else the response table
        if rule_when == DEFAULT_BRANCH_WHEN and result_name is None:
            entry_tables = [
                e
                for e in (step.get("outputs") or [])
                if isinstance(e, dict) and isinstance(e.get("routing"), list) and e["routing"]
            ]
            if entry_tables:
                routing = entry_tables[-1].setdefault("routing", [])
            else:
                routing = step.setdefault("routing", [])
        elif result_name is None:
            routing = step.setdefault("routing", [])
        else:
            entries = [e for e in (step.get("outputs") or []) if isinstance(e, dict)]
            entry = next((e for e in entries if e.get("name") == result_name), None)
            if entry is None:
                notes.append(
                    f"a condition of step {from_id} references the undeclared entry"
                    f" {result_name!r}; the branch goes to the response table"
                )
                routing = step.setdefault("routing", [])
            else:
                routing = entry.setdefault("routing", [])
        routing.append(branch)
    return migrated, notes


def _migrate_detector(body: dict[str, Any]) -> list[str]:
    """The detector rename pass (Issue #137): early-v3 condition steps to the flat form.

    `{"type": "condition", "condition": {"kind": "loop", "watch", "limit", "when_true"},
       "outputs": [two-value enum (with routing)]}` becomes
    `{"type": "loop_count_detector", "watch", "limit"}` — the enum entry drops
    wholesale and its routing branches rewrite the old true-value / other-value
    literals to "true" / "false" on the step-level routing table. Steps that do
    not match the early-v3 shape exactly are left in place for the server
    validation to reject (a note is recorded).
    """
    notes: list[str] = []
    steps = body.get("steps")
    if not isinstance(steps, dict):
        return notes
    for step_id, step in steps.items():
        if not isinstance(step, dict) or step.get("type") != "condition":
            continue
        condition = step.get("condition")
        if not isinstance(condition, dict) or condition.get("kind") != "loop":
            notes.append(
                f"step {step_id}: the legacy type=condition declaration is incomplete (no"
                " condition object with kind=loop); not migrated automatically, validation"
                " will reject it on save"
            )
            continue
        watch = condition.get("watch")
        limit = condition.get("limit")
        when_true = condition.get("when_true")
        outputs = step.get("outputs") if isinstance(step.get("outputs"), list) else []
        entries = [e for e in outputs if isinstance(e, dict)]
        entry = entries[0] if len(entries) == 1 else None
        branches = entry.get("routing") if isinstance(entry, dict) else None
        rewritten: list[dict[str, Any]] = []
        if isinstance(branches, list):
            for branch in branches:
                if not isinstance(branch, dict):
                    continue
                when = branch.get("when")
                next_branch = dict(branch)
                if when == when_true:
                    next_branch["when"] = "true"
                elif isinstance(when, str) and when != DEFAULT_BRANCH_WHEN and when != "true":
                    next_branch["when"] = "false"
                rewritten.append(next_branch)
        migrated_step: dict[str, Any] = {"type": LOOP_COUNT_DETECTOR_TYPE}
        migrated_step["watch"] = watch
        migrated_step["limit"] = limit
        if isinstance(rewritten, list) and rewritten:
            migrated_step["routing"] = rewritten
        # 往返保留的未知键原样带过（extra 由序列化层处理）
        for key, value in step.items():
            if key in ("type", "condition", "outputs", "watch", "limit", "routing"):
                continue
            migrated_step[key] = value
        steps[step_id] = migrated_step
        notes.append(
            f"step {step_id}: type=condition (nested condition + two-value enum entry) was"
            " migrated to type=loop_count_detector (fields flattened into watch/limit, the"
            " output becomes the implicit true/false, routing literals rewritten accordingly)"
        )
    return notes


def _v3_when_to_atoms(
    when: Any, *, signal_name: str
) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Rewrite one v3 branch when (scoped to the entry named signal_name) into a v4 atom list.

    Returns (atoms, drop_reason): atoms is None with drop_reason="unrecognized"
    when the when is not representable; atoms is None with no reason for the
    unconditional / default forms (the caller keeps them as-is).
    """
    if when is True or when == DEFAULT_BRANCH_WHEN:
        return None, None  # unconditional / default: handled by the caller
    if isinstance(when, dict) and len(when) == 1:
        operator, operand = next(iter(when.items()))
        if operator in ("in", "contains_any"):
            if isinstance(operand, list):
                return [{"output": signal_name, "op": operator, "values": list(operand)}], None
            return None, "unrecognized"
        return [{"output": signal_name, "op": operator, "value": operand}], None
    if isinstance(when, (str, int, float)) and not isinstance(when, bool):
        return [{"output": signal_name, "op": "match", "value": when}], None
    return None, "unrecognized"


def _body_has_v3_routing_markers(body: dict[str, Any]) -> bool:
    """Whether the body still carries any v3 routing marker (making the v4 pass do work).

    Used for the migration's idempotency: a body without markers (already v4,
    or v4-clean from the start) is returned as the same object so the server's
    `migrated is body` skip keeps holding — a second boot must never re-migrate
    (and thereby damage) an already-migrated body.
    """
    if "deliverables" in body:
        return True
    final_response = body.get("final_response")
    if (
        isinstance(final_response, dict)
        and isinstance(final_response.get("artifact"), str)
        and final_response["artifact"].endswith(".response")
    ):
        return True
    steps = body.get("steps")
    if not isinstance(steps, dict):
        return False
    for step in steps.values():
        if not isinstance(step, dict):
            continue
        for entry in step.get("outputs") or []:
            if not isinstance(entry, dict):
                continue
            if entry.get("format") == "origin" or "via" in entry or "routing" in entry:
                return True
        for key in step.get("extra_inputs") or []:
            if isinstance(key, str) and key.endswith(".response"):
                return True
        for rule in step.get("routing") or []:
            if not isinstance(rule, dict):
                continue
            when = rule.get("when")
            # v4 when forms are exactly: True / "otherwise" / an atom list
            if isinstance(when, dict):
                return True  # v3 operator object
            if (
                isinstance(when, (str, int, float))
                and not isinstance(when, bool)
                and when != DEFAULT_BRANCH_WHEN
            ):
                return True  # v3 bare literal (a response text condition or a detector true/false)
    return False


def _migrate_v3_to_v4(body: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """The v3 → v4 pass (Issue #151): single step-owned tables, self-describing conditions.

    Mechanical mapping, best effort (every drop is recorded):
    - the response table's value conditions (text match on the reply) drop —
      the raw layer is data, never a routing signal;
    - per-entry tables merge into step.routing with atoms naming their entry;
      a response-table unconditional rule (true, or an otherwise whose guard
      conditions were text ones and dropped) co-existing with entry rules is
      the v3 multi-table union — rewritten by appending its targets to every
      rule's to list plus a trailing otherwise (the v4 to-list spelling of
      "conditional parallel + unconditional parallel"); an unconditional
      to:"end" dominated the whole v3 evaluation — the other rules were dead
      and drop with a note;
    - a trailing non-continue `true` in a mixed table becomes `otherwise`
      (behaviorally identical); an entry-table continue+true rule drops
      (its always-parallel targets should be spelled via to lists);
    - detector literals "true"/"false" become boolean atoms on `loop`;
    - origin entries resolve: a pure rename (overwrite + always) drops and
      its references rewrite to `<step_id>.step_response`; an append / once
      entry becomes a string extraction keeping its update_mode / consume;
    - per-entry via fields drop (the engine picks the channel);
    - deliverables drops (artifacts are consumable directly);
    - `<step_id>.response` references (extra_inputs / final_response)
      rewrite to `<step_id>.step_response`.

    Idempotent: a body without v3 markers is returned as the same object
    (empty notes) — see _body_has_v3_routing_markers.
    """
    if not _body_has_v3_routing_markers(body):
        return body, []
    migrated = copy.deepcopy(body)
    notes: list[str] = []
    steps = migrated.get("steps")
    if not isinstance(steps, dict):
        steps = {}
    rename_map: dict[str, str] = {}

    def rewrite_key(key: Any) -> Any:
        if isinstance(key, str) and key.endswith(".response"):
            return key[: -len(".response")] + BUILTIN_RESPONSE_KEY_SUFFIX
        return rename_map.get(key, key) if isinstance(key, str) else key

    for step_id, step in steps.items():
        if not isinstance(step, dict):
            continue
        is_detector = step.get("type") == LOOP_COUNT_DETECTOR_TYPE
        # ---- origin entries resolve first (later reference rewrites use the map) ----
        kept_outputs: list[Any] = []
        for entry in step.get("outputs") or []:
            if not isinstance(entry, dict) or entry.get("format") != "origin":
                kept_outputs.append(entry)
                continue
            name = entry.get("name")
            is_human = step.get("type") == "human"
            append_or_once = (
                entry.get("update_mode") == "append" or entry.get("consume") == CONSUME_ONCE
            )
            # A human step's origin entry value is the submitted text — identical
            # to step_response by construction, so it always resolves as a rename
            # (v4 human entries are enum-only; no string extraction exists there)
            if append_or_once and not is_human:
                next_entry = dict(entry)
                next_entry.pop("via", None)
                next_entry.pop("routing", None)
                next_entry["format"] = {"type": "string"}
                kept_outputs.append(next_entry)
                notes.append(
                    f"step {step_id}: the origin entry {name!r} (append/once) became a string"
                    " extraction entry (the value changed from the full reply to the"
                    " extracted value; the semantics shifted slightly, please review)"
                )
            else:
                if isinstance(name, str) and name != "":
                    rename_map[name] = f"{step_id}{BUILTIN_RESPONSE_KEY_SUFFIX}"
                notes.append(
                    f"step {step_id}: the origin entry {name!r} was removed; references"
                    f" rewrite to {step_id}{BUILTIN_RESPONSE_KEY_SUFFIX} (the built-in entry"
                    " carries the raw text)"
                )
        if kept_outputs:
            step["outputs"] = kept_outputs
        elif step.get("outputs") is not None:
            step.pop("outputs", None)
        # ---- via fields drop ----
        for entry in step.get("outputs") or []:
            if isinstance(entry, dict) and entry.get("via") is not None:
                dropped_via = entry.pop("via")
                notes.append(
                    f"step {step_id}: via={dropped_via!r} of entry {entry.get('name')!r} was"
                    " dropped (in v4 the engine picks the formatter channel)"
                )

        # ---- routing tables merge into one step-owned table ----
        # A v3 `true` branch carries one of three meanings, decided by its
        # table position: the table's sole rule = unconditional; trailing
        # non-continue after conditions = the table's default (fires only on
        # the table's misses); declared continue = always-parallel (dropped
        # best-effort — its faithful v4 spelling is a to-list merge the
        # author writes by hand; noted).
        response_rules: list[dict[str, Any]] = list(step.get("routing") or [])
        entry_rules: list[dict[str, Any]] = []
        for entry in step.get("outputs") or []:
            if not isinstance(entry, dict):
                continue
            entry_routing = entry.pop("routing", None)
            if not isinstance(entry_routing, list) or not entry_routing:
                continue
            entry_name = str(entry.get("name"))
            for index, branch in enumerate(entry_routing):
                if not isinstance(branch, dict):
                    entry_rules.append(branch)
                    continue
                when = branch.get("when")
                atoms, reason = _v3_when_to_atoms(when, signal_name=entry_name)
                if atoms is not None:
                    next_rule = dict(branch)
                    next_rule["when"] = atoms
                    entry_rules.append(next_rule)
                    continue
                if reason == "unrecognized":
                    notes.append(
                        f"step {step_id}: a condition of entry {entry_name!r} was unrecognized"
                        " and dropped"
                    )
                    continue
                if when is True:
                    true_rule = _v3_true_rule(
                        branch,
                        step_id=step_id,
                        table_len=len(entry_routing),
                        index=index,
                        notes=notes,
                    )
                    if true_rule is not None:
                        entry_rules.append(true_rule)
                    continue
                entry_rules.append(dict(branch))
        merged: list[dict[str, Any]] = []
        for index, branch in enumerate(response_rules):
            if not isinstance(branch, dict):
                merged.append(branch)
                continue
            when = branch.get("when")
            if isinstance(when, list):
                # already a v4 atom list (hand-edited mix) — keep as-is
                merged.append(dict(branch))
                continue
            if is_detector:
                # v3 detector literals → boolean atoms on the built-in `loop` entry
                if isinstance(when, str) and when in ("true", "false"):
                    next_rule = dict(branch)
                    next_rule["when"] = [
                        {"output": DETECTOR_LOOP_ENTRY, "op": "match", "value": when == "true"}
                    ]
                    merged.append(next_rule)
                    continue
                if when is True:
                    true_rule = _v3_true_rule(
                        branch,
                        step_id=step_id,
                        table_len=len(response_rules),
                        index=index,
                        notes=notes,
                    )
                    if true_rule is not None:
                        merged.append(true_rule)
                    continue
                if when == DEFAULT_BRANCH_WHEN:
                    merged.append(dict(branch))
                    continue
                notes.append(f"step {step_id}: a detector condition was unrecognized and dropped")
                continue
            if when is True:
                true_rule = _v3_true_rule(
                    branch, step_id=step_id, table_len=len(response_rules), index=index, notes=notes
                )
                if true_rule is not None:
                    merged.append(true_rule)
                continue
            if when == DEFAULT_BRANCH_WHEN:
                merged.append(dict(branch))
                continue
            notes.append(
                f"step {step_id}: a text condition of the response table ({when!r}) was"
                " dropped (v4 raw text is not a routing condition; declare an enum / boolean"
                " extraction entry to route on content)"
            )
        resp_len = len(merged)
        merged.extend(entry_rules)
        # provenance: response-derived rules come first — a response-table
        # `otherwise` whose guard conditions were all text ones (dropped
        # above) fires unconditionally; entry-derived rules keep their guards
        origins: list[str] = ["resp"] * resp_len + ["entry"] * len(entry_rules)
        merged = _merge_v4_rules(merged, origins=origins, step_id=step_id, notes=notes)
        if merged:
            step["routing"] = merged
        elif "routing" in step:
            step.pop("routing", None)
        # reference rewrites
        if isinstance(step.get("extra_inputs"), list):
            step["extra_inputs"] = [rewrite_key(k) for k in step["extra_inputs"]]
        if isinstance(step.get("extra_input_titles"), dict):
            step["extra_input_titles"] = {
                rewrite_key(key): title for key, title in step["extra_input_titles"].items()
            }

    # template-level fields
    if "deliverables" in migrated:
        dropped = migrated.pop("deliverables")
        notes.append(
            f"deliverables ({dropped!r}) was dropped (v4 removes the deliverables list - the"
            " artifacts pool is consumable directly)"
        )
    final_response = migrated.get("final_response")
    if isinstance(final_response, dict) and isinstance(final_response.get("artifact"), str):
        final_response["artifact"] = rewrite_key(final_response["artifact"])
    return migrated, notes


def _v3_true_rule(
    branch: dict[str, Any],
    *,
    step_id: str,
    table_len: int,
    index: int,
    notes: list[str],
) -> dict[str, Any] | None:
    """Classify one v3 `true` branch by its table position and rewrite it.

    Sole rule of its table = unconditional (kept as `true`); trailing
    non-continue after conditions = the table's default (becomes
    `otherwise`); declared continue = always-parallel (dropped best-effort
    with a note — its faithful v4 spelling is a to-list merge the author
    writes by hand).
    """
    next_rule = dict(branch)
    if branch.get("continue"):
        notes.append(
            f"step {step_id}: a continue+true branch was dropped"
            " (the v4 spelling of unconditional parallel is a to list; write it by hand)"
        )
        return None
    if table_len == 1:
        return next_rule  # sole rule: keeps its unconditional meaning
    if index == table_len - 1:
        # trailing non-continue true = the table's default branch
        next_rule["when"] = DEFAULT_BRANCH_WHEN
        return next_rule
    notes.append(
        f"step {step_id}: a non-trailing when=true branch without continue was dropped"
        " (that shape was invalid under v3 validation; the branches after it were never"
        " evaluated in v3)"
    )
    return None


def _merge_v4_rules(
    rules: list[Any], *, origins: list[str], step_id: str, notes: list[str]
) -> list[Any]:
    """Normalize the merged rule list into a legal single v4 table.

    origins[i] marks rules[i] as response-derived ("resp") or entry-derived
    ("entry"). The v3 multi-table union semantics decide the rewrites:

    - a `true` rule is unconditional (its v3 table fired it regardless); a
      response-derived `otherwise` is unconditional only when it is the sole
      response survivor (its guard conditions were text ones — all dropped);
      an entry-derived `otherwise` keeps its guards (miss of its own table's
      conditions);
    - an unconditional to:"end" dominated the whole v3 evaluation — the other
      rules were dead code and drop (each with a note); the table becomes the
      exclusive `[{when: true, to: "end"}]`;
    - otherwise the unconditional targets append to every remaining rule's to
      list (a rule keeping `to: "end"` is left alone — its hit ends everything
      in v3 too) and the table gains a trailing otherwise covering the miss
      case;
    - with no unconditional rules, a trailing non-continue `true` in a mixed
      conditional table becomes `otherwise` (behaviorally identical — the
      plainest mixed-table case); a sole `otherwise` fires unconditionally —
      spelled `true`.
    """
    pairs = [(r, o) for r, o in zip(rules, origins, strict=False) if isinstance(r, dict)]
    if not pairs:
        return rules
    if len(pairs) == 1:
        # a lone otherwise with no guards before it fires unconditionally — spell it true
        only = pairs[0][0]
        if only.get("when") == DEFAULT_BRANCH_WHEN:
            only["when"] = True
        return rules
    resp_rules = [r for r, origin in pairs if origin == "resp"]
    unconditional: list[dict[str, Any]] = []
    for rule, origin in pairs:
        when = rule.get("when")
        if when is True:
            unconditional.append(rule)
        elif when == DEFAULT_BRANCH_WHEN and origin == "resp" and len(resp_rules) == 1:
            # sole response survivor: its text guards all dropped — fires unconditionally
            unconditional.append(rule)
    if not unconditional:
        # the plain mixed case: a trailing non-continue true becomes otherwise
        last = rules[-1]
        if isinstance(last, dict) and last.get("when") is True and not last.get("continue"):
            last["when"] = DEFAULT_BRANCH_WHEN
        return rules
    always_targets: list[str] = []
    for rule in unconditional:
        for target in branch_step_targets(rule):
            if target not in always_targets:
                always_targets.append(target)
    if any(rule.get("to") == END_LITERAL for rule in unconditional):
        # the unconditional end dominated the whole v3 evaluation
        unconditional_ids = {id(r) for r in unconditional}
        for rule in rules:
            if isinstance(rule, dict) and id(rule) not in unconditional_ids:
                notes.append(
                    f'step {step_id}: a rule coexisting with the unconditional to="end" was'
                    " dropped (that rule was never evaluated in v3)"
                )
        return [{"when": True, "to": END_LITERAL}]
    unconditional_ids = {id(r) for r in unconditional}
    merged_rules: list[Any] = []
    for rule in rules:
        if isinstance(rule, dict) and id(rule) in unconditional_ids:
            continue
        if not isinstance(rule, dict):
            merged_rules.append(rule)
            continue
        next_rule = dict(rule)
        to = next_rule.get("to")
        if to != END_LITERAL and always_targets:
            existing = list(to) if isinstance(to, list) else [to]
            combined = existing + [t for t in always_targets if t not in existing]
            next_rule["to"] = combined if len(combined) > 1 else combined[0]
        merged_rules.append(next_rule)
    default_rule = next(
        (r for r in merged_rules if isinstance(r, dict) and r.get("when") == DEFAULT_BRANCH_WHEN),
        None,
    )
    if default_rule is not None:
        to = default_rule.get("to")
        existing = list(to) if isinstance(to, list) else [to]
        combined = existing + [t for t in always_targets if t not in existing]
        default_rule["to"] = combined if len(combined) > 1 else combined[0]
    else:
        merged_rules.append(
            {
                "when": DEFAULT_BRANCH_WHEN,
                "to": always_targets[0] if len(always_targets) == 1 else list(always_targets),
            }
        )
    # multiple v3 tables could each carry an otherwise — merge them into the
    # single trailing default (targets unioned, best-effort with a note)
    default_rules = [
        r for r in merged_rules if isinstance(r, dict) and r.get("when") == DEFAULT_BRANCH_WHEN
    ]
    if len(default_rules) > 1:
        last_default = default_rules[-1]
        union_targets: list[str] = []
        for rule in default_rules:
            for target in branch_step_targets(rule):
                if target not in union_targets:
                    union_targets.append(target)
        last_default["to"] = union_targets[0] if len(union_targets) == 1 else list(union_targets)
        merged_rules = [r for r in merged_rules if r not in default_rules[:-1]]
        notes.append(
            f"step {step_id}: the otherwise rules of several v3 tables were merged into the"
            " single trailing one (targets unioned)"
        )
    notes.append(
        f"step {step_id}: the response table's unconditional rules were merged into the other"
        " rules' to lists and the otherwise (the v4 spelling of the v3 multi-table union"
        " semantics)"
    )
    return merged_rules


def _check_key_writers(
    *,
    writers: dict[str, list[str]],
    readers: dict[str, list[str]],
    errors: list[str],
) -> None:
    """The static guarantee of extra_inputs: existence — a key being read must have an artifact write declaration (a declared entry or a step's built-in entry)."""
    for key, reader_steps in readers.items():
        if key == ORIGINAL_REQUIREMENT_ARTIFACT:
            continue
        if key not in writers:
            for step_id in reader_steps:
                if isinstance(errors, ValidationMessages):
                    errors.set_location(
                        path=["steps", step_id, "extra_inputs"],
                        step_id=step_id,
                        field="extra_inputs",
                    )
                errors.append(
                    f"step {step_id}: the key {key!r} referenced by extra_inputs has no"
                    " artifact write declaration"
                )


def _check_final_response(
    final_response: Any,
    *,
    entry: str,
    steps: dict[str, dict[str, Any]],
    tables_by_step: dict[str, list[dict[str, Any]]],
    writers: dict[str, list[str]],
    errors: list[str],
) -> None:
    """The final_response validation: only the {"artifact": "<key>"} form; the key must exist in the artifacts pool; after deleting all writer steps of the key, entry must not reach any success-class terminal path (rules-to-end sources and steps without routing tables)."""
    if isinstance(errors, ValidationMessages):
        errors.set_location(path=["final_response"], field="final_response")
    if not isinstance(final_response, dict) or set(final_response) != {"artifact"}:
        errors.append(
            f'final_response only allows the {{"artifact": "<key>"}} form, got {final_response!r}'
        )
        return
    key = final_response["artifact"]
    if not isinstance(key, str) or key == "":
        errors.append("final_response.artifact must be a non-empty string")
        return
    writer_steps = writers.get(key, [])
    if not writer_steps:
        errors.append(
            f"the key {key!r} referenced by final_response is not in the artifacts pool (no writer)"
        )
        return
    if entry in writer_steps:
        return
    # Success-class terminal paths: rules-to-end sources + steps without routing tables
    success_terminals = {
        step_id
        for step_id in steps
        if not tables_by_step.get(step_id)
        or any(
            isinstance(rule, dict) and rule.get("to") == END_LITERAL
            for table in tables_by_step.get(step_id, [])
            for rule in table["rules"]
        )
    }
    pruned_edges = _pruned_edges(tables_by_step, set(writer_steps))
    reachable = _reachable_steps(entry, pruned_edges)
    bad = sorted(success_terminals & reachable)
    if bad:
        errors.append(
            f"after deleting the writer steps of key {key!r} ({', '.join(writer_steps)}),"
            f" entry still reaches a success-class terminal path ({', '.join(bad)});"
            " final_response may get no value"
        )


def validate_template(
    body: Any,
    *,
    agent_ids_by_provider: dict[str, list[str]] | None = None,
    ref_loader: Any = None,
    allowed_original_requirement_declarations: frozenset[str] | None = None,
) -> None:
    """Validate a v4 template or raise TemplateInvalid with all static errors.

    agent_ids_by_provider is retained for source compatibility. Environment
    availability is reported only by validate_template_report as warnings.

    ref_loader (an optional name -> body callable backed by the template
    store) enables the sub-template reference checks: the referenced template
    exists, the inputs mapping matches its declared inputs, the reference
    chain has no cycle. Without a loader only the body-own shape is checked
    (the engine reads embedded copies and never re-validates).
    """
    errors = ValidationMessages("error")
    if not isinstance(body, dict):
        errors.append(f"the template must be a JSON object, got {_type_name(body)}")
        raise TemplateInvalid(list(errors), errors.issues)

    allowed_declarations = allowed_original_requirement_declarations or frozenset()
    if original_requirement_declarations(body) - allowed_declarations:
        errors.set_location(path=[])
        errors.append(
            f"artifact name {ORIGINAL_REQUIREMENT_ARTIFACT!r} is reserved for the"
            " built-in original requirement"
        )

    # ---- template name (the __ prefix is reserved for the system implicit-template namespace) ----
    errors.set_location(path=["name"], field="name")
    name = body.get("name")
    if not isinstance(name, str) or name == "":
        errors.append("name must be a non-empty string")
    elif name.startswith("__"):
        errors.append(
            "name must not start with __ (the prefix is reserved for system implicit templates)"
        )

    if "transitions" in body:
        errors.set_location(path=["transitions"], field="transitions")
        errors.append(
            "the top-level transitions field is removed (v3): routing tables are declared on"
            " each step's routing; legacy templates go through migration on write"
        )
    if "deliverables" in body:
        errors.set_location(path=["deliverables"], field="deliverables")
        errors.append(
            "the deliverables field is removed (v4): the artifacts pool is consumable"
            " directly (extra_inputs / final_response reference artifact keys)"
        )

    # ---- template-level declared inputs (the sub-template contract) ----
    # The names a caller maps when referencing this template as a sub-template
    # step; a direct run simply sees them missing (the omit-if-missing rule)
    template_input_names: set[str] = set()
    errors.set_location(path=["inputs"], field="inputs")
    declared_inputs = body.get("inputs")
    if declared_inputs is not None:
        if (
            not isinstance(declared_inputs, list)
            or not declared_inputs
            or any(
                not isinstance(name, str) or not STEP_ID_PATTERN.match(name)
                for name in declared_inputs
            )
        ):
            errors.append(
                "inputs must be a non-empty list of names matching the step name pattern"
                " (the input names callers map onto this template)"
            )
        elif len(set(declared_inputs)) != len(declared_inputs):
            errors.append("inputs must not contain duplicate names")
        else:
            template_input_names = set(declared_inputs)

    entry = body.get("entry")

    # ---- steps ----
    errors.set_location(path=["steps"], field="steps")
    steps = body.get("steps")
    if not isinstance(steps, dict) or not steps:
        errors.append("steps must be a non-empty object")
        steps = {}

    artifact_writers: dict[str, list[str]] = {}  # key -> writer step list
    artifact_owner: dict[str, str] = {}  # key -> first declaring step
    readers: dict[str, list[str]] = {}  # key -> reader step list
    # The sub-template references of this body: (step id, ref name, mapping or
    # None, error prefix) — checked after the graph section (needs the writers
    # map and, when a ref_loader is given, the referenced bodies)
    sub_refs: list[tuple[str, str, dict | None, str]] = []

    for step_id, step in steps.items():
        errors.set_location(
            path=["steps", step_id], step_id=step_id if isinstance(step_id, str) else None
        )
        if not isinstance(step_id, str) or not STEP_ID_PATTERN.match(step_id):
            errors.append(
                f"step name {step_id!r} is invalid (must match {STEP_ID_PATTERN.pattern})"
            )
            continue
        if step_id in RESERVED_STEP_IDS:
            errors.append(f"step name {step_id!r} is reserved")
        if step_id.endswith(FORMATTER_SLOT_SUFFIX):
            errors.append(
                f"step name {step_id!r} must not end with {FORMATTER_SLOT_SUFFIX} (reserved suffix)"
            )
        if not isinstance(step, dict):
            errors.append(f"step {step_id}: the definition must be an object")
            continue
        where = f"step {step_id}"
        if "step_response" in step:
            response_config = step["step_response"]
            if not isinstance(response_config, dict):
                errors.append(f"{where}: step_response must be an object")
            else:
                unknown = set(response_config) - {"consume"}
                if unknown:
                    errors.append(
                        f"{where}: step_response only allows consume; unexpected keys:"
                        f" {sorted(unknown)}"
                    )
                if response_config.get("consume", CONSUME_ALWAYS) not in CONSUME_MODES:
                    errors.append(f"{where}: step_response.consume only allows always/once")
        step_type = step.get("type", "agent")
        if step_type not in STEP_TYPES:
            errors.append(f"{where}: type must be one of {'/'.join(STEP_TYPES)}, got {step_type!r}")
            step_type = "agent"
        if step_type in (LOOP_COUNT_DETECTOR_TYPE, FOR_EACH_TYPE):
            if step.get("config") is not None and not _is_blank(step.get("config")):
                errors.append(f"{where}: a {step_type} step must not declare config (no prompt)")
            for field in (
                "provider",
                "providers",
                "agent",
                "thought_level",
                "model",
                "workdir",
                "timeout_seconds",
                "first_token_timeout_seconds",
                "format_retries",
                "on_human_request",
                "join",
                "mode",
                "extra_inputs",
                "extra_input_titles",
            ):
                if field in step:
                    errors.set_location(
                        path=["steps", step_id, field], step_id=step_id, field=field
                    )
                    errors.append(f"{where}: a {step_type} step must not declare {field}")
            if step_type == LOOP_COUNT_DETECTOR_TYPE:
                _validate_loop_count_detector(
                    step, step_id=step_id, steps=steps, errors=errors, where=where
                )
            else:
                if not isinstance(step.get("items"), str) or not step["items"]:
                    errors.append(f"{where}: items must reference a list artifact")
                if "outputs" in step:
                    errors.append(
                        f"{where}: for_each must not declare outputs (the engine provides them)"
                    )
                if "watch" in step or "limit" in step:
                    errors.append(f"{where}: for_each must not declare watch / limit")
        elif step_type == "sub_template":
            # A sub-template step has no prompt of its own; its shape is owned
            # by the dedicated branch in the kind chain below
            pass
        elif step_type == AUTO_REPLY_TYPE:
            _validate_auto_reply(step, step_id=step_id, errors=errors, where=where)
        else:
            # config is required and non-blank
            if _is_blank(step.get("config")):
                errors.append(f"{where}: config is required and must not be blank")
        if step_type == "human":
            for field in (
                "provider",
                "providers",
                "agent",
                "thought_level",
                "model",
                "first_token_timeout_seconds",
            ):
                if field in step:
                    errors.set_location(
                        path=["steps", step_id, field], step_id=step_id, field=field
                    )
                    errors.append(f"{where}: a human step must not declare {field}")
            if "timeout_seconds" in step:
                errors.set_location(
                    path=["steps", step_id, "timeout_seconds"],
                    step_id=step_id,
                    field="timeout_seconds",
                )
                errors.append(f"{where}: a human step must not declare timeout_seconds")
            errors.set_location(
                path=["steps", step_id, "outputs"], step_id=step_id, field="outputs"
            )
            outputs = step.get("outputs")
            if outputs is not None:
                if not isinstance(outputs, list):
                    errors.append(f"{where}: outputs of a human step must be a list")
                else:
                    enum_output_count = sum(
                        1
                        for human_entry in outputs
                        if isinstance(human_entry, dict)
                        and isinstance(human_entry.get("format"), dict)
                        and human_entry["format"].get("type") == "enum"
                    )
                    if enum_output_count > 1:
                        errors.append(
                            f"{where}: a human step must not declare more than one enum output"
                        )
                    for human_entry in outputs:
                        if not isinstance(human_entry, dict):
                            errors.append(
                                f"{where}: every item of a human step's outputs must be an object"
                            )
                            continue
                        fmt = human_entry.get("format")
                        if not (isinstance(fmt, dict) and fmt.get("type") == "enum"):
                            errors.append(
                                f"{where}: entries of a human step's outputs must be enum type"
                                " only (validates the submit choice; the raw text lives in the"
                                " built-in entry)"
                            )
                        if "via" in human_entry:
                            errors.append(
                                f"{where}: entries of a human step's outputs must not declare via"
                            )
            default_value = step.get("default_value")
            if default_value is not None:
                enum_values: list[str] = []
                for human_output_entry in outputs if isinstance(outputs, list) else []:
                    if not isinstance(human_output_entry, dict):
                        continue
                    fmt = human_output_entry.get("format")
                    if isinstance(fmt, dict) and fmt.get("type") == "enum":
                        values = fmt.get("values")
                        if isinstance(values, list):
                            enum_values.extend(value for value in values if isinstance(value, str))
                if not isinstance(default_value, str) or default_value not in enum_values:
                    errors.append(f"{where}: default_value must be one of the human enum's values")
            input_prompts = step.get("input_prompts")
            if "input_prompts" in step and ("input_values" in step or "input_config" in step):
                errors.set_location(
                    path=["steps", step_id, "input_prompts"],
                    step_id=step_id,
                    field="input_prompts",
                )
                errors.append(
                    f"{where}: input_prompts cannot be combined with input_values or input_config"
                )
            if "input_prompts" in step:
                if not isinstance(input_prompts, dict) or not input_prompts:
                    errors.append(
                        f"{where}: input_prompts must be a non-empty object mapping enum values"
                        " to follow-up prompts"
                    )
                elif any(
                    not isinstance(value, str) or not value.strip()
                    for value in input_prompts.values()
                ):
                    errors.append(f"{where}: every input_prompts value must be a non-blank string")
                elif any(not isinstance(key, str) or not key for key in input_prompts):
                    errors.append(f"{where}: every input_prompts key must be a non-empty string")
                else:
                    enum_entry = first_enum_entry(step)
                    if enum_entry is None:
                        errors.append(
                            f"{where}: input_prompts requires an enum output entry"
                            " (the step declares none; a free-text-only step has no choices"
                            " to mark)"
                        )
                    else:
                        enum_domain = [
                            str(v) for v in enum_entry["format"]["values"] if isinstance(v, str)
                        ]
                        unknown = [value for value in input_prompts if value not in enum_domain]
                        if unknown:
                            errors.append(
                                f"{where}: every key of input_prompts must be one of the first"
                                f" enum output entry's values; unexpected values: {unknown}"
                            )
                        if isinstance(default_value, str) and default_value in input_prompts:
                            errors.append(
                                f"{where}: default_value must not be one of input_prompts"
                                " (the auto-choose path cannot supply the follow-up text;"
                                " pick a plain-choice value as the default)"
                            )
            elif "input_values" in step or "input_config" in step:
                errors.append(
                    f"{where}: input_values and input_config are no longer accepted;"
                    " use input_prompts"
                )
        elif step_type == "sub_template":
            # ---- the sub-template step: one saved template called as a step ----
            # The child final reply is the call executor output. Normal output
            # formatting follows; only executor-specific settings are forbidden.
            if "template" in step:
                errors.append(
                    f"{where}: the embedded template copy is written when a task is accepted;"
                    " declare template_ref (the stored template keeps only the name)"
                )
            for field in (
                "config",
                "provider",
                "providers",
                "agent",
                "thought_level",
                "model",
                "workdir",
                "timeout_seconds",
                "first_token_timeout_seconds",
                "on_human_request",
                "conversation_scope",
                "items",
                "watch",
                "limit",
                "default_value",
                "input_prompts",
                "input_values",
                "input_config",
            ):
                if field in step:
                    errors.set_location(
                        path=["steps", step_id, field], step_id=step_id, field=field
                    )
                    errors.append(f"{where}: a sub_template step must not declare {field}")
            join = step.get("join")
            if join is not None and join not in JOIN_VALUES:
                errors.append(f"{where}: join must be one of {'/'.join(JOIN_VALUES)}, got {join!r}")
            step_mode = step.get("mode")
            if step_mode is not None and step_mode not in MODE_VALUES:
                errors.append(
                    f"{where}: mode must be one of {'/'.join(MODE_VALUES)}, got {step_mode!r}"
                )
            template_ref = step.get("template_ref")
            if not isinstance(template_ref, str) or not template_ref:
                errors.append(f"{where}: template_ref is required (the name of a saved template)")
                template_ref = None
            inputs_map = step.get("inputs")
            inputs_invalid = inputs_map is not None and (
                not isinstance(inputs_map, dict)
                or not inputs_map
                or any(not isinstance(key, str) or key == "" for key in inputs_map)
                or any(not isinstance(value, str) or value == "" for value in inputs_map.values())
            )
            if inputs_invalid:
                errors.append(
                    f"{where}: inputs must be a non-empty object mapping the referenced"
                    " template's input names to this template's artifact keys"
                )
                inputs_map = None
            if template_ref is not None:
                sub_refs.append((step_id, template_ref, inputs_map, where))
            if inputs_map is not None:
                # The mapped source keys are reads of this template's pool (the
                # existence check runs with the other key readers below)
                for source_key in inputs_map.values():
                    readers.setdefault(source_key, []).append(step_id)
        elif step_type == "agent":
            if step.get("providers") is not None:
                # New format: the ordered candidate list replaces the four single
                # fields on this step (they must all stay unset together).
                _validate_provider_candidates(step, errors=errors, where=where)
                for field in ("provider", "agent", "thought_level", "model"):
                    if step.get(field) is not None:
                        errors.append(
                            f"{where}: providers and {field} are mutually exclusive"
                            " (declare either a providers list or the four single fields,"
                            " not both)"
                        )
            else:
                # Old single-candidate format. The agent step provider is required
                # (write time is the only validation point, Issue #201): publishing
                # and the engine no longer fall back to the session default for step
                # providers.
                if not isinstance(step.get("provider"), str) or step.get("provider") == "":
                    errors.append(
                        f"{where}: an agent step must declare a provider (non-empty string)"
                    )
            scope = step.get("conversation_scope", "step")
            if scope not in ("step", "item"):
                errors.append(f"{where}: conversation_scope must be one of step/item")
            if scope == "item":
                item_inputs = [
                    key
                    for key in step.get("extra_inputs") or []
                    if isinstance(key, str)
                    and key.endswith(".item")
                    and isinstance(steps.get(key[:-5]), dict)
                    and steps[key[:-5]].get("type") == FOR_EACH_TYPE
                ]
                if len(item_inputs) != 1:
                    errors.append(
                        f"{where}: a per-item new conversation needs exactly one"
                        " for_each.item input"
                    )
        elif "conversation_scope" in step:
            errors.append(f"{where}: conversation_scope only applies to agent steps")
        if step_type != "human" and "default_value" in step:
            errors.append(f"{where}: default_value only applies to human steps")
        if step_type != "human" and any(
            field in step for field in ("input_prompts", "input_values", "input_config")
        ):
            errors.append(
                f"{where}: input_prompts / input_values / input_config only apply to human steps"
            )
        # Form checks of the remaining optional fields (agent / human steps)
        if step_type in ("agent", "human"):
            if step.get("agent") is not None and not isinstance(step.get("agent"), str):
                errors.append(f"{where}: agent must be a string or null")
            if step.get("workdir") is not None and not isinstance(step.get("workdir"), str):
                errors.append(f"{where}: workdir must be a string or null")
            if step.get("thought_level") is not None and not isinstance(
                step.get("thought_level"), str
            ):
                errors.append(f"{where}: thought_level must be a string or null")
            if step.get("model") is not None and not isinstance(step.get("model"), str):
                errors.append(f"{where}: model must be a string or null")
            join = step.get("join")
            if join is not None and join not in JOIN_VALUES:
                errors.append(f"{where}: join must be one of {'/'.join(JOIN_VALUES)}, got {join!r}")
            step_mode = step.get("mode")
            if step_mode is not None and step_mode not in MODE_VALUES:
                errors.append(
                    f"{where}: mode must be one of {'/'.join(MODE_VALUES)}, got {step_mode!r}"
                )
            human_mode = step.get("on_human_request")
            if human_mode is not None:
                if step_type == "human":
                    errors.append(f"{where}: a human step must not declare on_human_request")
                elif human_mode not in SUPPORTED_ON_HUMAN_REQUEST_MODES:
                    errors.append(
                        f"{where}: on_human_request must be one of"
                        f" {' / '.join(SUPPORTED_ON_HUMAN_REQUEST_MODES)}, got {human_mode!r}"
                    )
            timeout = step.get("timeout_seconds")
            if timeout is not None and (
                not isinstance(timeout, (int, float))
                or isinstance(timeout, bool)
                or not math.isfinite(timeout)
                or timeout <= 0
            ):
                errors.append(f"{where}: timeout_seconds must be a positive finite number or null")
            # 首 token 超时覆盖（Issue #278）：只属于 agent 步骤（human 步骤
            # 无 provider，detector / for_each / sub_template 同理，在各自分支
            # 禁止）；缺省值由运行时按剩余候选取 180 / 600 秒
            if step_type == "agent":
                first_token = step.get("first_token_timeout_seconds")
                if first_token is not None and (
                    not isinstance(first_token, (int, float))
                    or isinstance(first_token, bool)
                    or not math.isfinite(first_token)
                    or first_token <= 0
                ):
                    errors.append(
                        f"{where}: first_token_timeout_seconds must be a positive"
                        " finite number or null"
                    )
        if step_type in ("agent", "human", "sub_template"):
            retries = step.get("format_retries")
            if retries is not None and (
                not isinstance(retries, int) or isinstance(retries, bool) or retries < 0
            ):
                errors.append(f"{where}: format_retries must be a non-negative integer")
        # Output entries
        errors.set_location(path=["steps", step_id, "outputs"], step_id=step_id, field="outputs")
        outputs = step.get("outputs")
        if outputs is not None:
            if not isinstance(outputs, list):
                errors.append(f"{where}: outputs must be a list")
            else:
                for output_entry in outputs:
                    key = _validate_output_entry(output_entry, errors, where)
                    if key is None or not isinstance(output_entry, dict):
                        continue
                    if key in artifact_owner:
                        errors.append(
                            f"{where}: outputs.name {key!r} duplicates step"
                            f" {artifact_owner[key]} (entry names must be unique within the"
                            " template)"
                        )
                    else:
                        artifact_owner[key] = step_id
                    artifact_writers.setdefault(key, []).append(step_id)
        # extra_inputs read declarations
        errors.set_location(
            path=["steps", step_id, "extra_inputs"], step_id=step_id, field="extra_inputs"
        )
        extra_inputs = step.get("extra_inputs")
        valid_extra_input_keys: set[str] = set()
        if extra_inputs is not None:
            if not isinstance(extra_inputs, list) or any(
                not isinstance(k, str) or k == "" for k in extra_inputs
            ):
                errors.append(f"{where}: extra_inputs must be a list of non-empty strings")
            else:
                if len(set(extra_inputs)) != len(extra_inputs):
                    errors.append(f"{where}: extra_inputs must not contain duplicates")
                valid_extra_input_keys = set(extra_inputs)
                for key in extra_inputs:
                    readers.setdefault(key, []).append(step_id)
        if "extra_input_titles" in step:
            extra_input_titles = step["extra_input_titles"]
            errors.set_location(
                path=["steps", step_id, "extra_input_titles"],
                step_id=step_id,
                field="extra_input_titles",
            )
            if not isinstance(extra_input_titles, dict):
                errors.append(f"{where}: extra_input_titles must be an object")
            else:
                for key, title in extra_input_titles.items():
                    errors.set_location(
                        path=["steps", step_id, "extra_input_titles", str(key)],
                        step_id=step_id,
                        field="extra_input_titles",
                    )
                    if not isinstance(key, str) or key not in valid_extra_input_keys:
                        errors.append(
                            f"{where}: prompt title key {key!r} must be declared in extra_inputs"
                        )
                    if not _is_valid_prompt_title(title):
                        errors.append("Prompt title must be a non-empty single line.")

    errors.set_location(path=[])

    # The built-in entries: every declared step writes <step_id>.step_response
    # (the executor's output text; a detector's expression result too) and a
    # detector additionally writes <step_id>.loop (the hidden bool conversion)
    for step_id, step in steps.items():
        if not isinstance(step_id, str):
            continue
        artifact_writers.setdefault(f"{step_id}{BUILTIN_RESPONSE_KEY_SUFFIX}", []).append(step_id)
        if isinstance(step, dict) and step.get("type") == LOOP_COUNT_DETECTOR_TYPE:
            artifact_writers.setdefault(f"{step_id}{DETECTOR_LOOP_KEY}", []).append(step_id)
        if isinstance(step, dict) and step.get("type") == AUTO_REPLY_TYPE:
            # the engine-written boolean the step routes on; reserved per
            # instance — only this exact <step_id>.auto_reply key conflicts;
            # the error marks the outputs field that declared the colliding name
            artifact_key = f"{step_id}{AUTO_REPLY_KEY}"
            owner = artifact_owner.get(artifact_key)
            if owner is not None:
                errors.set_location(
                    path=["steps", owner, "outputs"], step_id=owner, field="outputs"
                )
                errors.append(
                    f"step {step_id}: the built-in artifact {artifact_key!r} collides with a"
                    " declared outputs name"
                )
            artifact_writers.setdefault(artifact_key, []).append(step_id)
        if isinstance(step, dict) and step.get("type") == FOR_EACH_TYPE:
            snapshot_key = f"{step_id}.snapshot"
            if snapshot_key in artifact_owner:
                errors.append(
                    f"step {step_id}: the internal artifact {snapshot_key!r} collides with a"
                    " declared outputs name"
                )
            for output_name in FOR_EACH_ENTRIES:
                output_key = f"{step_id}.{output_name}"
                if output_key in artifact_owner:
                    errors.append(
                        f"step {step_id}: the built-in artifact {output_key!r} collides with a"
                        " declared outputs name"
                    )
                artifact_writers.setdefault(output_key, []).append(step_id)

    # Declared inputs are written by the caller (at call time) or the publish
    # entry (a direct run provides no values, the names simply stay missing),
    # so they count as writers for the read-existence checks; a name that a
    # step also writes as an output would shadow the input value, so it is a
    # collision error
    for input_name in sorted(template_input_names):
        if input_name in artifact_owner:
            errors.append(
                f"the declared input {input_name!r} collides with the outputs name declared"
                f" by step {artifact_owner[input_name]}"
            )
        else:
            artifact_writers.setdefault(input_name, []).append("template inputs")

    for step_id, step in steps.items():
        if not isinstance(step, dict) or step.get("type") != FOR_EACH_TYPE:
            continue
        source = step.get("items")
        declarations = [
            output
            for writer in steps.values()
            if isinstance(writer, dict)
            for output in writer.get("outputs") or []
            if isinstance(output, dict) and output.get("name") == source
        ]
        if len(declarations) != 1 or (declarations[0].get("format") or {}).get("type") != "list":
            errors.append(f"step {step_id}: items must reference exactly one list artifact")
        else:
            readers.setdefault(source, []).append(step_id)
            if declarations[0].get("update_mode", "overwrite") != "overwrite":
                errors.append(f"step {step_id}: the list artifact of items must use overwrite")

    # ---- routing tables ----
    tables_by_step: dict[str, list[dict[str, Any]]] = {}
    fanout_steps: list[str] = []
    for step_id, step in steps.items():
        if not isinstance(step, dict):
            continue
        errors.set_location(path=["steps", step_id, "routing"], step_id=step_id, field="routing")
        table = step_routing_table(step_id, step)
        if table is None:
            if "routing" in step:
                _validate_routing_table(
                    step.get("routing"),
                    step_id=step_id,
                    signals=step_signal_map(step),
                    steps=steps,
                    errors=errors,
                    where=f"step {step_id} routing",
                )
            continue
        _validate_routing_table(
            table["rules"],
            step_id=step_id,
            signals=step_signal_map(step),
            steps=steps,
            errors=errors,
            where=table["where"],
        )
        if step.get("type") == FOR_EACH_TYPE:
            branches = table["rules"]
            values: dict[bool, Any] = {}
            for rule in branches:
                if not isinstance(rule, dict):
                    continue
                when = rule.get("when")
                if (
                    isinstance(when, list)
                    and len(when) == 1
                    and isinstance(when[0], dict)
                    and when[0].get("output") == "has_item"
                    and when[0].get("op") == "match"
                    and type(when[0].get("value")) is bool
                ):
                    values[when[0]["value"]] = rule.get("to")
            if len(branches) != 2 or set(values) != {True, False}:
                errors.append(
                    f"step {step_id}: routing must handle has_item=true and has_item=false"
                    " separately"
                )
            elif (
                not isinstance(values[True], str)
                or values[True] == END_LITERAL
                or not isinstance(values[False], str)
            ):
                errors.append(
                    f"step {step_id}: with items, route to the processing step; without items,"
                    ' route to "end" or a later step'
                )
        if step.get("type") == AUTO_REPLY_TYPE:
            _validate_auto_reply_routing(
                table["rules"], step_id=step_id, errors=errors, where=table["where"]
            )
        if any(is_fanout_branch(b) for b in table["rules"] if isinstance(b, dict)):
            fanout_steps.append(step_id)
        tables_by_step[step_id] = [table]
    for step_id, step in steps.items():
        if (
            isinstance(step, dict)
            and step.get("type") == FOR_EACH_TYPE
            and not tables_by_step.get(step_id)
        ):
            errors.append(f"step {step_id}: for_each must declare routing")
        if (
            isinstance(step, dict)
            and step.get("type") == AUTO_REPLY_TYPE
            and not tables_by_step.get(step_id)
        ):
            errors.set_location(
                path=["steps", step_id, "routing"], step_id=step_id, field="routing"
            )
            errors.append(f"step {step_id}: auto_reply must declare routing")

    if fanout_steps and body.get("final_response") is None:
        errors.append(
            "the template has to-list / continue rules (fan-out); final_response must be"
            " declared explicitly (with multiple branches the reply value has no default)"
        )

    # Same-wave sibling read rejection: within the single table, the rules
    # chained by continue from one start form a co-hit window (the first hit
    # without continue stops the evaluation, so rules of different windows
    # never co-hit); the otherwise rule ends every window.
    sibling_reads: set[tuple[str, str, str]] = set()
    for _from_id, tables in tables_by_step.items():
        branches = [b for b in tables[0]["rules"] if isinstance(b, dict)]
        windows: list[set[str]] = []
        for start in range(len(branches)):
            index = start
            window: set[str] = set()
            while index < len(branches):
                branch = branches[index]
                if branch.get("when") == DEFAULT_BRANCH_WHEN:
                    break
                window.update(branch_step_targets(branch))
                if not branch.get("continue"):
                    break
                index += 1
            if len(window) > 1:
                windows.append(window)
        for window in windows:
            for reader_id in window:
                reader_step = steps.get(reader_id) or {}
                for key in reader_step.get("extra_inputs") or []:
                    for writer_id in artifact_writers.get(key, []):
                        if writer_id != reader_id and writer_id in window:
                            sibling_reads.add((reader_id, writer_id, key))
    for reader_id, writer_id, key in sorted(sibling_reads):
        errors.append(
            f"step {reader_id}: targets of the same fan-out round must not read each other"
            f" via extra_inputs ({reader_id} reads the key {key!r} written by the same-round"
            f" target {writer_id}); use a join step that reads them after arrival when a"
            " sibling result is needed"
        )

    # ---- graph checks: entry exists, a terminal path is reachable, keys, final_response ----
    errors.set_location(path=["entry"], field="entry")
    if not isinstance(entry, str) or not STEP_ID_PATTERN.match(entry):
        errors.append("entry must be a step name matching the step name pattern")
    elif entry not in steps:
        errors.append(f"entry references an undeclared step: {entry!r}")
    else:
        reachable = _reachable_steps(entry, _table_edges(tables_by_step))
        terminal_reachable = any(
            step_id in reachable
            and (
                not tables_by_step.get(step_id)
                or any(
                    isinstance(rule, dict) and rule.get("to") == END_LITERAL
                    for table in tables_by_step.get(step_id, [])
                    for rule in table["rules"]
                )
            )
            for step_id in steps
        )
        if not terminal_reachable:
            errors.append(
                'no terminal path is reachable from entry (a terminal step / a to:"end" rule)'
            )
        join_steps = {
            step_id
            for step_id, step in steps.items()
            if isinstance(step, dict) and step.get("join") is not None
        }
        if join_steps:
            sources: dict[str, set[str]] = {}
            for from_id, targets in _table_edges(tables_by_step).items():
                if from_id in reachable:
                    for target in targets:
                        sources.setdefault(target, set()).add(from_id)
            for step_id in sorted(join_steps):
                if step_id == entry:
                    errors.append(f"step {step_id}: the entry step must not declare join")
                    continue
                count = len(sources.get(step_id, ()))
                if count < 2:
                    errors.append(
                        f"step {step_id}: the possible source count (only entry-reachable"
                        f" from steps) is {count}; declaring join is meaningless"
                    )
        _check_key_writers(writers=artifact_writers, readers=readers, errors=errors)
        if body.get("final_response") is not None:
            errors.set_location(path=["final_response"], field="final_response")
            _check_final_response(
                body["final_response"],
                entry=entry,
                steps=steps,
                tables_by_step=tables_by_step,
                writers=artifact_writers,
                errors=errors,
            )

    # ---- sub-template reference checks (need the referenced bodies) ----
    # Function-level import: the subtemplate module imports this module's
    # constants, and a top-level import would form a cycle
    from podium.conductor.subtemplate import (
        declared_input_names,
        expansion_totals,
        find_reference_cycle,
    )

    if sub_refs and ref_loader is not None:
        for sub_step_id, ref, inputs_map, where in sub_refs:
            errors.set_location(
                path=["steps", sub_step_id, "template_ref"],
                step_id=sub_step_id,
                field="template_ref",
                reference_path=[name, ref] if isinstance(name, str) else [ref],
            )
            child = ref_loader(ref) if ref else None
            if child is None:
                errors.append(f"{where}: the referenced template {ref!r} does not exist")
                continue
            expected = declared_input_names(child)
            provided = set(inputs_map or {})
            errors.set_location(
                path=["steps", sub_step_id, "inputs"],
                step_id=sub_step_id,
                field="inputs",
                reference_path=[name, ref] if isinstance(name, str) else [ref],
            )
            missing = sorted(expected - provided)
            unexpected = sorted(provided - expected)
            if missing:
                errors.append(
                    f"{where}: the inputs mapping does not provide {', '.join(missing)}"
                    f" (declared by the referenced template {ref!r})"
                )
            if unexpected:
                errors.append(
                    f"{where}: the inputs mapping provides {', '.join(unexpected)}, which the"
                    f" referenced template {ref!r} does not declare"
                )
        if isinstance(name, str) and name:
            cycle = find_reference_cycle(body, name, ref_loader)
            if cycle is not None:
                errors.set_location(path=[], reference_path=cycle)
                errors.append("the sub-template references form a cycle: " + " -> ".join(cycle))
        expansion_totals(body, ref_loader)

    # ---- template-level optional fields ----
    errors.set_location(path=["timeout_seconds"], field="timeout_seconds")
    timeout = body.get("timeout_seconds")
    if timeout is not None and (
        not isinstance(timeout, (int, float))
        or isinstance(timeout, bool)
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        errors.append("timeout_seconds must be a positive finite number or null")
    errors.set_location(path=["max_parallel"], field="max_parallel")
    parallel_limit = body.get("max_parallel")
    if parallel_limit is not None and (
        not isinstance(parallel_limit, int)
        or isinstance(parallel_limit, bool)
        or parallel_limit < 1
    ):
        errors.append("max_parallel must be a positive integer")
    errors.set_location(path=["on_abnormal_exit"], field="on_abnormal_exit")
    exit_mode = body.get("on_abnormal_exit")
    if exit_mode is not None and exit_mode not in SUPPORTED_ON_ABNORMAL_EXIT_MODES:
        errors.append(
            f"on_abnormal_exit must be one of"
            f" {' / '.join(SUPPORTED_ON_ABNORMAL_EXIT_MODES)}, got {exit_mode!r}"
        )
    # parallel + resume is allowed since Task #235: an interrupted wave continues
    # ALL its broken branches (the plan carries them as extra starts)
    errors.set_location(path=["max_resume_depth"], field="max_resume_depth")
    depth = body.get("max_resume_depth")
    if depth is not None and (not isinstance(depth, int) or isinstance(depth, bool) or depth < 1):
        errors.append("max_resume_depth must be a positive integer")
    errors.set_location(path=["formatter"], field="formatter")
    formatter = body.get("formatter")
    if formatter is not None:
        if not isinstance(formatter, dict):
            errors.append("formatter must be an object")
        else:
            unknown = set(formatter) - {"provider", "agent"}
            if unknown:
                errors.append(
                    f"formatter only allows the provider / agent keys; unexpected keys:"
                    f" {sorted(unknown)}"
                )
            if (
                not isinstance(formatter.get("provider"), str)
                or formatter.get("provider", "") == ""
            ):
                errors.append("formatter.provider must be a non-empty string")
            if formatter.get("agent") is not None and not isinstance(formatter.get("agent"), str):
                errors.append("formatter.agent must be a string or null")

    if errors:
        raise TemplateInvalid(list(errors), errors.issues)


def validate_template_report(
    body: Any,
    *,
    agent_ids_by_provider: dict[str, list[str]] | None = None,
    ref_loader: Any = None,
    allowed_original_requirement_declarations: frozenset[str] | None = None,
) -> tuple[list[str], list[str]]:
    """The validation report of the API layer: (errors, warnings) — errors do not raise."""
    errors, warnings, _ = validate_template_issue_report(
        body,
        agent_ids_by_provider=agent_ids_by_provider,
        ref_loader=ref_loader,
        allowed_original_requirement_declarations=allowed_original_requirement_declarations,
    )
    return errors, warnings


def validate_template_issue_report(
    body: Any,
    *,
    agent_ids_by_provider: dict[str, list[str]] | None = None,
    ref_loader: Any = None,
    allowed_original_requirement_declarations: frozenset[str] | None = None,
) -> tuple[list[str], list[str], list[dict[str, Any]]]:
    """Return errors, warnings, and issues emitted directly by the validation rules."""
    try:
        validate_template(
            body,
            agent_ids_by_provider=agent_ids_by_provider,
            ref_loader=ref_loader,
            allowed_original_requirement_declarations=allowed_original_requirement_declarations,
        )
    except TemplateInvalid as exc:
        return exc.errors, [], exc.issues
    computed = compute_warnings(body)
    unknown = template_unknown_field_warnings(body)
    agent = template_agent_warnings(body, agent_ids_by_provider or {})
    issues = list(computed.issues) if isinstance(computed, ValidationMessages) else []
    if not issues:
        issues.extend(
            {
                "severity": "warning",
                "code": "template_warning",
                "message": message,
                "path": [],
            }
            for message in computed
        )
    if isinstance(unknown, ValidationMessages):
        issues.extend(unknown.issues)
    else:
        issues.extend(
            {
                "severity": "warning",
                "code": "template_warning",
                "message": message,
                "path": [],
            }
            for message in unknown
        )
    if isinstance(agent, ValidationMessages):
        issues.extend(agent.issues)
    else:
        issues.extend(
            {
                "severity": "warning",
                "code": "template_warning",
                "message": message,
                "path": [],
            }
            for message in agent
        )
    return [], computed + list(unknown) + agent, issues


def template_unknown_field_warnings(body: dict[str, Any]) -> list[str]:
    """Report open-object extension fields while preserving their values."""
    warnings = ValidationMessages("warning")
    top_fields = {
        "name",
        "entry",
        "steps",
        "inputs",
        "timeout_seconds",
        "max_parallel",
        "on_abnormal_exit",
        "max_resume_depth",
        "formatter",
        "final_response",
    }
    step_fields = {
        "type",
        "provider",
        "providers",
        "agent",
        "thought_level",
        "model",
        "workdir",
        "timeout_seconds",
        "config",
        "outputs",
        "routing",
        "step_response",
        "format_retries",
        "on_human_request",
        "join",
        "mode",
        "extra_inputs",
        "extra_input_titles",
        "conversation_scope",
        "default_value",
        "input_prompts",
        "template_ref",
        "inputs",
        "items",
        "watch",
        "limit",
        "max_reply_count",
        "auto_reply_content",
    }
    output_fields = {"name", "format", "update_mode", "consume", "via", "routing"}
    format_fields = {
        "type",
        "values",
        "min",
        "max",
        "max_length",
        "items",
        "fields",
        "instruction",
    }
    for field in sorted(set(body) - top_fields):
        warnings.set_location(path=[field], field=field)
        warnings.append(f"unknown field {field!r} is preserved")
    steps = body.get("steps")
    if not isinstance(steps, dict):
        return warnings
    for step_id, step in steps.items():
        if not isinstance(step, dict):
            continue
        for field in sorted(set(step) - step_fields):
            warnings.set_location(path=["steps", step_id, field], step_id=str(step_id), field=field)
            warnings.append(f"step {step_id}: unknown field {field!r} is preserved")
        for index, output in enumerate(step.get("outputs") or []):
            if not isinstance(output, dict):
                continue
            for field in sorted(set(output) - output_fields):
                warnings.set_location(
                    path=["steps", step_id, "outputs", index, field],
                    step_id=str(step_id),
                    field="outputs",
                )
                warnings.append(
                    f"step {step_id}: outputs[{index}] unknown field {field!r} is preserved"
                )
            format_spec = output.get("format")
            if not isinstance(format_spec, dict):
                continue
            for field in sorted(set(format_spec) - format_fields):
                warnings.set_location(
                    path=["steps", step_id, "outputs", index, "format", field],
                    step_id=str(step_id),
                    field="outputs",
                )
                warnings.append(
                    f"step {step_id}: outputs[{index}].format unknown field {field!r} is preserved"
                )
    return warnings


def template_agent_warnings(body: dict, agent_ids_by_provider: dict[str, list[str]]) -> list[str]:
    """Describe unavailable agents in an already validated template.

    Example: template_agent_warnings(body, {"codex": ["default"]})
    """
    warnings = ValidationMessages("warning")
    if agent_ids_by_provider:
        for step_id, step in body["steps"].items():
            if step.get("type", "agent") != "agent":
                continue
            warnings.set_location(path=["steps", step_id, "agent"], step_id=step_id, field="agent")
            for candidate in step_provider_candidates(step):
                _warn_agent(candidate, agent_ids_by_provider, f"step {step_id}", warnings)
        if body.get("formatter"):
            warnings.set_location(path=["formatter", "agent"], field="formatter")
            _warn_agent(body["formatter"], agent_ids_by_provider, "formatter", warnings)
    return warnings


def _warn_agent(
    candidate: dict, metadata: dict[str, list[str]], where: str, warnings: list[str]
) -> None:
    available = metadata.get(candidate.get("provider")) or []
    agent = candidate.get("agent")
    if agent and available and agent not in available:
        warnings.append(
            f"{where}: agent {agent!r} is not an available agent of provider {candidate['provider']} (available: {', '.join(available)})"
        )


def template_error_locations(
    body: Any, errors: list[str], *, severity: str = "error"
) -> list[dict[str, Any]]:
    """Build unlocated compatibility issues without interpreting message text."""
    if isinstance(errors, ValidationMessages):
        return list(errors.issues)
    return [
        {
            "severity": severity,
            "code": "template_warning" if severity == "warning" else "template_invalid",
            "message": message,
            "path": [],
        }
        for message in errors
    ]
