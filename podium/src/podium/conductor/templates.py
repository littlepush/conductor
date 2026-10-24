"""编排模板的数据模型与静态校验（设计文档 §4.5 / §8.1 / §8.2）。

模板是声明式工作流定义：步骤 + 转移规则 + 产物声明。本模块负责：
- 模板结构校验（validate_template）：全部规则违例时抛 TemplateInvalid，
  携带全部错误信息（供 API 转成 400 template_invalid）；
- 读写 key 的图检查：extra_inputs 的存在性与「路径必经」、final_response
  引用 key 的「成功类终态路径不可达」检查；
- 版本管理归存储层（templates 表 version 自增），本模块不管持久化。

用法示例：
    try:
        validate_template(body)
    except TemplateInvalid as exc:
        print(exc.errors)  # 全部违例说明
"""

from __future__ import annotations

import re
from typing import Any

from podium.conductor.human_request import (
    MAX_HUMAN_REQUESTS_RANGE,
    SUPPORTED_ON_HUMAN_REQUEST_MODES,
)
from podium.conductor.resume import (
    MAX_RESUME_DEPTH_RANGE,
    ON_ABNORMAL_EXIT_RESUME,
    SUPPORTED_ON_ABNORMAL_EXIT_MODES,
)

# ---- 命名与规模限制（§8.2） ----

STEP_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
# 步骤名保留字：main / _main 是对话槽位保留名，failed 是失败终止保留字
RESERVED_STEP_IDS = frozenset({"main", "_main", "failed"})
# __formatter 后缀保留给格式化执行的槽位命名（<step_id>__formatter）
FORMATTER_SLOT_SUFFIX = "__formatter"
MAX_STEPS = 16
MAX_TRANSITIONS = 64
MAX_LOOPS_RANGE = (1, 10)
FORMAT_RETRIES_RANGE = (0, 2)

# ---- 值域 ----

STEP_TYPES = ("agent", "human")
UPDATE_MODES = ("overwrite", "append")
FORMAT_TYPES = ("number", "boolean", "enum", "string", "list")
# list 元素只允许四种标量（不允许 list 套 list）
FORMAT_SCALAR_TYPES = ("number", "boolean", "enum", "string")
JOB_TERMINAL_STATUSES = ("completed", "failed", "error", "cancelled")
# to 的三类取值：步骤 id / null（成功收尾）/ "failed"（失败终止）
FAILED_LITERAL = "failed"
# join 的取值：all（缺省，全部到达即进入）/ any（任一到达即进入，保留给
# 第三层"并行"，当前静态校验拒绝，防止半支持状态）
JOIN_VALUES = ("all", "any")
# 步骤级执行方式（分流轮的属性，T2 分流）：serial 缺省；parallel 保留给
# 第三层"并行"，当前静态校验拒绝
MODE_VALUES = ("serial", "parallel")
# 条件操作符体系（T2 分流，§4.2.1）：match 是裸值的显式写法
CONDITION_OPERATORS = ("match", "in", "contains", "contains_any")
# in / contains_any 操作数清单的长度上限
MAX_OPERAND_ITEMS = 32
# max_parallel 取值范围（T3，§4.3.1：单 turn 并发在途 job 上限，缺省 3）
MAX_PARALLEL_RANGE = (1, 8)
DEFAULT_MAX_PARALLEL = 3
STRING_MAX_LENGTH_RANGE = (1, 65536)


class TemplateInvalid(Exception):
    """模板校验失败（携带全部违例说明，API 层转 400 template_invalid）。"""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("；".join(errors))


def _type_name(value: Any) -> str:
    """错误信息用的类型名（大白话）。"""
    return type(value).__name__


def _is_blank(value: Any) -> bool:
    return not isinstance(value, str) or value.strip() == ""


def _validate_format_schema(format_spec: Any, errors: list[str], where: str) -> None:
    """format 声明校验（§4.4.2）：五种类型与各自的约束字段。"""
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


