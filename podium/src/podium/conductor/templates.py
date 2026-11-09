"""Orchestration template data model and static validation (design doc §4.5 / §8.1 / §8.2).

A template is a declarative workflow definition: steps + transition rules +
artifact declarations. This module is responsible for:
- template structure validation (validate_template): raises TemplateInvalid
  with all rule violations (for the API to turn into 400 template_invalid);
- graph checks for read/write keys: existence and "must-pass" path checks
  for extra_inputs, and the "success-class terminal path unreachable" check
  for final_response artifact references;
- version management belongs to the storage layer (the templates table with
  an auto-incrementing version); this module does not handle persistence.

Usage examples:
    try:
        validate_template(body)
    except TemplateInvalid as exc:
        print(exc.errors)  # all violation descriptions
"""

from __future__ import annotations

import re
from typing import Any

from podium.conductor.human_request import (
    SUPPORTED_ON_HUMAN_REQUEST_MODES,
)
from podium.conductor.resume import (
    MAX_RESUME_DEPTH_RANGE,
    ON_ABNORMAL_EXIT_RESUME,
    SUPPORTED_ON_ABNORMAL_EXIT_MODES,
)

# ---- naming and size limits (§8.2) ----

STEP_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
# Reserved step names: main / _main are reserved conversation slot names, failed is the failed-termination reserved word
RESERVED_STEP_IDS = frozenset({"main", "_main", "failed"})
# The __formatter suffix is reserved for the slot naming of formatter executions (<step_id>__formatter)
FORMATTER_SLOT_SUFFIX = "__formatter"
MAX_STEPS = 16
MAX_TRANSITIONS = 64
MAX_LOOPS_RANGE = (1, 10)
FORMAT_RETRIES_RANGE = (0, 2)

# ---- value domains ----

STEP_TYPES = ("agent", "human")
UPDATE_MODES = ("overwrite", "append")
# The two consume behaviors of an output entry (declared by the writer): always = readable
# long-term (default); once = consumed by one scheduling wave (the prompt read marks it)
CONSUME_ALWAYS = "always"
CONSUME_ONCE = "once"
CONSUME_MODES = (CONSUME_ALWAYS, CONSUME_ONCE)
# The reserved suffix of the auto response artifact: every completed step's final message is
# auto-written as <step_id>.response (always readable) — output entries may not take this name
AUTO_RESPONSE_SUFFIX = ".response"
FORMAT_TYPES = ("number", "boolean", "enum", "string", "list", "object")
# list items only allow the four scalar types (no list inside a list)
FORMAT_SCALAR_TYPES = ("number", "boolean", "enum", "string")
# The two processing channels of a structured output entry (origin entries carry no channel):
# formatter_job = an ordinary baton job (the agent submits the result by HTTP itself);
# llm_endpoint = podium calls the configured OpenAI-compatible endpoint directly (tool_call strong constraint)
OUTPUT_VIA_VALUES = ("formatter_job", "llm_endpoint")
JOB_TERMINAL_STATUSES = ("completed", "failed", "error", "cancelled")
# The three kinds of to values: a step id / null (successful ending) / "failed" (failed termination)
FAILED_LITERAL = "failed"
# The values of join: all (default, enter when every arrival arrives) / any (enter on any arrival,
# reserved for the layer-3 "parallel" and currently rejected by static validation to avoid a half-supported state)
JOIN_VALUES = ("all", "any")
# Step-level execution mode (an attribute of fan-out waves, T2 split): serial by default; parallel is
# reserved for the layer-3 "parallel" and currently rejected by static validation
MODE_VALUES = ("serial", "parallel")
# The condition operator system (T2 split, §4.2.1): match is the explicit spelling of a bare value
CONDITION_OPERATORS = ("match", "in", "contains", "contains_any")
# The length cap of the operand list of in / contains_any
MAX_OPERAND_ITEMS = 32
# The value range of max_parallel (T3, §4.3.1: the in-flight job cap per turn, default 3)
MAX_PARALLEL_RANGE = (1, 8)
DEFAULT_MAX_PARALLEL = 3
STRING_MAX_LENGTH_RANGE = (1, 65536)


