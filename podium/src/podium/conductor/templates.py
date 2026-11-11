"""Orchestration template data model and static validation (protocol v3, Issue #134).

The v3 model is Result-centric: routing tables live on the results a step
produces — `step.routing` is the table of the built-in `response` result (the
job's final response text; a human step's submitted text), and each structured
`outputs` entry may carry its own `routing`. A table is an ordered branch
list; one branch = one wire on the canvas:

    {"when": <true | "otherwise" | 字面量 | {"in"/"match"/"contains"/"contains_any": …}>,
     "to": <step-id | [step-id, …] | "end">, "continue": bool?}

Gone from the protocol (the three-case exception model, #134 §4.3): the flat
top-level `transitions` array, `status` conditions, `to: "failed"`, rule-level
`max_loops` / `message`. Job-level failures never enter routing — the turn
closes failed mechanically and the follow-up input is governed by the
template's `on_abnormal_exit`. Loop guards are explicit `type:"loop_count_detector"`
steps (first version: the loop check) whose output is an ordinary Result.

This module is responsible for:
- template structure validation (validate_template): raises TemplateInvalid
  with all rule violations (for the API to turn into 400 template_invalid);
- the per-Result coverage warnings (compute_warnings);
- the one-shot migration of v2 bodies (migrate_template_body);
- graph checks for read/write keys and final_response.

Usage examples:
    try:
        validate_template(body)
    except TemplateInvalid as exc:
        print(exc.errors)  # all violation descriptions
"""

from __future__ import annotations

import copy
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

# ---- naming and size limits ----

STEP_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
# Reserved step names: main / _main are reserved conversation slot names; failed is the
# removed v2 failed-termination target (kept reserved so an old habit can not smuggle it
# back as a step id); end is the v3 success-terminal target
RESERVED_STEP_IDS = frozenset({"main", "_main", "failed", "end"})
# The __formatter suffix is reserved for the slot naming of formatter executions (<step_id>__formatter)
FORMATTER_SLOT_SUFFIX = "__formatter"
MAX_STEPS = 16
MAX_BRANCHES = 64
LOOP_LIMIT_RANGE = (1, 10)
FORMAT_RETRIES_RANGE = (0, 2)

# ---- value domains ----

STEP_TYPES = ("agent", "human", "loop_count_detector")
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
# The success terminal target of a branch (the only terminal target in v3)
END_LITERAL = "end"
# The reserved marker of the default branch (at most one per table, must be its last branch)
DEFAULT_BRANCH_WHEN = "otherwise"
# The loop-count detector step type: counts the watched step's iterations and
# materializes a fixed boolean Result ("true" / "false", the step id names it) —
# no outputs declaration, the output shape is the mechanism's own (Issue #137)
LOOP_COUNT_DETECTOR_TYPE = "loop_count_detector"
# The implicit binary Result values of a detector
DETECTOR_TRUE = "true"
DETECTOR_FALSE = "false"
# The condition operator system: match is the explicit spelling of a bare value
CONDITION_OPERATORS = ("match", "in", "contains", "contains_any")
# The length cap of the operand list of in / contains_any
MAX_OPERAND_ITEMS = 32
# The value range of max_parallel (the in-flight job cap per turn, default 3)
MAX_PARALLEL_RANGE = (1, 8)
DEFAULT_MAX_PARALLEL = 3
STRING_MAX_LENGTH_RANGE = (1, 65536)
# The values of join: all (default) / any (parallel waves only)
JOIN_VALUES = ("all", "any")
# Step-level execution mode (an attribute of fan-out waves)
MODE_VALUES = ("serial", "parallel")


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


# ---- routing tables: extraction and shape helpers (shared by validation / engine / resume) ----