def _validate_output_contract(output: Any, errors: list[str], where: str) -> str | None:
    """输出契约校验（§4.3）。返回契约名（name 字段，供条件引用检查）；声明非法返回 None。"""
    if not isinstance(output, dict):
        errors.append(f"{where}: output 必须是对象")
        return None
    ctype = output.get("type")
    name = output.get("name")
    if not isinstance(name, str) or name == "":
        errors.append(f"{where}: output.name 必须是非空字符串")
    if ctype == "marker":
        pattern = output.get("pattern")
        if not isinstance(pattern, str) or pattern.strip() == "":
            errors.append(f"{where}: marker.pattern 必须是非空字符串")
        else:
            enums = [part.strip() for part in pattern.split("|")]
            if any(part == "" for part in enums):
                errors.append(f"{where}: marker.pattern 必须是 | 分隔的非空枚举")
    elif ctype == "json":
        fields = output.get("fields")
        if not isinstance(fields, list) or not fields:
            errors.append(f"{where}: json.fields 必须是非空列表")
        elif any(not isinstance(f, str) or f == "" for f in fields):
            errors.append(f"{where}: json.fields 的每一项都必须是非空字符串")
    else:
        errors.append(f"{where}: output.type 只允许 marker / json，实际是 {ctype!r}")
    return name if isinstance(name, str) else None


def _marker_enum(pattern: str) -> list[str]:
    """marker pattern 的枚举值列表（校验已保证非空枚举）。"""
    return [part.strip() for part in pattern.split("|")]


def _json_field_names(fields: list[Any]) -> set[str]:
    """json 契约的字段名集合（fields 项允许 fields[] 形态，取 [] 前的名字）。"""
    return {str(f).split("[", 1)[0] for f in fields}


def _operand_list(value: Any, *, where: str, label: str, errors: list[str]) -> list[str] | None:
    """in / contains_any 的操作数清单校验：非空、不重复、每项字符串、≤32。"""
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
    """单条转移规则的条件校验（§4.2.5 第 3 条）。

    when 取值三种：字符串 "otherwise" / "always"（规则级无条件），或对象
    （键为 status / output.<名>；值为裸值 = match 简写，或恰好一个操作符
    键的操作符对象）。形态与操作符的匹配在此强制：match / in 只用于标量
    字段，contains / contains_any 只用于清单字段，清单字段不允许裸值。
    """
    if when in ("otherwise", "always"):
        return
    if not isinstance(when, dict):
        errors.append(
            f'{where}: when 只允许 "otherwise" / "always" 或对象'
            f"（status / output.<名> 键），实际是 {_type_name(when)}"
        )
        return
    output = from_step.get("output")
    if output is not None and not isinstance(output, dict):
        errors.append(f"{where}: from 步骤的 output 声明必须是对象，其条件无法校验")
        return
    marker_enums: list[str] | None = None
    json_fields: set[str] | None = None
    list_fields: set[str] = set()
    if isinstance(output, dict):
        if output.get("type") == "marker" and isinstance(output.get("pattern"), str):
            marker_enums = _marker_enum(output["pattern"])
        if output.get("type") == "json" and isinstance(output.get("fields"), list):
            json_fields = _json_field_names(output["fields"])
            # 清单字段：声明为 <名>[] 形态的字段
            list_fields = {
                str(f)[:-2] for f in output["fields"] if isinstance(f, str) and f.endswith("[]")
            }
    for key, spec in when.items():
        if not (key == "status" or key.startswith("output.")):
            errors.append(f"{where}: when 的键只允许 status / output.<名>，实际是 {key!r}")
            continue
        # 条件值形态：裸值或操作符对象（恰好一个操作符键）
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
            operator = "match"  # 裸值 = match 简写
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

        # ---- output.<名> 键 ----
        contract_name = key[len("output.") :]
        if output is None:
            errors.append(f"{where}: 条件 {key!r} 引用了输出契约值，但步骤未声明 output 契约")
            continue
        is_list_field = contract_name in list_fields
        if marker_enums is not None:
            if contract_name != output.get("name"):
                errors.append(
                    f"{where}: 条件 {key!r} 的契约名与步骤声明的契约 {output.get('name')!r} 不一致"
                )
                continue
        elif json_fields is not None and contract_name not in json_fields:
            errors.append(
                f"{where}: 条件 {key!r} 引用的字段不在 json 契约 字段列表 {sorted(json_fields)} 内"
            )
            continue

        def _check_scalar_value(v: Any, label: str, *, cond_key: str = key) -> None:
            """标量字段的取值检查（marker 枚举成员 / json 字符串）。"""
            if marker_enums is not None:
                if v not in marker_enums:
                    errors.append(
                        f"{where}: 条件 {cond_key!r} 的{label}值 {v!r}"
                        f" 不在契约枚举 {marker_enums} 内"
                    )
            elif not isinstance(v, str):
                errors.append(f"{where}: 条件 {cond_key!r} 的{label}值必须是字符串")

        if is_list_field:
            # 清单字段：必须显式声明清单操作符，裸值 / match / in 一律拒绝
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

        # 标量字段（marker 值 / json 标量）：match / in（或裸值）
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
                    _check_scalar_value(v, "in", cond_key=key)
            continue
        _check_scalar_value(operand, "", cond_key=key)