class TemplateInvalid(Exception):
    """Template validation failure (carries all violation descriptions; the API layer turns it into 400 template_invalid)."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("；".join(errors))


def _type_name(value: Any) -> str:
    """The type name used in error messages (plain words)."""
    return type(value).__name__


def _is_blank(value: Any) -> bool:
    return not isinstance(value, str) or value.strip() == ""


def _validate_format_schema(format_spec: Any, errors: list[str], where: str) -> None:
    """The format declaration validation (§4.4.2): the five types and their constraint fields."""
    if not isinstance(format_spec, dict):
        errors.append(f"{where}: format 必须是对象，实际是 {_type_name(format_spec)}")
        return
    ftype = format_spec.get("type")
    if ftype not in FORMAT_TYPES:
        errors.append(f"{where}: format.type 只允许 {'/'.join(FORMAT_TYPES)}，实际是 {ftype!r}")
        return
    if ftype == "enum":
        values = format_spec.get("values")
        if not isinstance(values, list) or not values:
            errors.append(f"{where}: enum.values 必须是非空列表")
        elif any(not isinstance(v, str) for v in values):
            errors.append(f"{where}: enum.values 的每一项都必须是字符串")
        elif len(set(values)) != len(values):
            errors.append(f"{where}: enum.values 不允许重复")
    elif ftype == "object":
        fields = format_spec.get("fields")
        if not isinstance(fields, list) or not fields:
            errors.append(f"{where}: object.fields 必须是非空列表")
        elif any(not isinstance(f, str) or f == "" for f in fields):
            errors.append(f"{where}: object.fields 的每一项都必须是非空字符串")
    elif ftype == "number":
        vmin = format_spec.get("min")
        vmax = format_spec.get("max")
        if vmin is not None and not isinstance(vmin, (int, float)):
            errors.append(f"{where}: number.min 必须是数字")
        if vmax is not None and not isinstance(vmax, (int, float)):
            errors.append(f"{where}: number.max 必须是数字")
        if isinstance(vmin, (int, float)) and isinstance(vmax, (int, float)) and vmin > vmax:
            errors.append(f"{where}: number.min 不允许大于 number.max")
    elif ftype == "string":
        max_length = format_spec.get("max_length")
        low, high = STRING_MAX_LENGTH_RANGE
        if max_length is not None and (
            not isinstance(max_length, int) or isinstance(max_length, bool)
        ):
            errors.append(f"{where}: string.max_length 必须是整数")
        elif max_length is not None and not low <= max_length <= high:
            errors.append(f"{where}: string.max_length 必须在 [{low}, {high}] 内")
    elif ftype == "list":
        items = format_spec.get("items")
        if not isinstance(items, dict):
            errors.append(f"{where}: list.items 必填（描述元素类型的对象）")
        else:
            items_type = items.get("type")
            if items_type not in FORMAT_SCALAR_TYPES:
                errors.append(
                    f"{where}: list.items.type 只允许 {'/'.join(FORMAT_SCALAR_TYPES)}"
                    "（不允许嵌套 list），实际是 {items_type!r}".format(items_type=items_type)
                )
        low = format_spec.get("min_items")
        high = format_spec.get("max_items")
        for label, value in (("min_items", low), ("max_items", high)):
            if value is not None and (not isinstance(value, int) or isinstance(value, bool)):
                errors.append(f"{where}: list.{label} 必须是整数")
        if isinstance(low, int) and isinstance(high, int) and low > high:
            errors.append(f"{where}: list.min_items 不允许大于 list.max_items")
    instruction = format_spec.get("instruction")
    if instruction is not None and not isinstance(instruction, str):
        errors.append(f"{where}: format.instruction 必须是字符串")


def _validate_output_entry(entry: Any, errors: list[str], where: str) -> str | None:
    """The output entry validation (outputs unified model): name / format (origin or a structured declaration) / via / update_mode / consume. Returns the entry name for writer registration; returns None when the declaration is invalid."""
    if not isinstance(entry, dict):
        errors.append(f"{where}: outputs 的每一项必须是对象")
        return None
    name = entry.get("name")
    if not isinstance(name, str) or name == "":
        errors.append(f"{where}: outputs.name 必须是非空字符串")
    elif name.endswith(AUTO_RESPONSE_SUFFIX):
        errors.append(
            f"{where}: outputs.name 不允许以 {AUTO_RESPONSE_SUFFIX} 结尾"
            f"（保留给步骤完成时自动写入的回复产物）"
        )
    fmt = entry.get("format")
    if fmt is None:
        errors.append(f"{where}: outputs.format 必填（origin 或结构声明）")
    elif fmt == "origin":
        if entry.get("via") is not None:
            errors.append(f"{where}: format=origin 的条目不允许声明 via")
    elif isinstance(fmt, dict):
        _validate_format_schema(fmt, errors, where)
        via = entry.get("via")
        if via is not None and via not in OUTPUT_VIA_VALUES:
            errors.append(
                f"{where}: outputs.via 只允许 {'/'.join(OUTPUT_VIA_VALUES)}，实际是 {via!r}"
            )
    else:
        errors.append(
            f"{where}: outputs.format 只允许 origin / 结构声明对象，实际是 {_type_name(fmt)}"
        )
    update_mode = entry.get("update_mode", "overwrite")
    if update_mode not in UPDATE_MODES:
        errors.append(
            f"{where}: outputs.update_mode 只允许 {'/'.join(UPDATE_MODES)}，实际是 {update_mode!r}"
        )
    consume = entry.get("consume", CONSUME_ALWAYS)
    if consume not in CONSUME_MODES:
        errors.append(
            f"{where}: outputs.consume 只允许 {'/'.join(CONSUME_MODES)}，实际是 {consume!r}"
        )
    return name if isinstance(name, str) and name != "" else None


def _entry_enum_values(entry: dict[str, Any]) -> list[str] | None:
    """The enum value list of an enum entry (validation guarantees a non-empty string list)."""
    fmt = entry.get("format")
    if isinstance(fmt, dict) and fmt.get("type") == "enum" and isinstance(fmt.get("values"), list):
        return [str(v) for v in fmt["values"]]
    return None


def _json_field_names(fields: list[Any]) -> set[str]:
    """The field name set of an object entry (a fields item may be in the fields[] form; take the name before [])"""
    return {str(f).split("[", 1)[0] for f in fields}


def _operand_list(value: Any, *, where: str, label: str, errors: list[str]) -> list[str] | None:
    """The operand list validation of in / contains_any: non-empty, no duplicates, every item a string, ≤32."""
    if not isinstance(value, list) or not value:
        errors.append(f"{where}: {label} 的操作数必须是非空字符串列表")
        return None
    if any(not isinstance(v, str) for v in value):
        errors.append(f"{where}: {label} 的操作数每一项都必须是字符串")
        return None
    if len(set(value)) != len(value):
        errors.append(f"{where}: {label} 的操作数不允许重复")
        return None
    if len(value) > MAX_OPERAND_ITEMS:
        errors.append(f"{where}: {label} 的操作数不允许超过 {MAX_OPERAND_ITEMS} 项")
        return None
    return value


def _validate_transition_condition(
    when: Any,
    *,
    from_step: dict[str, Any],
    errors: list[str],
    where: str,
) -> None:
    """The condition validation of a single transition rule (§4.2.5 item 3).

    when takes three forms: the string "otherwise" / "always" (rule-level
    unconditional), or an object (keys are status / output.<name>; the value
    is a bare value = the match shorthand, or an operator object with exactly
    one operator key). The form-operator matching is enforced here: match / in
    are only for scalar fields, contains / contains_any are only for list
    fields, and list fields do not allow bare values.
    """
    if when in ("otherwise", "always"):
        return
    if not isinstance(when, dict):
        errors.append(
            f'{where}: when 只允许 "otherwise" / "always" 或对象'
            f"（status / output.<名> 键），实际是 {_type_name(when)}"
        )
        return
    # The condition value sources of the from step: the outputs entries (enum entries give a
    # scalar with a closed value set; object entries lift their fields to referenceable names;
    # number / boolean / string entries are plain scalars; list entries are list fields)
    enum_values: dict[str, list[str]] = {}
    object_scalar_fields: set[str] = set()
    object_list_fields: set[str] = set()
    plain_scalar_entries: set[str] = set()
    list_entries: set[str] = set()
    outputs = from_step.get("outputs")
    if outputs is not None and not isinstance(outputs, list):
        errors.append(f"{where}: from 步骤的 outputs 声明必须是列表，其条件无法校验")
        return
    for entry in outputs or []:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name")
        if not isinstance(name, str) or name == "":
            continue
        fmt = entry.get("format")
        if fmt == "origin":
            continue  # the full response text cannot be a condition value source
        if not isinstance(fmt, dict):
            continue
        ftype = fmt.get("type")
        if ftype == "enum":
            values = _entry_enum_values(entry)
            if values is not None:
                enum_values[name] = values
        elif ftype == "object":
            fields = fmt.get("fields")
            if isinstance(fields, list):
                object_scalar_fields |= _json_field_names(fields)
                object_list_fields |= {
                    str(f)[:-2] for f in fields if isinstance(f, str) and f.endswith("[]")
                }
                object_scalar_fields -= object_list_fields
        elif ftype == "list":
            list_entries.add(name)
        else:
            plain_scalar_entries.add(name)
    for key, spec in when.items():
        if not (key == "status" or key.startswith("output.")):
            errors.append(f"{where}: when 的键只允许 status / output.<名>，实际是 {key!r}")
            continue
        # Condition value form: a bare value or an operator object (exactly one operator key)
        if isinstance(spec, dict):
            if len(spec) != 1:
                errors.append(
                    f"{where}: 条件 {key!r} 的操作符对象必须恰好一个操作符键，实际是 {sorted(spec)}"
                )
                continue
            operator = next(iter(spec))
            operand = spec[operator]
            if operator not in CONDITION_OPERATORS:
                errors.append(
                    f"{where}: 条件 {key!r} 的操作符只允许 "
                    f"{'/'.join(CONDITION_OPERATORS)}，实际是 {operator!r}"
                )
                continue
        else:
            operator = "match"  # a bare value = the match shorthand
            operand = spec

        if key == "status":
            if operator in ("contains", "contains_any"):
                errors.append(f"{where}: status 只允许裸值 / match / in，实际是 {operator!r}")
                continue
            if operator == "in":
                items = _operand_list(
                    operand, where=where, label=f"条件 {key!r} 的 in", errors=errors
                )
                if items is None:
                    continue
                bad = [v for v in items if v not in JOB_TERMINAL_STATUSES]
                if bad:
                    errors.append(
                        f"{where}: status 的 in 取值只允许 "
                        f"{'/'.join(JOB_TERMINAL_STATUSES)}，实际含 {bad}"
                    )
            elif operand not in JOB_TERMINAL_STATUSES:
                errors.append(
                    f"{where}: status 条件只允许 {'/'.join(JOB_TERMINAL_STATUSES)}，"
                    f"实际是 {operand!r}"
                )
            continue

        # ---- output.<name> keys ----
        contract_name = key[len("output.") :]
        referenced_enums = enum_values.get(contract_name)
        is_list_field = contract_name in object_list_fields or contract_name in list_entries
        if (
            referenced_enums is None
            and contract_name not in object_scalar_fields
            and not is_list_field
            and contract_name not in plain_scalar_entries
        ):
            errors.append(
                f"{where}: 条件 {key!r} 引用的名字不在步骤 outputs 声明的可引用条目 / 字段内"
            )
            continue

        def _check_scalar_value(
            v: Any, label: str, *, enums: list[str] | None, cond_key: str = key
        ) -> None:
            """The value check of a scalar field (an enum member / an object scalar field / a plain scalar)."""
            if enums is not None:
                if v not in enums:
                    errors.append(
                        f"{where}: 条件 {cond_key!r} 的{label}值 {v!r} 不在契约枚举 {enums} 内"
                    )
            elif not isinstance(v, str):
                errors.append(f"{where}: 条件 {cond_key!r} 的{label}值必须是字符串")

        if is_list_field:
            # List fields: must declare a list operator explicitly; bare value / match / in are all rejected
            if operator in ("match", "in") or not isinstance(spec, dict):
                errors.append(
                    f"{where}: 条件 {key!r} 是清单字段，只允许 contains / contains_any"
                    "（裸值与 match / in 不允许用于清单字段）"
                )
                continue
            if operator == "contains":
                if not isinstance(operand, str):
                    errors.append(f"{where}: 条件 {key!r} 的 contains 值必须是字符串")
            else:  # contains_any
                _operand_list(
                    operand, where=where, label=f"条件 {key!r} 的 contains_any", errors=errors
                )
            continue

        # Scalar fields (marker values / json scalars): match / in (or a bare value)
        if operator == "contains_any":
            errors.append(
                f"{where}: 条件 {key!r} 是标量字段，只允许裸值 / match / in"
                "（contains / contains_any 只用于清单字段）"
            )
            continue
        if operator == "contains":
            errors.append(f"{where}: 条件 {key!r} 是标量字段，contains 只能用于清单字段")
            continue
        if operator == "in":
            items = _operand_list(operand, where=where, label=f"条件 {key!r} 的 in", errors=errors)
            if items is not None:
                for v in items:
                    _check_scalar_value(v, "in", enums=referenced_enums, cond_key=key)
            continue
        _check_scalar_value(operand, "", enums=referenced_enums, cond_key=key)


def _reachable_steps(entry: str, edges: dict[str, set[str]]) -> set[str]:
    """All steps reachable from entry along the transition graph (including entry itself)."""
    seen: set[str] = set()
    stack = [entry]
    while stack:
        node = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        stack.extend(edges.get(node, set()) - seen)
    return seen


def rule_to_is_list(rule: dict[str, Any]) -> bool:
    """Whether the to of a rule is in list form (fan-out is judged by syntax: an array counts, a single-element array counts too,
    a single-value string shorthand does not — §4.2.5 item 1)."""
    return isinstance(rule.get("to"), list)


def rule_step_targets(rule: dict[str, Any]) -> list[str]:
    """The step target list of a rule (excluding the null / "failed" terminal targets; validation guarantees the list form is legal, and a single-value string is normalized to a single-element list)."""
    to = rule.get("to")
    if isinstance(to, list):
        return [t for t in to if isinstance(t, str)]
    if isinstance(to, str) and to != FAILED_LITERAL:
        return [to]
    return []


def is_fanout_rule(rule: dict[str, Any]) -> bool:
    """The fan-out rule judgment (§4.2.5 items 1 / 5): to is an array (single-element counts),
    or continue is declared (the continuous evaluation would produce a multi-hit union)."""
    return rule_to_is_list(rule) or bool(rule.get("continue"))


def _pruned_edges(
    rules_by_from: dict[str, list[dict[str, Any]]], removed_steps: set[str]
) -> dict[str, set[str]]:
    """The transition graph after removing steps per the deletion semantics (the T2-upgraded reading, §4.2.5 item 6).

    A rule whose target list contains a deleted step is removed wholesale
    (targets are indivisible); a single-target rule only loses that target
    (the rule stays but produces no outgoing edge).
    """
    edges: dict[str, set[str]] = {}
    for from_id, rules in rules_by_from.items():
        for rule in rules:
            targets = rule_step_targets(rule)
            if not targets:
                continue
            if rule_to_is_list(rule):
                if any(t in removed_steps for t in targets):
                    continue  # the whole rule is removed
                edges.setdefault(from_id, set()).update(targets)
            else:
                target = targets[0]
                if target in removed_steps:
                    continue
                edges.setdefault(from_id, set()).add(target)
    return edges


def _status_covered_values(when: dict[str, Any]) -> set[str]:
    """The terminal-state set covered by the status condition of a single rule (in expands the operand list; a bare value / match takes the scalar). Same reading as the runtime condition evaluation."""
    spec = when.get("status")
    operator, operand = spec, None
    if isinstance(spec, dict) and spec:
        operator, operand = next(iter(spec.items()))
    if operator == "in" and isinstance(operand, list):
        return {str(v) for v in operand}
    if operator is None:
        return set()
    return {str(operand if operand is not None else operator)}


def compute_warnings(body: dict[str, Any]) -> list[str]:
    """The hint-level check (§4.2.5 item 7, does not block creation).

    Two scopes:
    a) fan-out 目标可达子图（专项文案，保留）：声明输出契约条件规则但没有
       otherwise / 仅有 status 条件规则且未覆盖全部四种终态——引导作者把分支
       出口收敛到四种合法出口（§4.2.1 item 6）；
    b) 全量（entry 可达范围）：有出向规则的步骤既没有 otherwise 也没有 always
       规则，条件不命中时会以 no_transition 失败；以及从 entry 不可达的步骤
       （运行期不会执行）。拿到 a) 专项文案的步骤不再重复给 b) 的通用文案，
       避免同一步骤同一条风险提示出现两次。

    Status conditions are normalized by operator form (in expands the operand
    list into the covered set, bare value / match takes the scalar), consistent
    with the runtime evaluation.
    """
    steps = body.get("steps") or {}
    transitions = body.get("transitions") or []
    if not isinstance(steps, dict) or not isinstance(transitions, list):
        return []
    entry = body.get("entry")
    rules_by_from: dict[str, list[dict[str, Any]]] = {}
    fanout_targets: set[str] = set()
    edges: dict[str, set[str]] = {}
    for rule in transitions:
        if not isinstance(rule, dict):
            continue
        from_id = rule.get("from")
        if from_id in steps:
            rules_by_from.setdefault(from_id, []).append(rule)
            # entry 可达性用的边：单步目标 / 目标列表；null 与 "failed" 不入图
            target = rule.get("to")
            if isinstance(target, str):
                if target in steps:
                    edges.setdefault(from_id, set()).add(target)
            elif isinstance(target, list):
                edges.setdefault(from_id, set()).update(
                    t for t in target if isinstance(t, str) and t in steps
                )
        if is_fanout_rule(rule):
            fanout_targets.update(t for t in rule_step_targets(rule) if t in steps)
    warnings: list[str] = []
    specific_warned: set[str] = set()
    # ---- a) fan-out 子图的专项出口提示（原有口径保留）----
    if fanout_targets:
        fan_edges = _pruned_edges(rules_by_from, set())
        subgraph: set[str] = set()
        for start in fanout_targets:
            subgraph |= _reachable_steps(start, fan_edges)
        for step_id in sorted(subgraph & set(steps)):
            rules = rules_by_from.get(step_id, [])
            if not rules:
                continue
            has_otherwise = any(r.get("when") == "otherwise" for r in rules)
            if has_otherwise:
                continue
            has_output_condition = any(
                isinstance(r.get("when"), dict) and any(k.startswith("output.") for k in r["when"])
                for r in rules
            )
            if has_output_condition:
                warnings.append(
                    f"步骤 {step_id}: 声明了输出契约条件规则但没有 otherwise 规则，"
                    "条件不命中时该分支会以 no_transition 失败（整轮失败）"
                )
                specific_warned.add(step_id)
                continue
            covered: set[str] = set()
            for rule in rules:
                when = rule.get("when")
                if isinstance(when, dict) and "status" in when:
                    covered |= _status_covered_values(when)
            if rules and covered and covered != set(JOB_TERMINAL_STATUSES):
                missing = sorted(set(JOB_TERMINAL_STATUSES) - covered)
                warnings.append(
                    f"步骤 {step_id}: 仅有 status 条件规则且未覆盖全部四种终态"
                    f"（缺 {'/'.join(missing)}），也没有 otherwise 规则，"
                    "未覆盖的终态会以 no_transition 失败（整轮失败）"
                )
                specific_warned.add(step_id)
    # ---- b) 全量提示（entry 可达范围）----
    if isinstance(entry, str) and entry in steps:
        reachable = _reachable_steps(entry, edges)
        for step_id in sorted(set(steps) - reachable):
            warnings.append(f"步骤 {step_id}: 从 entry 不可达（运行期不会执行）")
        for step_id in sorted(set(steps) & reachable):
            if step_id in specific_warned:
                continue
            rules = rules_by_from.get(step_id, [])
            if not rules:
                continue
            if any(r.get("when") in ("otherwise", "always") for r in rules):
                continue
            warnings.append(
                f"步骤 {step_id}: 有出向规则但没有 otherwise / always 规则，"
                "条件不命中时会以 no_transition 失败（整轮失败）"
            )
    return warnings


def _check_key_writers(
    *,
    writers: dict[str, list[str]],
    readers: dict[str, list[str]],
    errors: list[str],
) -> None:
    """The static guarantee of extra_inputs (§8.2 read/write, the dataflow-upgrade reading):
    existence — a key being read must have an artifact write declaration of the same name
    (a declared entry or an auto response artifact of a declared step).

    The former second guarantee ("must-pass": every path from entry to the reader
    passes a writer) is gone: since the omit-if-missing rule, reading a key with
    no value yet is a legal prompt (a first run / rework loop entry), and the
    loop-back reads the old guarantee forbade are exactly the pattern the
    consume=once entries exist for.
    """
    for key, reader_steps in readers.items():
        if key not in writers:
            for step_id in reader_steps:
                errors.append(
                    f"步骤 {step_id}: extra_inputs 引用的 key {key!r} 没有任何 artifact 写入声明"
                )


def _check_final_response(
    final_response: Any,
    *,
    entry: str,
    steps: dict[str, dict[str, Any]],
    rules_by_from: dict[str, list[dict[str, Any]]],
    writers: dict[str, list[str]],
    errors: list[str],
) -> None:
    """The final_response validation (§4.2 / §8.2):
    - only the {"artifact": "<key>"} form is allowed;
    - the key must have a write declaration;
    - after deleting all writer steps of the key, entry must not reach any
      success-class terminal path (the source steps of to:null rules and
      terminal steps without transition rules; to:"failed" does not count).
    The deletion semantics follow the T2-upgraded reading (target-list rules are removed wholesale, §4.2.5 item 6).
    """
    if not isinstance(final_response, dict) or set(final_response) != {"artifact"}:
        errors.append(
            f'final_response 只允许 {{"artifact": "<key>"}} 形态，实际是 {final_response!r}'
        )
        return
    key = final_response["artifact"]
    if not isinstance(key, str) or key == "":
        errors.append("final_response.artifact 必须是非空字符串")
        return
    writer_steps = writers.get(key, [])
    if not writer_steps:
        errors.append(f"final_response 引用的 key {key!r} 没有任何 artifact 写入声明")
        return
    if entry in writer_steps:
        # entry itself is a writer step: every path passes it, the check holds trivially
        return
    # Success-class terminal paths: the source steps of to:null rules + steps without transition rules
    success_terminals = {
        step_id
        for step_id in steps
        if not rules_by_from.get(step_id)
        or any(rule.get("to") is None for rule in rules_by_from.get(step_id, []))
    }
    pruned_edges = _pruned_edges(rules_by_from, set(writer_steps))
    reachable = _reachable_steps(entry, pruned_edges)
    bad = sorted(success_terminals & reachable)
    if bad:
        errors.append(
            f"删除 key {key!r} 的写入步骤（{', '.join(writer_steps)}）后，"
            f"entry 仍可达成功类终态路径（{', '.join(bad)}），"
            f"final_response 可能取不到值"
        )


def validate_template(
    body: Any, *, agent_ids_by_provider: dict[str, list[str]] | None = None
) -> None:
    """The full static validation of a template (§8.2). Violations raise TemplateInvalid (errors = all violation descriptions).

    agent_ids_by_provider：provider -> 该 provider 合法 agent id 清单（API 层从
    metadata 快照缓存装配，只读、不触发采集）。参数省略（None）、provider 不在
    映射里或清单为空时跳过值校验——保留「模板可引用尚未采集的 agent」的原则。
    """
    errors: list[str] = []
    if not isinstance(body, dict):
        raise TemplateInvalid([f"模板必须是 JSON 对象，实际是 {_type_name(body)}"])

    # ---- template name (the __ prefix is reserved for the system implicit-template namespace) ----
    name = body.get("name")
    if not isinstance(name, str) or name == "":
        errors.append("name 必须是非空字符串")
    elif name.startswith("__"):
        errors.append("name 不允许以 __ 开头（该前缀保留给系统隐式模板）")

    # ---- entry ----
    entry = body.get("entry")

    # ---- steps ----
    steps = body.get("steps")
    if not isinstance(steps, dict) or not steps:
        errors.append("steps 必须是非空对象")
        steps = {}
    elif len(steps) > MAX_STEPS:
        errors.append(f"步骤数不允许超过 {MAX_STEPS}，实际是 {len(steps)}")

    artifact_writers: dict[str, list[str]] = {}  # key -> writer step list
    artifact_owner: dict[str, str] = {}  # key -> first declaring step (for duplicate checks)
    readers: dict[str, list[str]] = {}  # key -> reader step list

    for step_id, step in steps.items():
        if not isinstance(step_id, str) or not STEP_ID_PATTERN.match(step_id):
            errors.append(f"步骤名 {step_id!r} 不合法（须匹配 {STEP_ID_PATTERN.pattern}）")
            continue
        if step_id in RESERVED_STEP_IDS:
            errors.append(f"步骤名 {step_id!r} 是保留字")
        if step_id.endswith(FORMATTER_SLOT_SUFFIX):
            errors.append(f"步骤名 {step_id!r} 不允许以 {FORMATTER_SLOT_SUFFIX} 结尾（保留后缀）")
        if not isinstance(step, dict):
            errors.append(f"步骤 {step_id}: 定义必须是对象")
            continue
        where = f"步骤 {step_id}"
        step_type = step.get("type", "agent")
        if step_type not in STEP_TYPES:
            errors.append(f"{where}: type 只允许 {'/'.join(STEP_TYPES)}，实际是 {step_type!r}")
            step_type = "agent"
        # config is required and non-blank
        if _is_blank(step.get("config")):
            errors.append(f"{where}: config 必填且不能是空白")
        # human steps do not declare provider / agent / thought_level; output entries are limited to
        # enum (the verdict validated against the submit) and origin (the submitted text written as-is)
        if step_type == "human":
            for field in ("provider", "agent", "thought_level", "model"):
                if step.get(field) is not None:
                    errors.append(f"{where}: human 步骤不允许声明 {field}")
            outputs = step.get("outputs")
            if outputs is not None:
                if not isinstance(outputs, list):
                    errors.append(f"{where}: human 步骤的 outputs 必须是列表")
                else:
                    for human_entry in outputs:
                        if not isinstance(human_entry, dict):
                            errors.append(f"{where}: human 步骤的 outputs 每一项必须是对象")
                            continue
                        fmt = human_entry.get("format")
                        if fmt != "origin" and not (
                            isinstance(fmt, dict) and fmt.get("type") == "enum"
                        ):
                            errors.append(
                                f"{where}: human 步骤的 outputs 条目只允许 enum / origin 类型"
                            )
                        if human_entry.get("via") is not None:
                            errors.append(f"{where}: human 步骤的 outputs 条目不允许声明 via")
        else:
            # provider may be omitted (§4.5: it falls back to the session default at publish time, and a 400 naming the step is returned when still missing)
            if step.get("provider") is not None and (
                not isinstance(step.get("provider"), str) or step.get("provider") == ""
            ):
                errors.append(f"{where}: provider 必须是非空字符串或省略")
        # Form checks of the remaining optional fields
        if step.get("agent") is not None and not isinstance(step.get("agent"), str):
            errors.append(f"{where}: agent 必须是字符串或 null")
        # agent 值内容校验（Issue #90）：provider 的 metadata 快照可得时，agent 必须是
        # 该 provider agents 清单中的 id（baton --agent 契约）——编辑器曾把显示名存进
        # 模板（如 YOLO），运行期启动自检失败且原因不可见。provider 省略（发布时回填
        # 会话缺省）或映射缺失 / 清单为空时跳过，不影响前向引用。
        agent_value = step.get("agent")
        step_provider = step.get("provider")
        if (
            isinstance(agent_value, str)
            and agent_value != ""
            and isinstance(step_provider, str)
            and step_provider != ""
            and agent_ids_by_provider is not None
        ):
            available = agent_ids_by_provider.get(step_provider) or []
            if available and agent_value not in available:
                errors.append(
                    f"{where}: agent {agent_value!r} 不是 provider {step_provider}"
                    f" 的可用 agent（可用：{', '.join(available)}）"
                )
        if step.get("workdir") is not None and not isinstance(step.get("workdir"), str):
            errors.append(f"{where}: workdir 必须是字符串或 null")
        if step.get("thought_level") is not None and not isinstance(step.get("thought_level"), str):
            errors.append(f"{where}: thought_level 必须是字符串或 null")
        # model（Issue #79）：步骤级模型选择，值透传 baton --model；缺省 = provider
        # 自身缺省行为。只校验形态（字符串或 null），值内容不校验（与发布参数同口径，
        # 无法生效由 baton 降级 error 事件）
        if step.get("model") is not None and not isinstance(step.get("model"), str):
            errors.append(f"{where}: model 必须是字符串或 null")
        # join: the join declaration (default all, no need to write it); join="any" is delivered since T3 —
        # the first completed arrival within the wave enters (the semantic validation
        # (entry / number of sources) happens after the transition graph is parsed)
        join = step.get("join")
        if join is not None and join not in JOIN_VALUES:
            errors.append(f"{where}: join 只允许 {'/'.join(JOIN_VALUES)}，实际是 {join!r}")
        # mode: the step-level execution mode (an attribute of fan-out waves; default serial; parallel is delivered
        # since T3 — multiple branches of the fan-out wave produced by this step's transition evaluation are in flight at the same time)
        step_mode = step.get("mode")
        if step_mode is not None and step_mode not in MODE_VALUES:
            errors.append(f"{where}: mode 只允许 {'/'.join(MODE_VALUES)}，实际是 {step_mode!r}")
        # on_human_request: how an agent step handles an agent-initiated human request
        # (default pause: suspend and wait for a human answer, continuing the same turn from
        #  the wait point — Issue #91; terminate: the question is delivered directly as the
        #  reply without waiting)
        mode = step.get("on_human_request")
        if mode is not None:
            if step_type == "human":
                errors.append(f"{where}: human 步骤不允许声明 on_human_request")
            elif mode not in SUPPORTED_ON_HUMAN_REQUEST_MODES:
                errors.append(
                    f"{where}: on_human_request 只允许 "
                    f"{' / '.join(SUPPORTED_ON_HUMAN_REQUEST_MODES)}，实际是 {mode!r}"
                )
        # max_human_requests 已废除（agent 与人的交互不设总量上限）：不再校验、
        # 不再有任何效果；历史模板里残留的字段按未知键原样忽略（升级不受阻）
        timeout = step.get("timeout_seconds")
        if timeout is not None and (
            not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0
        ):
            errors.append(f"{where}: timeout_seconds 必须是正数或 null")
        retries = step.get("format_retries")
        if retries is not None:
            low, high = FORMAT_RETRIES_RANGE
            if (
                not isinstance(retries, int)
                or isinstance(retries, bool)
                or not low <= retries <= high
            ):
                errors.append(f"{where}: format_retries 必须在 [{low}, {high}] 内")
        # Output entries (the unified outputs model: origin / structured declaration + via + update_mode)
        outputs = step.get("outputs")
        if outputs is not None:
            if not isinstance(outputs, list):
                errors.append(f"{where}: outputs 必须是列表")
            else:
                for output_entry in outputs:
                    key = _validate_output_entry(output_entry, errors, where)
                    if key is None or not isinstance(output_entry, dict):
                        continue
                    if key in artifact_owner:
                        errors.append(
                            f"{where}: outputs.name {key!r} 与步骤"
                            f" {artifact_owner[key]} 重复（条目名在模板内必须唯一）"
                        )
                    else:
                        artifact_owner[key] = step_id
                    artifact_writers.setdefault(key, []).append(step_id)
        # extra_inputs read declarations
        extra_inputs = step.get("extra_inputs")
        if extra_inputs is not None:
            if not isinstance(extra_inputs, list) or any(
                not isinstance(k, str) or k == "" for k in extra_inputs
            ):
                errors.append(f"{where}: extra_inputs 必须是非空字符串的列表")
            else:
                if len(set(extra_inputs)) != len(extra_inputs):
                    errors.append(f"{where}: extra_inputs 不允许重复")
                for key in extra_inputs:
                    readers.setdefault(key, []).append(step_id)

    # The auto response artifacts: every declared step pseudo-writes <step_id>.response
    # (the engine writes it on the step's completion; registered here so extra_inputs can
    # reference the reserved name without a declared entry — deliverables still requires a
    # declared entry, the auto artifacts are plumbing, not user-facing deliverables)
    for step_id in steps:
        artifact_writers.setdefault(f"{step_id}{AUTO_RESPONSE_SUFFIX}", []).append(step_id)

    # deliverables must be declared artifact keys
    deliverables = body.get("deliverables")
    if deliverables is not None:
        if not isinstance(deliverables, list) or any(
            not isinstance(k, str) or k == "" for k in deliverables
        ):
            errors.append("deliverables 必须是非空字符串的列表")
        else:
            for key in deliverables:
                if key not in artifact_owner:
                    errors.append(f"deliverables 引用的 key {key!r} 没有任何写入声明")

    # ---- transition rules ----
    transitions = body.get("transitions", [])
    if not isinstance(transitions, list):
        errors.append("transitions 必须是列表")
        transitions = []
    elif len(transitions) > MAX_TRANSITIONS:
        errors.append(f"转移规则数不允许超过 {MAX_TRANSITIONS}，实际是 {len(transitions)}")

    rules_by_from: dict[str, list[dict[str, Any]]] = {}
    edges: dict[str, set[str]] = {}
    fanout_rules: list[tuple[str, dict[str, Any]]] = []  # (from_id, rule) fan-out rules
    for index, rule in enumerate(transitions):
        where = f"转移规则[{index}]"
        if not isinstance(rule, dict):
            errors.append(f"{where}: 必须是对象")
            continue
        from_id = rule.get("from")
        if from_id not in steps:
            errors.append(f"{where}: from 引用了未声明的步骤 {from_id!r}")
            continue
        from_step = steps.get(from_id) or {}
        rules_by_from.setdefault(from_id, []).append(rule)
        # when condition
        _validate_transition_condition(
            rule.get("when"), from_step=from_step, errors=errors, where=where
        )
        # continue: a boolean; a rule declaring continue must not have to as null / "failed"
        # (a terminal target contradicts "keep evaluating", §4.2.5 item 2)
        continue_flag = rule.get("continue")
        if continue_flag is not None and not isinstance(continue_flag, bool):
            errors.append(f"{where}: continue 必须是布尔值，实际是 {_type_name(continue_flag)}")
        # The three kinds of to values: a single-value string (shorthand) / null / "failed" / a list of step ids
        target = rule.get("to", ...)
        to_is_list = isinstance(target, list)
        if target is ...:
            errors.append(f"{where}: 缺少 to 字段")
        elif target is None or target == FAILED_LITERAL:
            if isinstance(continue_flag, bool) and continue_flag:
                errors.append(
                    f'{where}: 声明 continue 的规则其 to 不允许是 null / "failed"'
                    "（命中即收尾，不存在后续）"
                )
        elif to_is_list:
            # A target list (fixed fan-out): non-empty, no duplicates, no mixing of null / "failed"
            if not target:
                errors.append(f"{where}: to 列表不允许为空")
            else:
                for item in target:
                    if item is None or item == FAILED_LITERAL:
                        errors.append(
                            f'{where}: to 列表不允许混入 null / "failed"'
                            "（分流规则要么进入步骤、要么终结，不得混用）"
                        )
                    elif not isinstance(item, str):
                        errors.append(
                            f"{where}: to 列表的每一项都必须是步骤 id，实际是 {_type_name(item)}"
                        )
                    elif item not in steps:
                        errors.append(f"{where}: to 列表引用了未声明的步骤 {item!r}")
                string_items = [t for t in target if isinstance(t, str)]
                if len(set(string_items)) != len(string_items):
                    errors.append(f"{where}: to 列表不允许重复的步骤 id")
            edges.setdefault(from_id, set()).update(
                t for t in target if isinstance(t, str) and t in steps
            )
        elif target in steps:
            edges.setdefault(from_id, set()).add(target)
        else:
            errors.append(
                f"{where}: to 只允许已声明步骤 id / 步骤 id 列表 / null（成功收尾）/"
                f'"failed"（失败终止），实际是 {target!r}'
            )
        # Fan-out rule registration (a target list or continue, judged by the syntax reading);
        # continue x terminal targets are already rejected by the validation above; only the step-entering form is registered here
        if is_fanout_rule(rule) and target is not None and target != FAILED_LITERAL:
            fanout_rules.append((from_id, rule))
        # The optional message of a failed termination
        if (
            target == FAILED_LITERAL
            and "message" in rule
            and not isinstance(rule.get("message"), str)
        ):
            errors.append(f"{where}: message 必须是字符串")
        # max_loops
        loops = rule.get("max_loops")
        if loops is not None:
            low, high = MAX_LOOPS_RANGE
            if not isinstance(loops, int) or isinstance(loops, bool) or not low <= loops <= high:
                errors.append(f"{where}: max_loops 必须在 [{low}, {high}] 内")

    # The structural enforcement of otherwise / always (§4.2.5 item 2):
    # - at most one otherwise rule per step and it must be the last one (current behavior);
    # - otherwise must not declare continue (it must be last; continue is meaningless);
    # - an always without continue must not be followed by any rule (it always hits and ends the evaluation,
    #   so no rule after it will ever be evaluated);
    # - a step declaring always must not also declare otherwise (a forever-dead rule).
    for from_id, rules in rules_by_from.items():
        positions = [i for i, rule in enumerate(rules) if rule.get("when") == "otherwise"]
        if len(positions) > 1:
            errors.append(f"步骤 {from_id}: otherwise 规则至多一条，实际是 {len(positions)} 条")
        for pos in positions:
            if pos != len(rules) - 1:
                errors.append(f"步骤 {from_id}: otherwise 规则必须是该步骤转移规则的最后一条")
            if rules[pos].get("continue") is not None:
                errors.append(f"步骤 {from_id}: otherwise 规则不允许声明 continue")
        always_positions = [i for i, rule in enumerate(rules) if rule.get("when") == "always"]
        if always_positions and positions:
            errors.append(
                f"步骤 {from_id}: 声明了 always 规则就不允许再声明 otherwise"
                "（always 必命中，otherwise 是永假死规则）"
            )
        for pos in always_positions:
            if not rules[pos].get("continue") and pos != len(rules) - 1:
                errors.append(
                    f"步骤 {from_id}: 未声明 continue 的 always 规则之后不允许再有规则"
                    "（always 无条件命中且终止评估，其后的规则永远不会被评估到）"
                )

    # A fan-out template must declare final_response explicitly (§4.2.1 item 5: the
    # "last executed step" default value is ambiguous under multiple branches)
    if fanout_rules and body.get("final_response") is None:
        errors.append(
            "模板存在目标列表 / continue 规则（fan-out），必须显式声明 final_response"
            "（多分支下回复取值不允许缺省）"
        )

    # Same-wave sibling read rejection (§4.2.5 item 6 supplement): targets of the same
    # fan-out wave reading each other via extra_inputs — under serial execution,
    # correctness fully depends on the declaration order of to, so it is rejected
    # outright; when sibling results are needed, the join step reads them from arrivals.
    # Same-wave judgment (decision #17): rules i, j (i<j) can hit in the same wave if
    # and only if every rule in the interval [i, j) declares continue. For each rule i,
    # take the "continuous evaluation window from i" (the maximal interval of
    # consecutive continue declarations starting at i); all targets in the window belong
    # to the same potential fan-out wave.
    # An otherwise only hits when nothing has hit before, so it is not in the same wave
    # as the preceding rules and the window is truncated at otherwise. A single
    # target-list rule is itself one window and is covered as well.
    sibling_reads: set[tuple[str, str, str]] = set()
    for rules in rules_by_from.values():
        for start in range(len(rules)):
            window_targets: list[str] = []
            index = start
            while index < len(rules):
                rule = rules[index]
                if rule.get("when") == "otherwise":
                    break
                window_targets.extend(rule_step_targets(rule))
                if not rule.get("continue"):
                    break
                index += 1
            for reader_id in dict.fromkeys(window_targets):
                reader_step = steps.get(reader_id) or {}
                for key in reader_step.get("extra_inputs") or []:
                    for writer_id in artifact_writers.get(key, []):
                        if writer_id != reader_id and writer_id in window_targets:
                            sibling_reads.add((reader_id, writer_id, key))
    for reader_id, writer_id, key in sorted(sibling_reads):
        errors.append(
            f"步骤 {reader_id}: 同一分流轮的目标之间不允许互相"
            f" extra_inputs 读取（{reader_id} 读取了同轮目标 "
            f"{writer_id} 写入的 key {key!r}）；"
            "需要兄弟结果时由汇聚步骤经到达读取"
        )

    # ---- graph checks: entry exists, a terminal path is reachable, keys are must-pass, final_response ----
    if entry not in steps:
        errors.append(f"entry 引用了未声明的步骤 {entry!r}")
    else:
        # At least one terminal path is reachable from entry (a step without
        # transition rules, a to:null rule, a to:"failed" rule)
        reachable = _reachable_steps(entry, edges)
        terminal_reachable = any(
            step_id in reachable
            and (
                not rules_by_from.get(step_id)
                or any(rule.get("to") is None for rule in rules_by_from[step_id])
                or any(rule.get("to") == FAILED_LITERAL for rule in rules_by_from[step_id])
            )
            for step_id in steps
        )
        if not terminal_reachable:
            errors.append("从 entry 出发不可达任何终态路径（终态步骤 / to:null / to:failed）")
        # The semantic validation of join (§4.1 T1): the entry step must not declare
        # it; when the number of possible source steps (counting only from steps
        # reachable from entry — unreachable steps' rules are not counted, direct
        # counting would inflate it) is fewer than 2, declaring join is meaningless
        # (the wait set would always have only one arrival)
        join_steps = {
            step_id
            for step_id, step in steps.items()
            if isinstance(step, dict) and step.get("join") is not None
        }
        if join_steps:
            sources: dict[str, set[str]] = {}
            for from_id, targets in edges.items():
                if from_id in reachable:
                    for target in targets:
                        sources.setdefault(target, set()).add(from_id)
            for step_id in sorted(join_steps):
                if step_id == entry:
                    errors.append(f"步骤 {step_id}: entry 步骤不允许声明 join")
                    continue
                count = len(sources.get(step_id, ()))
                if count < 2:
                    errors.append(
                        f"步骤 {step_id}: 可能来源步骤数（只计 entry 可达的 from）"
                        f"为 {count}，声明 join 没有意义"
                    )
        _check_key_writers(writers=artifact_writers, readers=readers, errors=errors)
        if body.get("final_response") is not None:
            _check_final_response(
                body["final_response"],
                entry=entry,
                steps=steps,
                rules_by_from=rules_by_from,
                writers=artifact_writers,
                errors=errors,
            )

    # ---- template-level optional fields ----
    timeout = body.get("timeout_seconds")
    if timeout is not None and (
        not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0
    ):
        errors.append("timeout_seconds 必须是正数或 null")
    # max_parallel: the in-flight job cap per turn (T3, §4.3.1; formatters count)
    parallel_limit = body.get("max_parallel")
    if parallel_limit is not None:
        low, high = MAX_PARALLEL_RANGE
        if (
            not isinstance(parallel_limit, int)
            or isinstance(parallel_limit, bool)
            or not low <= parallel_limit <= high
        ):
            errors.append(f"max_parallel 必须是 [{low}, {high}] 内的整数")
    # on_abnormal_exit: how a follow-up user input is handled after an abnormal ending (default restart)
    exit_mode = body.get("on_abnormal_exit")
    if exit_mode is not None and exit_mode not in SUPPORTED_ON_ABNORMAL_EXIT_MODES:
        errors.append(
            f"on_abnormal_exit 只允许 {' / '.join(SUPPORTED_ON_ABNORMAL_EXIT_MODES)}，"
            f"实际是 {exit_mode!r}"
        )
    # parallel x resume mutual exclusion (T3 first-version limit, §4.3.4): multiple
    # branches interrupting at the same time would produce multiple breakpoints, and
    # the continuation semantics need deeper design — statically rejected; continuations
    # of serial fan-out templates remain supported (the error message points to using
    # restart or going serial)
    has_parallel_step = any(
        (step or {}).get("mode") == "parallel" for step in steps.values() if isinstance(step, dict)
    )
    if has_parallel_step and exit_mode == ON_ABNORMAL_EXIT_RESUME:
        errors.append(
            'mode="parallel" 的模板暂不支持 on_abnormal_exit="resume"'
            "（多分支同时中断会产生多个断点，接续语义待设计）；"
            '可改用 on_abnormal_exit="restart"，或把分流来源步骤改为 serial'
        )
    # max_resume_depth: the continuation chain length cap (the number of turns on the chain, including the new turn)
    depth = body.get("max_resume_depth")
    if depth is not None:
        low, high = MAX_RESUME_DEPTH_RANGE
        if not isinstance(depth, int) or isinstance(depth, bool) or not low <= depth <= high:
            errors.append(f"max_resume_depth 必须在 [{low}, {high}] 内")
    formatter = body.get("formatter")
    if formatter is not None:
        if not isinstance(formatter, dict):
            errors.append("formatter 必须是对象")
        else:
            unknown = set(formatter) - {"provider", "agent"}
            if unknown:
                errors.append(f"formatter 只允许 provider / agent 键，多余键：{sorted(unknown)}")
            if (
                not isinstance(formatter.get("provider"), str)
                or formatter.get("provider", "") == ""
            ):
                errors.append("formatter.provider 必须是非空字符串")
            if formatter.get("agent") is not None and not isinstance(formatter.get("agent"), str):
                errors.append("formatter.agent 必须是字符串或 null")
            # formatter.agent 与步骤 agent 同一契约（Issue #90）：formatter.provider
            # 的快照可得时校验 id 值
            fmt_agent = formatter.get("agent")
            fmt_provider = formatter.get("provider")
            if (
                isinstance(fmt_agent, str)
                and fmt_agent != ""
                and isinstance(fmt_provider, str)
                and fmt_provider != ""
                and agent_ids_by_provider is not None
            ):
                fmt_available = agent_ids_by_provider.get(fmt_provider) or []
                if fmt_available and fmt_agent not in fmt_available:
                    errors.append(
                        f"formatter.agent {fmt_agent!r} 不是 provider {fmt_provider}"
                        f" 的可用 agent（可用：{', '.join(fmt_available)}）"
                    )

    if errors:
        raise TemplateInvalid(errors)


def validate_template_report(
    body: Any, *, agent_ids_by_provider: dict[str, list[str]] | None = None
) -> tuple[list[str], list[str]]:
    """Run the full static validation without raising; returns (errors, warnings).

    The shared entry point of the save path and the validate endpoint
    (api/templates.py): both call this function so that「校验通过 ⇒ 保存不会被
    静态校验拒收」出自同一套规则与同一顺序。errors 非空表示不可保存；warnings
    是提示级信息（不阻断）。body 不是 JSON 对象时 errors 至少一条（与
    validate_template 抛出的第一条违例一致）。
    """
    if not isinstance(body, dict):
        return [f"模板必须是 JSON 对象，实际是 {_type_name(body)}"], []
    try:
        validate_template(body, agent_ids_by_provider=agent_ids_by_provider)
    except TemplateInvalid as exc:
        return exc.errors, compute_warnings(body)
    return [], compute_warnings(body)