def step_routing_tables(step_id: str, step: dict[str, Any]) -> list[dict[str, Any]]:
    """The ordered routing tables of a step: the response table first (step.routing), then the structured outputs entries that declare routing, in declaration order.

    Each table: {"result": <name>, "domain": "response"/"enum"/"scalar"/"list",
    "enum_values": list[str] | None, "branches": [...], "where": <error prefix>}.
    Malformed declarations are skipped here (validation reports them); this
    reader only serves evaluation / graph checks on already-validated bodies.
    """
    tables: list[dict[str, Any]] = []
    routing = step.get("routing")
    if isinstance(routing, list) and routing:
        is_detector = step.get("type") == LOOP_COUNT_DETECTOR_TYPE
        tables.append(
            {
                # A detector's step.routing is the table of its implicit binary
                # Result (named after the step id, values "true"/"false") — not
                # the response table (a detector has no response text)
                "result": step_id if is_detector else "response",
                "domain": "enum" if is_detector else "response",
                "enum_values": [DETECTOR_TRUE, DETECTOR_FALSE] if is_detector else None,
                "branches": routing,
                "where": f"步骤 {step_id} routing（{'detector 二值结果表' if is_detector else 'response 表'}）",
            }
        )
    for entry in step.get("outputs") or []:
        if not isinstance(entry, dict):
            continue
        entry_routing = entry.get("routing")
        if not isinstance(entry_routing, list) or not entry_routing:
            continue
        fmt = entry.get("format")
        if not isinstance(fmt, dict) or fmt.get("type") not in FORMAT_TYPES:
            continue  # origin entries and malformed formats carry no table (validation reports)
        ftype = fmt.get("type")
        if ftype == "object":
            continue  # object entries carry no table (validation reports; route on a dedicated entry instead)
        if ftype == "enum":
            domain, enum_values = "enum", _entry_enum_values(entry)
        elif ftype == "list":
            domain, enum_values = "list", None
        else:
            domain, enum_values = "scalar", None
        tables.append(
            {
                "result": str(entry.get("name")),
                "domain": domain,
                "enum_values": enum_values,
                "branches": entry_routing,
                "where": f"步骤 {step_id} outputs[{entry.get('name')!r}] routing",
            }
        )
    return tables


def branch_step_targets(branch: dict[str, Any]) -> list[str]:
    """The step target list of a branch ("end" and unknown shapes produce no edge; a single-value string is normalized to a one-element list)."""
    to = branch.get("to")
    if isinstance(to, list):
        return [t for t in to if isinstance(t, str)]
    if isinstance(to, str) and to != END_LITERAL:
        return [to]
    return []


def is_fanout_branch(branch: dict[str, Any]) -> bool:
    """The fan-out branch judgment: to is an array (single-element counts), or continue is declared (a multi-hit union is possible)."""
    return isinstance(branch.get("to"), list) or bool(branch.get("continue"))