def _reachable_steps(entry: str, edges: dict[str, set[str]]) -> set[str]:
    """从 entry 出发沿转移图可达的全部步骤（含 entry 自身）。"""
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
    """规则的 to 是否为列表形态（fan-out 判定按语法：数组即算，单元素也算，
    单值字符串简写不算——§4.2.5 第 1 条）。"""
    return isinstance(rule.get("to"), list)


def rule_step_targets(rule: dict[str, Any]) -> list[str]:
    """规则的步骤目标列表（不含 null / "failed" 终态目标；校验保证列表形态
    合法，单值字符串归一为单元素列表）。"""
    to = rule.get("to")
    if isinstance(to, list):
        return [t for t in to if isinstance(t, str)]
    if isinstance(to, str) and to != FAILED_LITERAL:
        return [to]
    return []


def is_fanout_rule(rule: dict[str, Any]) -> bool:
    """fan-out 规则判定（§4.2.5 第 1 / 5 条）：to 为数组即算（单元素也算），
    或声明了 continue（连续评估会产生多命中并集）。"""
    return rule_to_is_list(rule) or bool(rule.get("continue"))


def _pruned_edges(
    rules_by_from: dict[str, list[dict[str, Any]]], removed_steps: set[str]
) -> dict[str, set[str]]:
    """按删除语义移除步骤后的转移图（T2 升级口径，§4.2.5 第 6 条）。

    目标列表包含被删步骤的规则整条移除（目标不可分割）；单目标规则只移除
    该目标（规则保留，但不再产生出边）。
    """
    edges: dict[str, set[str]] = {}
    for from_id, rules in rules_by_from.items():
        for rule in rules:
            targets = rule_step_targets(rule)
            if not targets:
                continue
            if rule_to_is_list(rule):
                if any(t in removed_steps for t in targets):
                    continue  # 整条规则移除
                edges.setdefault(from_id, set()).update(targets)
            else:
                target = targets[0]
                if target in removed_steps:
                    continue
                edges.setdefault(from_id, set()).add(target)
    return edges


