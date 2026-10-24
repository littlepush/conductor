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


def _validate_transition_condition(
    when: Any,
    *,
    from_step: dict[str, Any],
    errors: list[str],
    where: str,
) -> None:
    """单条转移规则的条件校验：status / output.<名>，或字符串 otherwise。"""
    if when == "otherwise":
        return
    if not isinstance(when, dict):
        errors.append(
            f'{where}: when 只允许 "otherwise" 或对象（status / output.<名> 键），'
            f"实际是 {_type_name(when)}"
        )
        return
    output = from_step.get("output")
    if output is not None and not isinstance(output, dict):
        errors.append(f"{where}: from 步骤的 output 声明必须是对象，其条件无法校验")
        return
    marker_enums: list[str] | None = None
    json_fields: set[str] | None = None
    if isinstance(output, dict):
        if output.get("type") == "marker" and isinstance(output.get("pattern"), str):
            marker_enums = _marker_enum(output["pattern"])
        if output.get("type") == "json" and isinstance(output.get("fields"), list):
            json_fields = _json_field_names(output["fields"])
    for key, value in when.items():
        if key == "status":
            if value not in JOB_TERMINAL_STATUSES:
                errors.append(
                    f"{where}: status 条件只允许 {'/'.join(JOB_TERMINAL_STATUSES)}，"
                    f"实际是 {value!r}"
                )
        elif key.startswith("output."):
            contract_name = key[len("output.") :]
            if output is None:
                errors.append(f"{where}: 条件 {key!r} 引用了输出契约值，但步骤未声明 output 契约")
            elif marker_enums is not None:
                if contract_name != (output or {}).get("name"):
                    errors.append(
                        f"{where}: 条件 {key!r} 的契约名与步骤声明的契约"
                        f" {output.get('name')!r} 不一致"
                    )
                elif value not in marker_enums:
                    errors.append(
                        f"{where}: 条件 {key!r} 的值 {value!r} 不在契约枚举 {marker_enums} 内"
                    )
            elif json_fields is not None:
                if contract_name not in json_fields:
                    errors.append(
                        f"{where}: 条件 {key!r} 引用的字段不在 json 契约"
                        f" 字段列表 {sorted(json_fields)} 内"
                    )
                elif not isinstance(value, str):
                    errors.append(f"{where}: 条件 {key!r} 的值必须是字符串")
        else:
            errors.append(f"{where}: when 的键只允许 status / output.<名>，实际是 {key!r}")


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


def _check_key_writers_reachability(
    *,
    entry: str,
    steps: dict[str, dict[str, Any]],
    edges: dict[str, set[str]],
    writers: dict[str, list[str]],
    readers: dict[str, list[str]],
    errors: list[str],
) -> None:
    """extra_inputs 的两条静态保证（§8.2 读写）：
    1. 存在性：读取的 key 必须存在同名 artifact 写入声明；
    2. 路径必经：删除该 key 的全部写入步骤后，entry 不可达读取步骤。
    （entry 自身是写入步骤时，任何路径都必经它，第二条天然成立。）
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
        # 删除全部写入步骤后做可达性检查
        pruned_edges = {
            step_id: {t for t in targets if t not in writer_steps}
            for step_id, targets in edges.items()
            if step_id not in writer_steps
        }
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
    edges: dict[str, set[str]],
    writers: dict[str, list[str]],
    rules_by_from: dict[str, list[dict[str, Any]]],
    errors: list[str],
) -> None:
    """final_response 校验（§4.2 / §8.2）：
    - 只允许 {"artifact": "<key>"} 形态；
    - key 必须存在写入声明；
    - 删除该 key 的全部写入步骤后，entry 不可达任何成功类终态路径
      （to:null 规则的来源步骤、无转移规则的终态步骤；to:"failed" 不算）。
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
    pruned_edges = {
        step_id: {t for t in targets if t not in writer_steps}
        for step_id, targets in edges.items()
        if step_id not in writer_steps
    }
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
        # join：汇聚声明（缺省 all，无需写）；取值校验在这里，语义校验
        # （entry / 来源数）在转移图解析完之后统一做
        join = step.get("join")
        if join is not None:
            if join not in JOIN_VALUES:
                errors.append(f"{where}: join 只允许 {'/'.join(JOIN_VALUES)}，实际是 {join!r}")
            elif join == "any":
                errors.append(
                    f'{where}: join="any" 属第三层能力（并行），尚未交付，目前只允许 join="all"'
                )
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
        # to 三类取值
        target = rule.get("to", ...)
        if target is ...:
            errors.append(f"{where}: 缺少 to 字段")
        elif target is None or target == FAILED_LITERAL:
            pass  # 成功收尾 / 失败终止
        elif target in steps:
            edges.setdefault(from_id, set()).add(target)
        else:
            errors.append(
                f"{where}: to 只允许已声明步骤 id / null（成功收尾）/"
                f'"failed"（失败终止），实际是 {target!r}'
            )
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

    # otherwise 位置强制：每步骤至多一条，且必须位列该步骤规则的最后一条
    for from_id, rules in rules_by_from.items():
        positions = [i for i, rule in enumerate(rules) if rule.get("when") == "otherwise"]
        if len(positions) > 1:
            errors.append(f"步骤 {from_id}: otherwise 规则至多一条，实际是 {len(positions)} 条")
        for pos in positions:
            if pos != len(rules) - 1:
                errors.append(f"步骤 {from_id}: otherwise 规则必须是该步骤转移规则的最后一条")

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
            edges=edges,
            writers=artifact_writers,
            readers=readers,
            errors=errors,
        )
        if body.get("final_response") is not None:
            _check_final_response(
                body["final_response"],
                entry=entry,
                steps=steps,
                edges=edges,
                writers=artifact_writers,
                rules_by_from=rules_by_from,
                errors=errors,
            )

    # ---- 模板级可选项 ----
    timeout = body.get("timeout_seconds")
    if timeout is not None and (
        not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0
    ):
        errors.append("timeout_seconds 必须是正数或 null")
    # on_abnormal_exit：异常收尾后用户再输入时的处理方式（缺省 restart）
    exit_mode = body.get("on_abnormal_exit")
    if exit_mode is not None and exit_mode not in SUPPORTED_ON_ABNORMAL_EXIT_MODES:
        errors.append(
            f"on_abnormal_exit 只允许 {' / '.join(SUPPORTED_ON_ABNORMAL_EXIT_MODES)}，"
            f"实际是 {exit_mode!r}"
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