def _validate_format_schema(format_spec: Any, errors: list[str], where: str) -> None:
    """The format declaration validation: the six types and their constraint fields."""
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
    """The output entry validation (name / format / via / update_mode / consume; the routing table is validated separately). Returns the entry name; None when the declaration is invalid."""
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
        if entry.get("routing") is not None:
            errors.append(
                f"{where}: format=origin 的条目不允许声明 routing（response 的表声明在步骤级 routing）"
            )
    elif isinstance(fmt, dict):
        _validate_format_schema(fmt, errors, where)
        via = entry.get("via")
        if via is not None and via not in OUTPUT_VIA_VALUES:
            errors.append(
                f"{where}: outputs.via 只允许 {'/'.join(OUTPUT_VIA_VALUES)}，实际是 {via!r}"
            )
        if entry.get("routing") is not None and fmt.get("type") == "object":
            errors.append(
                f"{where}: object 条目不支持路由（分支匹配的是整个对象值，语义不明）；"
                "需要路由的字段请单独声明条目（如清单路由声明一个 list 条目）"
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


def _validate_branch_when(
    when: Any,
    *,
    domain: str,
    enum_values: list[str] | None,
    errors: list[str],
    where: str,
) -> None:
    """The when validation of one branch, scoped to the table's own result.

    domain: response / enum / scalar / list — the legal condition forms follow
    the result's value domain (list results only take contains operators;
    enum literals must be members; the response text is an open string).
    """
    if when is True or when == DEFAULT_BRANCH_WHEN:
        return
    if isinstance(when, dict):
        if len(when) != 1:
            errors.append(f"{where}: when 操作符对象必须恰好一个操作符键，实际是 {sorted(when)}")
            return
        operator = next(iter(when))
        operand = when[operator]
        if operator not in CONDITION_OPERATORS:
            errors.append(
                f"{where}: when 的操作符只允许 {'/'.join(CONDITION_OPERATORS)}，实际是 {operator!r}"
            )
            return
    elif isinstance(when, (str, int, float)) and not isinstance(when, bool):
        operator, operand = "match", when
    else:
        errors.append(
            f'{where}: when 只允许 true / "otherwise" / 字面量 / 操作符对象，实际是 {when!r}'
        )
        return

    if domain == "list":
        if operator in ("match", "in"):
            errors.append(f"{where}: 清单结果只允许 contains / contains_any")
        elif operator == "contains":
            if not isinstance(operand, str):
                errors.append(f"{where}: contains 的值必须是字符串")
        else:
            _operand_list(operand, where=where, label="contains_any", errors=errors)
        return
    # scalar-ish domains (response / enum / scalar)
    if operator == "contains_any":
        errors.append(f"{where}: 标量结果不允许 contains_any（清单结果专用）")
        return
    if operator == "contains":
        errors.append(f"{where}: 标量结果不允许 contains（清单结果专用）")
        return
    if operator == "in":
        items = _operand_list(operand, where=where, label="in", errors=errors)
        if items and enum_values is not None:
            bad = [v for v in items if v not in enum_values]
            if bad:
                errors.append(f"{where}: in 的取值 {bad} 不在结果枚举 {enum_values} 内")
        return
    # match / bare literal
    if enum_values is not None:
        if operand not in enum_values:
            errors.append(f"{where}: 字面量 {operand!r} 不在结果枚举 {enum_values} 内")
    elif not isinstance(operand, (str, int, float)) or isinstance(operand, bool):
        errors.append(f"{where}: 字面量必须是字符串 / 数字")


def _validate_routing_table(
    branches: Any,
    *,
    step_id: str,
    domain: str,
    enum_values: list[str] | None,
    steps: dict[str, dict[str, Any]],
    errors: list[str],
    where: str,
) -> None:
    """One routing table's validation: branch shapes, the structural rules of the default branch, target legality."""
    if not isinstance(branches, list) or not branches:
        errors.append(f"{where}: routing 必须是非空分支列表")
        return
    default_positions: list[int] = []
    for index, branch in enumerate(branches):
        branch_where = f"{where}[{index}]"
        if not isinstance(branch, dict):
            errors.append(f"{branch_where}: 分支必须是对象")
            continue
        unknown = set(branch) - {"when", "to", "continue"}
        if unknown:
            errors.append(
                f"{branch_where}: 分支只允许 when / to / continue 键，多余键：{sorted(unknown)}"
            )
        when = branch.get("when", ...)
        if when is ...:
            errors.append(f"{branch_where}: 缺少 when 字段")
        else:
            _validate_branch_when(
                when, domain=domain, enum_values=enum_values, errors=errors, where=branch_where
            )
        if when == DEFAULT_BRANCH_WHEN:
            default_positions.append(index)
        continue_flag = branch.get("continue")
        if continue_flag is not None and not isinstance(continue_flag, bool):
            errors.append(f"{branch_where}: continue 必须是布尔值")
        target = branch.get("to", ...)
        if target is ...:
            errors.append(f"{branch_where}: 缺少 to 字段")
        elif target == END_LITERAL:
            if continue_flag is True:
                errors.append(
                    f'{branch_where}: 声明 continue 的分支其 to 不允许是 "end"'
                    "（命中即收尾，不存在后续）"
                )
        elif isinstance(target, list):
            if not target:
                errors.append(f"{branch_where}: to 列表不允许为空")
            else:
                for item in target:
                    if item == END_LITERAL:
                        errors.append(
                            f'{branch_where}: to 列表不允许混入 "end"（分流要么进入步骤、要么收尾，不得混用）'
                        )
                    elif not isinstance(item, str):
                        errors.append(
                            f"{branch_where}: to 列表的每一项都必须是步骤 id，实际是 {_type_name(item)}"
                        )
                    elif item not in steps:
                        errors.append(f"{branch_where}: to 列表引用了未声明的步骤 {item!r}")
                string_items = [t for t in target if isinstance(t, str)]
                if len(set(string_items)) != len(string_items):
                    errors.append(f"{branch_where}: to 列表不允许重复的步骤 id")
        elif isinstance(target, str) and target in steps:
            pass
        else:
            errors.append(
                f'{branch_where}: to 只允许已声明步骤 id / 步骤 id 列表 / "end"，实际是 {target!r}'
            )
    # The structural rules of the default branch and the true branch
    if len(default_positions) > 1:
        errors.append(f"{where}: otherwise 分支至多一条，实际是 {len(default_positions)} 条")
    for pos in default_positions:
        if pos != len(branches) - 1:
            errors.append(f"{where}: otherwise 分支必须是该表的最后一条")
        if isinstance(branches[pos], dict) and branches[pos].get("continue") is not None:
            errors.append(f"{where}: otherwise 分支不允许声明 continue")
    if default_positions:
        for branch in branches:
            if isinstance(branch, dict) and branch.get("when") is True:
                errors.append(
                    f"{where}: 声明 when=true 分支就不允许再声明 otherwise（true 必命中，otherwise 是永假死分支）"
                )
                break
    for index, branch in enumerate(branches):
        if not isinstance(branch, dict) or branch.get("when") is not True:
            continue
        if not branch.get("continue") and index != len(branches) - 1:
            errors.append(
                f"{where}: 未声明 continue 的 when=true 分支之后不允许再有分支"
                "（true 无条件命中且终止本表评估，其后的分支永远不会被评估到）"
            )
            break


def _validate_loop_count_detector(
    step: dict[str, Any],
    *,
    step_id: str,
    steps: dict[str, dict[str, Any]],
    errors: list[str],
    where: str,
) -> None:
    """The loop-count detector validation (Issue #137): flat watch / limit fields, no outputs declaration.

    The output shape is the mechanism's own — an implicit binary Result named
    after the step id ("true" / "false" string values); there is nothing for the
    author to declare, so declaring outputs (or the legacy nested condition
    object / when_true) is rejected with a pointer to the new flat form.
    """
    watch = step.get("watch")
    if not isinstance(watch, str) or watch not in steps:
        errors.append(f"{where}: watch 必须是已声明的步骤 id，实际是 {watch!r}")
    elif watch == step_id:
        errors.append(f"{where}: watch 不允许是自身（环内自检无法推进）")
    limit = step.get("limit")
    low, high = LOOP_LIMIT_RANGE
    if not isinstance(limit, int) or isinstance(limit, bool) or not low <= limit <= high:
        errors.append(f"{where}: limit 必须在 [{low}, {high}] 内")
    if step.get("outputs") is not None:
        errors.append(
            f"{where}: loop_count_detector 不声明 outputs（判断输出是机制内置的二值结果，"
            '路由直接写 {"when": "true"} / {"when": "false"}）'
        )
    if step.get("condition") is not None:
        errors.append(f"{where}: 嵌套 condition 声明已废除，字段拍平为 watch / limit（Issue #137）")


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
            for branch in table["branches"]:
                edges.setdefault(from_id, set()).update(branch_step_targets(branch))
    return edges


def _pruned_edges(
    tables_by_step: dict[str, list[dict[str, Any]]], removed_steps: set[str]
) -> dict[str, set[str]]:
    """The routing graph after removing steps per the deletion semantics.

    A branch whose target list contains a removed step is removed wholesale
    (targets are indivisible); a single-target branch only loses that target
    (the branch stays but produces no outgoing edge).
    """
    edges: dict[str, set[str]] = {}
    for from_id, tables in tables_by_step.items():
        for table in tables:
            for branch in table["branches"]:
                targets = branch_step_targets(branch)
                if not targets:
                    continue
                if isinstance(branch.get("to"), list):
                    if any(t in removed_steps for t in targets):
                        continue
                    edges.setdefault(from_id, set()).update(targets)
                else:
                    if targets[0] in removed_steps:
                        continue
                    edges.setdefault(from_id, set()).add(targets[0])
    return edges


def compute_warnings(body: dict[str, Any]) -> list[str]:
    """The hint-level per-Result coverage check (does not block creation).

    One warning subject = one routing table ("this Result's branches"):
    - an enum result: the union of the branch literals / in operands must cover
      the enum values, or the table must carry a default / when=true branch —
      the missing values are named in the warning;
    - an open-domain result (response / scalar / list): the table must carry a
      default branch or a when=true branch (contains can not enumerate);
    - steps unreachable from entry still warn (kept from v2).
    """
    steps = body.get("steps") or {}
    if not isinstance(steps, dict):
        return []
    warnings: list[str] = []
    entry = body.get("entry")
    tables_by_step: dict[str, list[dict[str, Any]]] = {}
    for step_id, step in steps.items():
        if not isinstance(step_id, str) or not isinstance(step, dict):
            continue
        tables = step_routing_tables(step_id, step)
        if tables:
            tables_by_step[step_id] = tables
        for table in tables:
            branches = [
                b for b in table["branches"] if isinstance(b, dict) and b.get("when") is not None
            ]
            if not branches:
                continue
            has_default = any(b.get("when") == DEFAULT_BRANCH_WHEN for b in branches)
            has_true = any(b.get("when") is True for b in branches)
            if has_default or has_true:
                continue  # full coverage by construction
            result_label = (
                "response" if table["domain"] == "response" else f"结果 {table['result']!r}"
            )
            if table["domain"] == "enum" and table["enum_values"]:
                covered: set[str] = set()
                for branch in branches:
                    when = branch.get("when")
                    if isinstance(when, dict) and "in" in when and isinstance(when["in"], list):
                        covered.update(str(v) for v in when["in"])
                    elif isinstance(when, dict) and "match" in when:
                        covered.add(str(when["match"]))
                    elif isinstance(when, (str, int, float)) and not isinstance(when, bool):
                        covered.add(str(when))
                missing = [v for v in table["enum_values"] if v not in covered]
                if missing:
                    warnings.append(
                        f"步骤 {step_id} 的 {result_label}分支未覆盖取值：{'、'.join(missing)}"
                        "（未覆盖的取值命中时无路可走，整轮失败；可补 otherwise 默认分支）"
                    )
            else:
                warnings.append(
                    f"步骤 {step_id} 的 {result_label}是开放取值，"
                    "分支既无 otherwise 默认分支也无 when=true 分支"
                    "（未覆盖的取值会整轮失败）"
                )
    if isinstance(entry, str) and entry in steps:
        reachable = _reachable_steps(entry, _table_edges(tables_by_step))
        for step_id in sorted(set(steps) - reachable):
            warnings.append(f"步骤 {step_id}: 从 entry 不可达（运行期不会执行）")
    return warnings


# ---- the one-shot migration of v2 bodies (top-level transitions) ----


def migrate_template_body(body: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Migrate legacy bodies to the current form, best effort (notes record every drop).

    Two passes:
    1. v2→v3 top-level transitions (see the mapping table below);
    2. the loop-count detector rename (Issue #137): the early-v3
       `type: "condition"` with a nested `condition{kind,watch,limit,when_true}`
       and a two-value enum output becomes the flat
       `type: "loop_count_detector"` with `watch` / `limit` and an implicit
       binary Result — the enum entry declaration is dropped (its routing
       branches are rewritten from the old enum values to "true"/"false").
    """
    if not isinstance(body, dict):
        return body, []
    migrated, notes = _migrate_v2_transitions(body)
    detector_notes = _migrate_detector(migrated)
    notes.extend(detector_notes)
    return migrated, notes


def _migrate_v2_transitions(body: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """The v2 → v3 pass of the flat top-level transitions.

    Mechanical mapping, best effort:
    - `when: "always"` → a when=true branch on step.routing (the response table);
    - output.<name> conditions → branches on that entry's routing (a multi-key
      AND keeps its first output key only — noted);
    - `when: "otherwise"` → the default branch of the last entry table when the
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
        return migrated, ["旧 transitions 字段不是列表，已直接移除"]
    steps = migrated.get("steps") or {}
    for rule in old_rules:
        if not isinstance(rule, dict):
            notes.append("一条旧规则不是对象，已丢弃")
            continue
        from_id = rule.get("from")
        step = steps.get(from_id) if isinstance(from_id, str) else None
        if not isinstance(step, dict):
            notes.append(f"旧规则 from={from_id!r} 不是已声明步骤，已丢弃")
            continue
        when = rule.get("when")
        target = rule.get("to")
        if target == "failed":
            notes.append(
                f'步骤 {from_id} 的 to:"failed" 规则已丢弃（v3 无失败终止目标；业务终止改为 Result 取值路由）'
            )
            continue
        if target is None:
            target = END_LITERAL
        # when mapping
        result_name: str | None = None  # None = the response table
        branch_when: Any = True
        if when == "always":
            branch_when = True
        elif when == "otherwise":
            branch_when = DEFAULT_BRANCH_WHEN
        elif isinstance(when, dict):
            output_keys = [k for k in when if k.startswith("output.")]
            if "status" in when:
                notes.append(
                    f"步骤 {from_id} 的 status 条件已丢弃（v3 中 job 失败不进路由，由 on_abnormal_exit 处理）"
                )
            if not output_keys:
                if "status" not in when:
                    notes.append(f"步骤 {from_id} 的一条条件规则无法识别，已丢弃")
                    continue
                # A status-only rule degrades to an unconditional branch — but never a
                # duplicate: a when=true branch already present covers it (two status
                # rules would otherwise produce an invalid double-true table)
                existing = step.get("routing")
                if isinstance(existing, list) and any(
                    isinstance(b, dict) and b.get("when") is True for b in existing
                ):
                    notes.append(
                        f"步骤 {from_id} 的一条 status 条件已丢弃（该步骤已有 when=true 分支，无需重复降级）"
                    )
                    continue
                branch_when = True  # a status-only rule degrades to unconditional
            else:
                result_name = output_keys[0][len("output.") :]
                if len(output_keys) > 1:
                    notes.append(
                        f"步骤 {from_id} 的一条多键 AND 条件按第一键 {result_name!r} 迁移"
                        "（v3 分支条件只作用于单个结果）"
                    )
                branch_when = when[output_keys[0]]
        # max_loops / message are not representable in v3
        if rule.get("max_loops") is not None:
            notes.append(
                f"步骤 {from_id} 的 max_loops={rule.get('max_loops')} 已丢弃"
                "（v3 循环上限改用 type=condition 的 loop 检查步骤显式表达）"
            )
        if rule.get("message") is not None:
            notes.append(f"步骤 {from_id} 规则上的 message 已丢弃（v3 无失败终止目标）")
        branch = {"when": branch_when, "to": target}
        if rule.get("continue"):
            branch["continue"] = True
        # The routing list the branch lands on: a default branch joins the
        # entry tables when the step gained any (preserving the v2 reading
        # "otherwise caught the flat rule list's misses"), else the response table
        if branch_when == DEFAULT_BRANCH_WHEN and result_name is None:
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
                    f"步骤 {from_id} 的条件引用了未声明条目 {result_name!r}，该分支挂到 response 表"
                )
                routing = step.setdefault("routing", [])
            else:
                routing = entry.setdefault("routing", [])
        routing.append(branch)
    return migrated, notes


def _migrate_detector(body: dict[str, Any]) -> list[str]:
    """The detector rename pass (Issue #137): early-v3 condition steps to the flat form.

    `{"type": "condition", "condition": {"kind": "loop", "watch", "limit", "when_true"},
       "outputs": [两值 enum(带 routing)]}` becomes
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
                f"步骤 {step_id}: 旧 type=condition 声明形态不完整（无 kind=loop 的 condition 对象），未自动迁移，保存时会被校验拒收"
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
                    next_branch["when"] = DETECTOR_TRUE
                elif (
                    isinstance(when, str) and when != DEFAULT_BRANCH_WHEN and when != DETECTOR_TRUE
                ):
                    next_branch["when"] = DETECTOR_FALSE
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
            f"步骤 {step_id}: type=condition（嵌套 condition + 两值 enum 条目）已迁移为"
            f" type=loop_count_detector（字段拍平 watch/limit，输出改隐式 true/false，路由字面量同步改写）"
        )
    return notes


def _check_key_writers(
    *,
    writers: dict[str, list[str]],
    readers: dict[str, list[str]],
    errors: list[str],
) -> None:
    """The static guarantee of extra_inputs: existence — a key being read must have an artifact write declaration of the same name (a declared entry or an auto response artifact of a declared step)."""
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
    tables_by_step: dict[str, list[dict[str, Any]]],
    writers: dict[str, list[str]],
    errors: list[str],
) -> None:
    """The final_response validation: only the {"artifact": "<key>"} form; the key must have a write declaration; after deleting all writer steps of the key, entry must not reach any success-class terminal path (branch-to-end sources and steps without routing tables)."""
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
        return
    # Success-class terminal paths: branch-to-end sources + steps without routing tables
    success_terminals = {
        step_id
        for step_id in steps
        if not tables_by_step.get(step_id)
        or any(
            isinstance(branch, dict) and branch.get("to") == END_LITERAL
            for table in tables_by_step.get(step_id, [])
            for branch in table["branches"]
        )
    }
    pruned_edges = _pruned_edges(tables_by_step, set(writer_steps))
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
    """The full static validation of a v3 template. Violations raise TemplateInvalid (errors = all violation descriptions)."""
    errors: list[str] = []
    if not isinstance(body, dict):
        raise TemplateInvalid([f"模板必须是 JSON 对象，实际是 {_type_name(body)}"])

    # ---- template name (the __ prefix is reserved for the system implicit-template namespace) ----
    name = body.get("name")
    if not isinstance(name, str) or name == "":
        errors.append("name 必须是非空字符串")
    elif name.startswith("__"):
        errors.append("name 不允许以 __ 开头（该前缀保留给系统隐式模板）")

    if "transitions" in body:
        errors.append(
            "顶层 transitions 已废除（v3）：路由表声明在各步骤的 routing（response 表）"
            "与 outputs 条目的 routing；旧模板请经迁移写入"
        )

    entry = body.get("entry")

    # ---- steps ----
    steps = body.get("steps")
    if not isinstance(steps, dict) or not steps:
        errors.append("steps 必须是非空对象")
        steps = {}
    elif len(steps) > MAX_STEPS:
        errors.append(f"步骤数不允许超过 {MAX_STEPS}，实际是 {len(steps)}")

    artifact_writers: dict[str, list[str]] = {}  # key -> writer step list
    artifact_owner: dict[str, str] = {}  # key -> first declaring step
    readers: dict[str, list[str]] = {}  # key -> reader step list
    branch_total = 0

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
        if step_type == LOOP_COUNT_DETECTOR_TYPE:
            if step.get("config") is not None and not _is_blank(step.get("config")):
                errors.append(f"{where}: loop_count_detector 步骤不允许声明 config（无提示词）")
            for field in (
                "provider",
                "agent",
                "thought_level",
                "model",
                "workdir",
                "timeout_seconds",
                "format_retries",
                "on_human_request",
                "join",
                "mode",
                "extra_inputs",
            ):
                if step.get(field) is not None:
                    errors.append(f"{where}: loop_count_detector 步骤不允许声明 {field}")
            _validate_loop_count_detector(
                step, step_id=step_id, steps=steps, errors=errors, where=where
            )
        else:
            # config is required and non-blank
            if _is_blank(step.get("config")):
                errors.append(f"{where}: config 必填且不能是空白")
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
        elif step_type == "agent":
            if step.get("provider") is not None and (
                not isinstance(step.get("provider"), str) or step.get("provider") == ""
            ):
                errors.append(f"{where}: provider 必须是非空字符串或省略")
        # Form checks of the remaining optional fields (agent / human steps)
        if step_type in ("agent", "human"):
            if step.get("agent") is not None and not isinstance(step.get("agent"), str):
                errors.append(f"{where}: agent 必须是字符串或 null")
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
            if step.get("thought_level") is not None and not isinstance(
                step.get("thought_level"), str
            ):
                errors.append(f"{where}: thought_level 必须是字符串或 null")
            if step.get("model") is not None and not isinstance(step.get("model"), str):
                errors.append(f"{where}: model 必须是字符串或 null")
            join = step.get("join")
            if join is not None and join not in JOIN_VALUES:
                errors.append(f"{where}: join 只允许 {'/'.join(JOIN_VALUES)}，实际是 {join!r}")
            step_mode = step.get("mode")
            if step_mode is not None and step_mode not in MODE_VALUES:
                errors.append(f"{where}: mode 只允许 {'/'.join(MODE_VALUES)}，实际是 {step_mode!r}")
            human_mode = step.get("on_human_request")
            if human_mode is not None:
                if step_type == "human":
                    errors.append(f"{where}: human 步骤不允许声明 on_human_request")
                elif human_mode not in SUPPORTED_ON_HUMAN_REQUEST_MODES:
                    errors.append(
                        f"{where}: on_human_request 只允许 "
                        f"{' / '.join(SUPPORTED_ON_HUMAN_REQUEST_MODES)}，实际是 {human_mode!r}"
                    )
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
        # Output entries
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
    for step_id in steps:
        artifact_writers.setdefault(f"{step_id}{AUTO_RESPONSE_SUFFIX}", []).append(step_id)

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

    # ---- routing tables ----
    tables_by_step: dict[str, list[dict[str, Any]]] = {}
    fanout_steps: list[str] = []
    for step_id, step in steps.items():
        if not isinstance(step, dict):
            continue
        tables = step_routing_tables(step_id, step)
        for table in tables:
            branch_total += len(table["branches"])
            _validate_routing_table(
                table["branches"],
                step_id=step_id,
                domain=table["domain"],
                enum_values=table["enum_values"],
                steps=steps,
                errors=errors,
                where=table["where"],
            )
            if any(is_fanout_branch(b) for b in table["branches"] if isinstance(b, dict)):
                fanout_steps.append(step_id)
        if tables:
            tables_by_step[step_id] = tables
    if branch_total > MAX_BRANCHES:
        errors.append(f"分支总数不允许超过 {MAX_BRANCHES}，实际是 {branch_total}")

    if fanout_steps and body.get("final_response") is None:
        errors.append(
            "模板存在目标列表 / continue 分支（fan-out），必须显式声明 final_response"
            "（多分支下回复取值不允许缺省）"
        )

    # Same-wave sibling read rejection: within one table, the branches chained
    # by continue from one start form a co-hit window (the first hit without
    # continue stops the table, so branches of different windows never co-hit);
    # a step's multiple tables CAN co-hit (both results may match), so with
    # more than one window-bearing table the union is treated as co-hittable.
    sibling_reads: set[tuple[str, str, str]] = set()
    for _from_id, tables in tables_by_step.items():
        windows: list[set[str]] = []
        window_tables = 0
        for table in tables:
            branches = [b for b in table["branches"] if isinstance(b, dict)]
            table_has_window = False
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
                    table_has_window = True
            if table_has_window:
                window_tables += 1
        if window_tables > 1:
            # Cross-table co-hit approximation: any target of any window can
            # meet any other (both tables hitting in the same evaluation)
            windows.append(set().union(*windows))
        for window in windows:
            for reader_id in window:
                reader_step = steps.get(reader_id) or {}
                for key in reader_step.get("extra_inputs") or []:
                    for writer_id in artifact_writers.get(key, []):
                        if writer_id != reader_id and writer_id in window:
                            sibling_reads.add((reader_id, writer_id, key))
    for reader_id, writer_id, key in sorted(sibling_reads):
        errors.append(
            f"步骤 {reader_id}: 同一分流轮的目标之间不允许互相"
            f" extra_inputs 读取（{reader_id} 读取了同轮目标 "
            f"{writer_id} 写入的 key {key!r}）；"
            "需要兄弟结果时由汇聚步骤经到达读取"
        )

    # ---- graph checks: entry exists, a terminal path is reachable, keys, final_response ----
    if entry not in steps:
        errors.append(f"entry 引用了未声明的步骤 {entry!r}")
    else:
        reachable = _reachable_steps(entry, _table_edges(tables_by_step))
        terminal_reachable = any(
            step_id in reachable
            and (
                not tables_by_step.get(step_id)
                or any(
                    isinstance(branch, dict) and branch.get("to") == END_LITERAL
                    for table in tables_by_step.get(step_id, [])
                    for branch in table["branches"]
                )
            )
            for step_id in steps
        )
        if not terminal_reachable:
            errors.append('从 entry 出发不可达任何终态路径（终态步骤 / to:"end" 分支）')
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
                tables_by_step=tables_by_step,
                writers=artifact_writers,
                errors=errors,
            )

    # ---- template-level optional fields ----
    timeout = body.get("timeout_seconds")
    if timeout is not None and (
        not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0
    ):
        errors.append("timeout_seconds 必须是正数或 null")
    parallel_limit = body.get("max_parallel")
    if parallel_limit is not None:
        low, high = MAX_PARALLEL_RANGE
        if (
            not isinstance(parallel_limit, int)
            or isinstance(parallel_limit, bool)
            or not low <= parallel_limit <= high
        ):
            errors.append(f"max_parallel 必须是 [{low}, {high}] 内的整数")
    exit_mode = body.get("on_abnormal_exit")
    if exit_mode is not None and exit_mode not in SUPPORTED_ON_ABNORMAL_EXIT_MODES:
        errors.append(
            f"on_abnormal_exit 只允许 {' / '.join(SUPPORTED_ON_ABNORMAL_EXIT_MODES)}，"
            f"实际是 {exit_mode!r}"
        )
    has_parallel_step = any(
        (step or {}).get("mode") == "parallel" for step in steps.values() if isinstance(step, dict)
    )
    if has_parallel_step and exit_mode == ON_ABNORMAL_EXIT_RESUME:
        errors.append(
            'mode="parallel" 的模板暂不支持 on_abnormal_exit="resume"'
            "（多分支同时中断会产生多个断点，接续语义待设计）；"
            '可改用 on_abnormal_exit="restart"，或把分流来源步骤改为 serial'
        )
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
    """The validation report of the API layer: (errors, warnings) — errors do not raise."""
    try:
        validate_template(body, agent_ids_by_provider=agent_ids_by_provider)
    except TemplateInvalid as exc:
        return exc.errors, []
    return [], compute_warnings(body)