def _status_covered_values(when: dict[str, Any]) -> set[str]:
    """单条规则 status 条件覆盖的终态集合（in 展开操作数清单；裸值 / match
    取标量）。与运行期条件求值同口径。"""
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
    """提示级分支出口检查（§4.2.5 第 7 条，不阻断创建）。

    分流目标（fan-out 规则的目标）的可达子图中，存在以下任一情形的步骤时
    给出提示，引导作者把分支出口收敛到四类合法出口（§4.2.1 第 6 点）：
    a) 声明了输出契约条件规则但无 otherwise——条件不命中时可能 no_transition；
    b) 仅有 status 条件规则、未覆盖全部四种终态且无 otherwise——失败 / 取消
       终态可能 no_transition。
    status 条件统一按操作符形态归一（in 展开操作数清单并入覆盖集合，
    裸值 / match 取标量），与运行期求值口径一致。
    """
    steps = body.get("steps") or {}
    transitions = body.get("transitions") or []
    if not isinstance(steps, dict) or not isinstance(transitions, list):
        return []
    rules_by_from: dict[str, list[dict[str, Any]]] = {}
    fanout_targets: set[str] = set()
    for rule in transitions:
        if not isinstance(rule, dict):
            continue
        from_id = rule.get("from")
        if from_id in steps:
            rules_by_from.setdefault(from_id, []).append(rule)
        if is_fanout_rule(rule):
            fanout_targets.update(t for t in rule_step_targets(rule) if t in steps)
    if not fanout_targets:
        return []
    edges = _pruned_edges(rules_by_from, set())
    subgraph: set[str] = set()
    for start in fanout_targets:
        subgraph |= _reachable_steps(start, edges)
    warnings: list[str] = []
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
    return warnings


