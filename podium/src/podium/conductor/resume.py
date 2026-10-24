"""维度二：异常收尾后的接续（resume）。

turn 在流程没走完时异常收尾（用户取消 / 步骤失败 / 进程重启未完成 /
agent 人工请求收尾）之后，用户在同一个会话里再次输入时，模板可以用
`on_abnormal_exit` 声明这次输入怎么处理：

- `restart`（缺省）：新 turn 从入口步骤从头跑（现状行为，属性不声明时
  行为完全不变）；
- `resume`：新 turn 从断开步骤接着跑，产物与循环预算在接续链上继承。

本模块是接续语义的集中地：属性取值、断开步骤的推导、接续链的读取
（产物 / 转移审计），以及「接续还是重来」的判定。

术语（与设计文档一致）：

- **异常收尾**：turn 在流程未走完时结束，判定见
  `turn_exit.classify_turn_exit`（`to:"failed"` 规则的显式失败终止不在
  其中——那是模板作者显式声明的「此路不通」）；
- **断开步骤**：异常收尾时目标未达成、且尚有后续路径（至少一条声明的
  出向转移）的步骤；目标未达成 = job 失败 / 取消 / 未完成，或 job 完成
  但因人工请求终止（产出只是问题原文，步骤的业务目标没达成）；
- **接续链**：新 turn 的 `resumed_from` 指向上一环 turn，形成的一条链。
  链上最新的 turn 在前。接续链长度 = 链上的 turn 个数（含新 turn），
  模板级上限 `max_resume_depth` 缺省 3，超限按 restart 处理。

用法示例：
    plan, reason = await decide_resume(
        store, template=body, prev_turn=prev_row, new_turn_id=turn_id
    )
    if plan is not None:
        ...  # 从 plan.start_step 起跑，plan.prev_output 是「上一步骤输出」段
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from podium.conductor import artifacts as artifacts_mod
from podium.conductor.turn_exit import ABNORMAL_EXIT_HUMAN_REQUEST, classify_turn_exit

logger = logging.getLogger("podium.resume")

# 模板级属性 on_abnormal_exit 的两种取值
ON_ABNORMAL_EXIT_RESTART = "restart"
ON_ABNORMAL_EXIT_RESUME = "resume"
# 缺省：restart（不声明该属性的模板行为与现状完全一致）
DEFAULT_ON_ABNORMAL_EXIT = ON_ABNORMAL_EXIT_RESTART
# 静态校验按这个集合放行
SUPPORTED_ON_ABNORMAL_EXIT_MODES = (ON_ABNORMAL_EXIT_RESTART, ON_ABNORMAL_EXIT_RESUME)

# 接续链长度上限（模板级可配；缺省 3）
DEFAULT_MAX_RESUME_DEPTH = 3
# 接续链长度上限的取值范围（静态校验按这个范围放行）
MAX_RESUME_DEPTH_RANGE = (1, 10)


def resolve_on_abnormal_exit(template: dict) -> str:
    """模板声明的异常收尾处理方式（缺省 restart）。"""
    mode = template.get("on_abnormal_exit")
    if isinstance(mode, str) and mode:
        return mode
    return DEFAULT_ON_ABNORMAL_EXIT


def resolve_max_resume_depth(template: dict) -> int:
    """模板声明的接续链长度上限（缺省 3）。"""
    value = template.get("max_resume_depth")
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return DEFAULT_MAX_RESUME_DEPTH


@dataclass
class ResumePlan:
    """接续方案：新 turn 从哪个步骤起、「上一步骤输出」段是什么。

    产物与循环预算不在方案里带着——引擎按接续链现读现用，链的构成由
    `turns.resumed_from` 决定（`chain_turn_ids`），方案与实际读取不会
    出偏差。
    """

    start_step: str
    prev_output: str | None = None
    reason: str = ""
    extra_values: dict[str, str] = field(default_factory=dict)
    # 汇聚断点的多来源「上一步骤输出」（T2 分流，§4.4 #21）：按激活登记
    # 重建的到达来源列表（来源步骤名, 输出全文），只含 completed 到达；
    # 长度恰为 1 时走 prev_output（单来源现状格式），为空时整段省略
    upstream_sources: list[tuple[str, str]] = field(default_factory=list)


async def chain_turn_ids(store, turn_id: str) -> list[str]:
    """接续链上的 turn 标识列表（新的在前）。

    顺着 `resumed_from` 往回走；遇到环（数据异常）就停，不死循环。
    """
    result: list[str] = []
    seen: set[str] = set()
    current: str | None = turn_id
    while current and current not in seen:
        seen.add(current)
        result.append(current)
        row = await store.get_turn(current)
        if row is None:
            break
        nxt = row.get("resumed_from")
        current = str(nxt) if nxt else None
    return result


async def rebuild_rule_usage(store, chain: list[str]) -> dict[tuple[str, int], int]:
    """循环预算：按接续链上全部环节的转移审计累计重建。

    计数口径与运行期一致：每条命中且转向步骤的规则各计一次。T2 分流起
    一次评估可能多条规则命中（连续评估），预算从审计明细的逐规则
    matched 标记重建；旧格式明细（无 to 字段）回退到"matched 列 + next_step_id 非空计一次"的现行口径。
    """
    usage: dict[tuple[str, int], int] = {}
    for turn_id in chain:
        for row in await store.list_job_transitions_by_turn(turn_id):
            step_id = str(row.get("step_id") or "")
            matched = row.get("matched")
            try:
                detail = json.loads(row.get("detail_json") or "{}")
            except (json.JSONDecodeError, TypeError):
                detail = {}
            counted = False
            for entry in detail.get("rules") or []:
                if not isinstance(entry, dict) or not entry.get("matched"):
                    continue
                to = entry.get("to")
                # 只有转向步骤的命中消耗预算（to:null / "failed" 不计；
                # to 列表形态非空即转向步骤，同样计一次）
                to_step = (isinstance(to, str) and to != "failed") or (
                    isinstance(to, list) and bool(to)
                )
                if to_step:
                    key = (step_id, int(entry.get("index", 0)))
                    usage[key] = usage.get(key, 0) + 1
                    counted = True
            if not counted and matched is not None and row.get("next_step_id") is not None:
                # 旧格式明细回退：单命中口径
                key = (step_id, int(matched))
                usage[key] = usage.get(key, 0) + 1
    return usage


async def rebuild_iterations(store, chain: list[str]) -> dict[str, int]:
    """各步骤的迭代次数（按接续链上全部环节的 job 行累计，取最大值）。"""
    iterations: dict[str, int] = {}
    for turn_id in chain:
        for job in await store.list_jobs_by_turn(turn_id):
            step_id = str(job.get("step_id") or "")
            iteration = int(job.get("iteration") or 0)
            if step_id and iteration > iterations.get(step_id, 0):
                iterations[step_id] = iteration
    return iterations


def has_outgoing_transition(template: dict, step_id: str) -> bool:
    """该步骤是否还有后续路径（至少一条声明的出向转移）。

    `to: null`（成功收尾）与 `to: "failed"`（失败终止）都不是后续路径；
    to 列表与单值简写统一经 `rule_step_targets` 归一判定（目标列表规则
    同样算出边——扇出来源步骤中断不是终态）。
    """
    steps = template.get("steps") or {}
    # 函数内导入：templates 模块反向引用本模块的常量，顶层导入会成环
    from podium.conductor.templates import rule_step_targets

    for rule in template.get("transitions") or []:
        if not isinstance(rule, dict) or rule.get("from") != step_id:
            continue
        if any(target in steps for target in rule_step_targets(rule)):
            return True
    return False


def goal_reached(job: dict[str, Any], exit_kind: str | None) -> bool:
    """该 job 所在步骤的目标是否达成（断开步骤的判据之一）。

    job 是否 completed 不是判据，目标是否达成为判据：人工请求收尾时
    job 可能是 completed，但产出只是问题原文，步骤的业务目标没达成。
    """
    if exit_kind == ABNORMAL_EXIT_HUMAN_REQUEST:
        return False
    return str(job.get("status") or "") == "completed"


def same_template_snapshot(prev_turn: dict[str, Any], template: dict) -> bool:
    """模板快照是否与上一环 turn 完全一致。

    上一环 turn 行里存的是发布时的模板快照（模板本体 + 版本号）。模板
    被修订过（版本自增）即视为不一致——旧流程不接续，避免快照可复现性
    被破坏。
    """
    raw = prev_turn.get("template_json")
    if not raw:
        return False
    try:
        old = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return False
    if not isinstance(old, dict):
        return False
    return old == template


async def find_disconnected_step(
    store, prev_turn: dict[str, Any], template: dict, exit_kind: str | None
) -> str | None:
    """推导断开步骤（没有则 None = 不可接续）。

    T2 分流扩展（§4.2.4）：断开步骤 = 未完成（目标未达成）的步骤 ∪ 存在
    未消费 pending 激活的目标步骤。后者覆盖"分支间隙中断"——最后一个步骤
    job 已完成评估，但其分流轮里还有未进入的分支激活（voided 忽略），
    流程停在这些分支上，照常可接续，不误判 restart。
    """
    # 1) 未消费 pending 激活的目标（voided 忽略；按登记顺序取第一条可接续的）
    rows = await store.list_job_activations_by_turn(prev_turn["turn_id"])
    for row in rows:
        if row.get("state") != "pending":
            continue
        step_id = str(row.get("target_step_id") or "")
        if step_id and has_outgoing_transition(template, step_id):
            return step_id
    # 2) 既有口径：异常收尾时目标未达成、且尚有后续路径的步骤
    jobs = await store.list_jobs_by_turn(prev_turn["turn_id"])
    if not jobs:
        return None
    step_jobs = [job for job in jobs if job.get("kind") == "step"] or jobs
    last = step_jobs[-1]
    step_id = str(last.get("step_id") or "")
    if not step_id:
        return None
    if not has_outgoing_transition(template, step_id):
        return None
    if goal_reached(last, exit_kind):
        return None
    return step_id


async def missing_extra_keys(store, chain: list[str], template: dict, step_id: str) -> list[str]:
    """断开步骤声明的产物 key 里，接续链上没有值的那些。

    静态校验保证「路径必经」（写入步骤在必经路径上），接续场景下该保证
    依然成立（模板结构未变，写入者在本模板内，只是实际执行发生在链上的
    前一个 turn）。这里是运行期的防御检查：某个声明的 key 在链上确实
    没有值时，接续条件不满足，按 restart 处理。
    """
    step = (template.get("steps") or {}).get(step_id) or {}
    missing: list[str] = []
    for key in step.get("extra_inputs") or []:
        if await artifacts_mod.read_artifact_chain(store, chain, str(key)) is None:
            missing.append(str(key))
    return missing


async def entering_upstream_sources(store, chain: list[str], step_id: str) -> list[tuple[str, str]]:
    """进入断开步骤的到达来源列表（多来源「上一步骤输出」重建，§4.4 #21）。

    在接续链上找指向断开步骤的激活登记（voided 忽略），按进入边界取最近
    一轮进入（同一 turn 内取最大 wave_seq 的那组激活——汇聚步骤多次进入
    时，历史到达不再重复渲染）；来源 job 的最终输出只保留 completed 到达
    （失败 / 取消到达不渲染，与运行期口径一致）。来源步骤名取 job 行的
    step_id。最近一轮到达全部为失败 / 取消时以空列表收口（不穿透到更早的
    turn——更早的进入轮是历史，不属于本次进入的输入）；链上完全没有指向
    行时回退转移审计（T1 之前的旧数据没有激活登记行），仍无则返回空列表
    ——该段整段省略。
    """
    sources: list[tuple[str, str]] = []
    saw_pointing = False
    for turn_id in chain:
        rows = await store.list_job_activations_by_turn(turn_id)
        pointing = [
            row
            for row in rows
            if row.get("target_step_id") == step_id and row.get("state") != "voided"
        ]
        if not pointing:
            continue
        saw_pointing = True
        latest_wave = max(row["wave_seq"] for row in pointing)
        batch = [row for row in pointing if row["wave_seq"] == latest_wave]
        for row in batch:
            job_id = row.get("source_job_id")
            if not job_id:
                continue
            job = await store.get_job(str(job_id))
            if job is None or job.get("status") != "completed":
                continue
            text = await store.get_job_response_text(turn_id, str(job_id))
            if text is not None:
                sources.append((str(job.get("step_id") or ""), text))
        # 只取最近一个有指向行的 turn（不穿透到更早的 turn——历史进入轮
        # 不属于本次进入的输入）
        break
    if saw_pointing:
        # 最近一轮进入的到达全部为失败 / 取消：不渲染该段
        return sources
    # 回退（T1 之前的旧数据没有激活登记行）：按转移审计取"转向断开步骤"
    # 的来源 job 输出，单来源
    for turn_id in chain:
        rows = await store.list_job_transitions_by_turn(turn_id)
        for row in reversed(rows):
            if row.get("next_step_id") != step_id:
                continue
            job_id = row.get("from_job_id")
            if not job_id:
                continue
            text = await store.get_job_response_text(turn_id, str(job_id))
            if text is not None:
                return [("", text)]
    return []


async def decide_resume(
    store,
    *,
    template: dict,
    prev_turn: dict[str, Any] | None,
    new_turn_id: str,
) -> tuple[ResumePlan | None, str]:
    """判定这次新输入是接续还是重来。

    返回 (方案, 说明)。方案为 None 表示按 restart 处理（说明里写清原因，
    便于排障）。触发条件（全部满足才接续，任一不满足即按 restart 处理）：

    1. 模板声明 `on_abnormal_exit: "resume"`；
    2. 会话内最近一个 turn 是异常收尾；
    3. 存在断开步骤（目标未达成且尚有出向转移）；
    4. 模板快照与上一环 turn 完全一致；
    5. 接续链长度未超上限；
    6. 断开步骤声明的产物 key 在链上都有值（防御性检查）。
    """
    if resolve_on_abnormal_exit(template) != ON_ABNORMAL_EXIT_RESUME:
        return None, "模板没有声明 on_abnormal_exit=resume"
    if not prev_turn:
        return None, "会话里没有上一环 turn"
    exit_kind = classify_turn_exit(prev_turn)
    if exit_kind is None:
        return None, "上一环 turn 不是异常收尾"
    if not same_template_snapshot(prev_turn, template):
        return None, "模板快照与上一环 turn 不一致（模板已修订）"
    chain = await chain_turn_ids(store, prev_turn["turn_id"])
    limit = resolve_max_resume_depth(template)
    prospective_length = len(chain) + 1
    if prospective_length > limit:
        return None, (f"接续链长度超上限：接上后链上有 {prospective_length} 个 turn，上限 {limit}")
    step_id = await find_disconnected_step(store, prev_turn, template, exit_kind)
    if step_id is None:
        return None, "上一环 turn 没有可接续的断开步骤"
    missing = await missing_extra_keys(store, chain, template, step_id)
    if missing:
        return None, f"断开步骤声明的产物 {', '.join(missing)} 在接续链上没有值"
    upstream_sources = await entering_upstream_sources(store, chain, step_id)
    if len(upstream_sources) == 1:
        prev_output: str | None = upstream_sources[0][1]
        upstream_sources = []
    else:
        prev_output = None
    extra_values: dict[str, str] = {}
    step = (template.get("steps") or {}).get(step_id) or {}
    for key in step.get("extra_inputs") or []:
        content = await artifacts_mod.read_artifact_chain(store, chain, str(key))
        if content is not None:
            extra_values[str(key)] = content
    reason = f"从断开步骤 {step_id} 接续（上一环 turn {prev_turn['turn_id']}）"
    logger.info("turn %s 判定为接续：%s", new_turn_id, reason)
    return (
        ResumePlan(
            start_step=step_id,
            prev_output=prev_output,
            reason=reason,
            extra_values=extra_values,
            upstream_sources=upstream_sources,
        ),
        reason,
    )