def _check_key_writers_reachability(
    *,
    entry: str,
    steps: dict[str, dict[str, Any]],
    rules_by_from: dict[str, list[dict[str, Any]]],
    writers: dict[str, list[str]],
    readers: dict[str, list[str]],
    errors: list[str],
) -> None:
    """extra_inputs 的两条静态保证（§8.2 读写）：
    1. 存在性：读取的 key 必须存在同名 artifact 写入声明；
    2. 路径必经：删除该 key 的全部写入步骤后，entry 不可达读取步骤。
    （entry 自身是写入步骤时，任何路径都必经它，第二条天然成立。）

    删除语义（T2 分流升级，§4.2.5 第 6 条）：目标列表包含被删步骤的转移
    规则整条移除（目标不可分割——汇聚步骤必然等到全部分支，删除部分分支
    后其余分支经该规则不可达）；单目标规则只移除该目标。
    """
    for key, reader_steps in readers.items():
        writer_steps = writers.get(key, [])
        if not writer_steps:
            for step_id in reader_steps:
                errors.append(
                    f"步骤 {step_id}: extra_inputs 引用的 key {key!r} 没有任何 artifact 写入声明"
                )
            continue
        if entry in writer_steps:
            continue
        pruned_edges = _pruned_edges(rules_by_from, writer_steps)
        reachable = _reachable_steps(entry, pruned_edges)
        for step_id in reader_steps:
            if step_id in reachable:
                errors.append(
                    f"步骤 {step_id}: 存在绕过 key {key!r} 写入步骤"
                    f"（{', '.join(writer_steps)}）的路径仍可到达本步骤，"
                    f"读取时可能取不到值"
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
    """final_response 校验（§4.2 / §8.2）：
    - 只允许 {"artifact": "<key>"} 形态；
    - key 必须存在写入声明；
    - 删除该 key 的全部写入步骤后，entry 不可达任何成功类终态路径
      （to:null 规则的来源步骤、无转移规则的终态步骤；to:"failed" 不算）。
    删除语义按 T2 升级口径（目标列表规则整条移除，§4.2.5 第 6 条）。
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
        # entry 自身是写入步骤：任何路径都必经它，检查天然成立
        return
    # 成功类终态路径：to:null 规则的来源步骤 + 无转移规则的步骤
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


def validate_template(body: Any) -> None:
    """模板全量静态校验（§8.2）。违例抛 TemplateInvalid（errors 为全部违例说明）。"""
    errors: list[str] = []
    if not isinstance(body, dict):
        raise TemplateInvalid([f"模板必须是 JSON 对象，实际是 {_type_name(body)}"])

    # ---- 模板名（__ 前缀保留给系统隐式模板命名空间） ----
    name = body.get("name")
    if not isinstance(name, str) or name == "":
        errors.append("name 必须是非空字符串")
    elif name.startswith("__"):
        errors.append("name 不允许以 __ 开头（该前缀保留给系统隐式模板）")

    # ---- entry ----
    entry = body.get("entry")

    # ---- 步骤 ----
    steps = body.get("steps")
    if not isinstance(steps, dict) or not steps:
        errors.append("steps 必须是非空对象")
        steps = {}
    elif len(steps) > MAX_STEPS:
        errors.append(f"步骤数不允许超过 {MAX_STEPS}，实际是 {len(steps)}")

    artifact_writers: dict[str, list[str]] = {}  # key → 写入步骤列表
    artifact_owner: dict[str, str] = {}  # key → 首个声明步骤（查重用）
    readers: dict[str, list[str]] = {}  # key → 读取步骤列表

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
        # config 必填且非空
        if _is_blank(step.get("config")):
            errors.append(f"{where}: config 必填且不能是空白")
        # human 步骤不声明 provider / agent / thought_level，只允许 marker 契约
        if step_type == "human":
            for field in ("provider", "agent", "thought_level"):
                if step.get(field) is not None:
                    errors.append(f"{where}: human 步骤不允许声明 {field}")
            output = step.get("output")
            if output is not None and (
                not isinstance(output, dict) or output.get("type") != "marker"
            ):
                errors.append(f"{where}: human 步骤只允许声明 marker 输出契约")
        else:
            # provider 可省略（§4.5：发布时回退会话缺省值，仍缺则发布 400 指名）
            if step.get("provider") is not None and (
                not isinstance(step.get("provider"), str) or step.get("provider") == ""
            ):
                errors.append(f"{where}: provider 必须是非空字符串或省略")
        # 其余可选项的形态检查
        if step.get("agent") is not None and not isinstance(step.get("agent"), str):
            errors.append(f"{where}: agent 必须是字符串或 null")
        if step.get("workdir") is not None and not isinstance(step.get("workdir"), str):
            errors.append(f"{where}: workdir 必须是字符串或 null")
        if step.get("thought_level") is not None and not isinstance(step.get("thought_level"), str):
            errors.append(f"{where}: thought_level 必须是字符串或 null")
        # join：汇聚声明（缺省 all，无需写）；join="any" 自 T3 起交付——
        # 轮内首个 completed 到达即进入（语义校验（entry / 来源数）在转移
        # 图解析完之后统一做）
        join = step.get("join")
        if join is not None and join not in JOIN_VALUES:
            errors.append(f"{where}: join 只允许 {'/'.join(JOIN_VALUES)}，实际是 {join!r}")
        # mode：步骤级执行方式（分流轮的属性；缺省 serial；parallel 自 T3
        # 起交付——该步骤转移评估产生的分流轮内多分支同时在途）
        step_mode = step.get("mode")
        if step_mode is not None and step_mode not in MODE_VALUES:
            errors.append(f"{where}: mode 只允许 {'/'.join(MODE_VALUES)}，实际是 {step_mode!r}")
        # on_human_request：agent 步骤收到 agent 发起的人工请求时的处理方式
        # （缺省 terminate：问题直接作为回复交付给用户，不等待应答；
        #  pause：挂起等待人工应答，同一 turn 从等待处继续）
        mode = step.get("on_human_request")
        if mode is not None:
            if step_type == "human":
                errors.append(f"{where}: human 步骤不允许声明 on_human_request")
            elif mode not in SUPPORTED_ON_HUMAN_REQUEST_MODES:
                errors.append(
                    f"{where}: on_human_request 只允许 "
                    f"{' / '.join(SUPPORTED_ON_HUMAN_REQUEST_MODES)}，实际是 {mode!r}"
                )
        # max_human_requests：同一步骤内允许的人工请求次数（只在 pause 下
        # 有意义——超限后不再等待，直接终止本轮）
        limit = step.get("max_human_requests")
        if limit is not None:
            low, high = MAX_HUMAN_REQUESTS_RANGE
            if step_type == "human":
                errors.append(f"{where}: human 步骤不允许声明 max_human_requests")
            elif not isinstance(limit, int) or isinstance(limit, bool) or not low <= limit <= high:
                errors.append(f"{where}: max_human_requests 必须在 [{low}, {high}] 内")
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
        # 输出契约
        if step.get("output") is not None:
            _validate_output_contract(step["output"], errors, where)
        # artifact 写入声明
        artifact = step.get("artifact")
        if artifact is not None:
            if not isinstance(artifact, dict):
                errors.append(f"{where}: artifact 必须是对象")
            else:
                key = artifact.get("name")
                if not isinstance(key, str) or key == "":
                    errors.append(f"{where}: artifact.name 必须是非空字符串")
                else:
                    if key in artifact_owner:
                        errors.append(
                            f"{where}: artifact.name {key!r} 与步骤"
                            f" {artifact_owner[key]} 重复（key 在模板内必须唯一）"
                        )
                    else:
                        artifact_owner[key] = step_id
                    artifact_writers.setdefault(key, []).append(step_id)
                update_mode = artifact.get("update_mode", "overwrite")
                if update_mode not in UPDATE_MODES:
                    errors.append(
                        f"{where}: artifact.update_mode 只允许"
                        f" {'/'.join(UPDATE_MODES)}，实际是 {update_mode!r}"
                    )
                fmt = artifact.get("format")
                if fmt is not None:
                    _validate_format_schema(fmt, errors, where)
        # extra_inputs 读取声明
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

    # deliverables 必须是已声明的 artifact key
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

    # ---- 转移规则 ----
    transitions = body.get("transitions", [])
    if not isinstance(transitions, list):
        errors.append("transitions 必须是列表")
        transitions = []
    elif len(transitions) > MAX_TRANSITIONS:
        errors.append(f"转移规则数不允许超过 {MAX_TRANSITIONS}，实际是 {len(transitions)}")

    rules_by_from: dict[str, list[dict[str, Any]]] = {}
    edges: dict[str, set[str]] = {}
    fanout_rules: list[tuple[str, dict[str, Any]]] = []  # (from_id, rule) fan-out 规则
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
        # when 条件
        _validate_transition_condition(
            rule.get("when"), from_step=from_step, errors=errors, where=where
        )
        # continue：布尔取值；声明 continue 的规则其 to 不得为 null / "failed"
        # （终态目标与"继续评估"矛盾，§4.2.5 第 2 条）
        continue_flag = rule.get("continue")
        if continue_flag is not None and not isinstance(continue_flag, bool):
            errors.append(f"{where}: continue 必须是布尔值，实际是 {_type_name(continue_flag)}")
        # to 三类取值：单值字符串（简写）/ null / "failed" / 步骤 id 列表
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
            # 目标列表（固定多路）：非空、无重复、不混 null / "failed"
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
        # fan-out 规则登记（目标列表或 continue，按语法口径判定）；
        # continue × 终态目标已被上面的校验拒绝，这里只登记进入步骤的形态
        if is_fanout_rule(rule) and target is not None and target != FAILED_LITERAL:
            fanout_rules.append((from_id, rule))
        # failed 终止的可选 message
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

    # otherwise / always 的结构强制（§4.2.5 第 2 条）：
    # - otherwise 每步骤至多一条且必须位列最后（现行）；
    # - otherwise 上不得声明 continue（必须最后，continue 无意义）；
    # - always 未声明 continue 时其后不得再有任何规则（必命中且终止评估，
    #   其后全部规则永远不会被评估到）；
    # - 声明 always 的步骤不得再声明 otherwise（永假死规则）。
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

    # fan-out 模板必须显式声明 final_response（§4.2.1 第 5 点："最后执行的
    # step"缺省取值在多分支下不明确）
    if fanout_rules and body.get("final_response") is None:
        errors.append(
            "模板存在目标列表 / continue 规则（fan-out），必须显式声明 final_response"
            "（多分支下回复取值不允许缺省）"
        )

    # 同波兄弟读取拒绝（§4.2.5 第 6 条补充）：同一分流轮的目标之间互相
    # extra_inputs 读取——串行下正确性完全依赖 to 声明顺序，直接拒绝；
    # 需要兄弟结果时由汇聚步骤经到达读取。
    # 同波判定（决议 #17）：规则 i、j（i<j）可同命中，当且仅当区间 [i, j)
    # 的规则全部声明 continue。对每条规则 i 取"从 i 出发的连续评估窗口"
    # （i 起连续声明 continue 的最大区间），窗口内全部目标属同一潜在分流轮。
    # otherwise 只在此前无任何命中时才命中，不与前面的规则同轮，窗口在
    # otherwise 处截断。单条目标列表规则本身就是一窗，一并覆盖。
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

    # ---- 图检查：entry 存在、可达终态路径、key 路径必经、final_response ----
    if entry not in steps:
        errors.append(f"entry 引用了未声明的步骤 {entry!r}")
    else:
        # 从 entry 可达至少一个终态路径（无转移规则的步骤、to:null 规则、
        # to:"failed" 规则）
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
        # join 的语义校验（§4.1 T1）：entry 步骤不允许声明；可能来源步骤数
        # （只计 entry 可达的 from，不可达步骤的规则不计——直接计数会虚高）
        # 少于 2 时声明 join 没有意义（等待集合永远只有一条到达）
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
        _check_key_writers_reachability(
            entry=entry,
            steps=steps,
            rules_by_from=rules_by_from,
            writers=artifact_writers,
            readers=readers,
            errors=errors,
        )
        if body.get("final_response") is not None:
            _check_final_response(
                body["final_response"],
                entry=entry,
                steps=steps,
                rules_by_from=rules_by_from,
                writers=artifact_writers,
                errors=errors,
            )

    # ---- 模板级可选项 ----
    timeout = body.get("timeout_seconds")
    if timeout is not None and (
        not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0
    ):
        errors.append("timeout_seconds 必须是正数或 null")
    # max_parallel：单 turn 并发在途 job 上限（T3，§4.3.1；formatter 计入）
    parallel_limit = body.get("max_parallel")
    if parallel_limit is not None:
        low, high = MAX_PARALLEL_RANGE
        if (
            not isinstance(parallel_limit, int)
            or isinstance(parallel_limit, bool)
            or not low <= parallel_limit <= high
        ):
            errors.append(f"max_parallel 必须是 [{low}, {high}] 内的整数")
    # on_abnormal_exit：异常收尾后用户再输入时的处理方式（缺省 restart）
    exit_mode = body.get("on_abnormal_exit")
    if exit_mode is not None and exit_mode not in SUPPORTED_ON_ABNORMAL_EXIT_MODES:
        errors.append(
            f"on_abnormal_exit 只允许 {' / '.join(SUPPORTED_ON_ABNORMAL_EXIT_MODES)}，"
            f"实际是 {exit_mode!r}"
        )
    # parallel × resume 互斥（T3 首版限制，§4.3.4）：多分支同时中断会产生
    # 多个断点，接续语义需要更深设计——静态拒绝；serial 分流模板的接续
    # 照常支持（错误信息指明可改用 restart 或改串行）
    has_parallel_step = any(
        (step or {}).get("mode") == "parallel" for step in steps.values() if isinstance(step, dict)
    )
    if has_parallel_step and exit_mode == ON_ABNORMAL_EXIT_RESUME:
        errors.append(
            'mode="parallel" 的模板暂不支持 on_abnormal_exit="resume"'
            "（多分支同时中断会产生多个断点，接续语义待设计）；"
            '可改用 on_abnormal_exit="restart"，或把分流来源步骤改为 serial'
        )
    # max_resume_depth：接续链长度上限（链上的 turn 个数，含新 turn）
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

    if errors:
        raise TemplateInvalid(errors)
