"""编排引擎：单 turn 多 agent 调度状态机（设计文档 §4.2 / §4.3 / §4.4 / §6）。

一个编排 turn = 「四段拼接 → 逐步调度 → 契约提取 → 转移评估 → 终态判定」
的循环：

- **逐步调度**：按转移规则依次进入步骤，每步一个 step job（conversation
  槽位 = step id，同槽位跨 job 续接 agent 会话）；声明 format 的步骤在
  job 完成后追加 formatter job（kind=formatter，槽位 <step_id>__formatter）；
- **上下文拼接**：四段式（renderer），「上一步骤输出」= 触发转移的来源
  job 的最终 assistant 消息全文；extra_inputs 按 key 读取产物注入第四段；
- **转移评估**：规则按声明顺序逐条判定（条件等值 + 循环预算），首条命中
  即生效；每次评估记 job_transitions 审计行，与本次命中产生的激活登记行
  （job_activations，T1 汇聚的登记结构）在同一事务内提交；无命中 →
  no_transition 失败；
- **终态判定**：to=null 成功收尾（回复按 final_response 计算）/ to=failed
  失败终止（terminated）/ 终态步骤完成即收尾；用户取消 → cancelled；
- **超时**：步骤级（timeout_seconds，取消当前 job，转移可按 cancelled
  路由）与 turn 级（模板 timeout_seconds，整条流程总时长上限 →
  turn_timeout）；取消传播：用户取消当前 job 后剩余步骤不再执行。

执行体是注入的 runner（JobRunner 协议：async run_job(ctx, retry_decider=…)
→ JobOutcome），测试可注入脚本化替身做全矩阵单测。

用法示例：
    engine = Engine(store=store, bus=bus, runner=runner, manager=manager)
    await engine.run_turn(turn_id=..., session_id=..., template=body,
                          workdir=..., prompt_blocks=[...],
                          default_provider=...)
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
from typing import Any

from podium.bus import Bus
from podium.conductor import artifacts as artifacts_mod
from podium.conductor.contracts import (
    STEP_CORRECTION_HINT,
    append_contract,
    condition_matches,
    extract_output,
    parse_json_block,
)
from podium.conductor.human_request import (
    HUMAN_REQUEST_STOP_REASON,
    ON_HUMAN_REQUEST_TERMINATE,
    WAIT_KIND_DECLARED,
    declared_waiting_request,
    question_reply,
)
from podium.conductor.jobs import ActiveTurn
from podium.conductor.renderer import (
    PROMPT_ASSEMBLY_ERROR,
    PromptAssemblyError,
    annotate_same_names,
    ensure_prompt_size,
    render_bridge_sections,
    render_formatter_prompt,
    render_step_prompt,
)
from podium.conductor.resume import ResumePlan
from podium.conductor.resume import chain_turn_ids as resume_chain_turn_ids
from podium.conductor.resume import rebuild_iterations as resume_rebuild_iterations
from podium.conductor.resume import rebuild_rule_usage as resume_rebuild_rule_usage
from podium.conductor.templates import DEFAULT_MAX_PARALLEL, rule_step_targets
from podium.ids import new_job_id, now_ts
from podium.serializers import job_to_api, turn_to_api
from podium.store import Store
from podium.textutil import attachment_hint_blocks

logger = logging.getLogger("podium.engine")

# formatter 格式修复重跑的纠正提示权威措辞（§4.4.4；{reason} 为具体校验错误）
FORMATTER_CORRECTION_HINT = (
    "你上一次输出的格式化结果不符合要求（失败原因：{reason}），请重新输出，"
    "并确保以 ```json 围栏代码块结尾、块内为符合要求的结果本身。"
)
# job 的非终态集合（等待执行 / 执行中）
JOB_NONTERMINAL = ("pending", "running")

# 激活登记的状态枚举（建表即定义；voided 自 T2 分流起使用）
ACTIVATION_PENDING = "pending"  # 已登记未进入
ACTIVATION_ENTERED = "entered"  # 已进入执行
ACTIVATION_VOIDED = "voided"  # 作废（T2 起使用）


class ActivationLedger:
    """激活登记的内存镜像（数据库 job_activations 是权威，T1 汇聚建立）。

    激活（activation）= 一次转移命中后"进入步骤 X"的一条登记：来源 job、
    轮编号、状态。T2 分流起，等待判定由引擎按"前向口径"实现
    （`Engine._entry_satisfied`）：不存在已激活但尚未完成转移评估、且其
    预算内规则指向该步骤的其它步骤时，等待集合即完整。本镜像只负责状态
    与登记顺序的内存视图（渲染所需的到达载荷由引擎的 arrivals 表维护）。
    """

    def __init__(self) -> None:
        self._items: dict[int, dict] = {}  # activation_id → 登记项

    def register(self, activation_id: int, *, wave_seq: int, target: str, state: str) -> None:
        """登记一条激活（与数据库写入同点调用）。"""
        self._items[activation_id] = {
            "activation_id": activation_id,
            "wave_seq": wave_seq,
            "target": target,
            "state": state,
        }

    def mark(self, activation_id: int, state: str) -> None:
        """更新一条激活的状态（进入步骤时 pending → entered；失败终止时
        队列摘除 pending → voided）。"""
        item = self._items.get(activation_id)
        if item is not None:
            item["state"] = state

    def wait_set(self, step_id: str) -> list[dict]:
        """步骤 X 的等待集合：指向 X 的全部激活（按登记顺序）。"""
        return [item for item in self._items.values() if item["target"] == step_id]

    def pending_items(self) -> list[dict]:
        """全部仍处 pending 的激活（失败终止时队列摘除 voided 用）。"""
        return [item for item in self._items.values() if item["state"] == ACTIVATION_PENDING]


class OrchestrationHandle:
    """一次编排的运行句柄：用户取消标记（取消传播 §4.2）+ 上下文登记。

    用户取消（cancel API）置位 user_cancel_requested；引擎在当前 job 终态
    后检查——置位即不再评估转移、不再进入后续步骤，turn 终态 cancelled。
    步骤级超时（job cancelled）不经此标记，转移规则可按 status=cancelled
    路由（§4.8）。deadline_exceeded 是 turn 级超时标记（总时长上限）：
    置位后引擎同样停止推进，turn 终态 failed(turn_timeout)。
    contexts 登记本编排创建的全部 job 上下文（终态时统一释放令牌 / 活跃
    映射）。
    """

    def __init__(self) -> None:
        self.user_cancel_requested = False
        self.deadline_exceeded = False
        self.contexts: list[ActiveTurn] = []


def blocks_to_user_text(blocks: list[dict]) -> str:
    """prompt 块 → 「用户输入」段文本（§4.1：text 原样 + resource_link 渲染
    为 file:/// 路径行）。"""
    lines: list[str] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            lines.append(str(block.get("text", "")))
        elif block.get("type") == "resource_link":
            uri = str(block.get("uri", ""))
            lines.append(uri if uri.startswith("file://") else f"file://{uri}")
    return "\n".join(line for line in lines if line)


def merge_usage(*usages: dict | None) -> dict | None:
    """用量合并（§4.8：token 数 / 成本按数值键累加；非数值键后者覆盖）。"""
    result: dict | None = None
    for usage in usages:
        if not usage:
            continue
        if result is None:
            result = dict(usage)
            continue
        for key, value in usage.items():
            if isinstance(value, (int, float)) and isinstance(result.get(key), (int, float)):
                result[key] = result[key] + value
            else:
                result[key] = value
    return result


class Engine:
    """编排状态机：步骤推进、转移评估、产物与格式化、终态判定。"""

    def __init__(self, *, store: Store, bus: Bus, runner, manager=None) -> None:
        self._store = store
        self._bus = bus
        self._runner = runner
        self._manager = manager
        # human 步骤的提交等待器（job_id → (turn_id, Future)；提交端点
        # resolve，C5 §4.10.2）。T3 按 job 存放：两个分支同时 pause 时各自
        # 等待、各自应答。恢复场景等待器不存在，提交端点转 resume 路径。
        self._human_waiters: dict[str, tuple[str, asyncio.Future]] = {}

    # ---- 人工输入等待（C5 / T3 多在途） ----

    def resolve_human_input(self, turn_id: str, payload: dict, job_id: str | None = None) -> bool:
        """提交端点唤醒在途等待。返回 False = 该 turn 没有在途等待器
        （进程重启后的提交走 resume 路径）。

        T3：等待器按 job 存放（两个分支同时等待人工提交时各自等待、各自
        应答）；给出 job_id 时精确唤醒该 job 的等待器，否则唤醒该 turn 的
        唯一等待器（单等待场景与既有行为一致）。"""
        target_job_id = job_id
        if target_job_id is None:
            candidates = [jid for jid, (tid, _) in self._human_waiters.items() if tid == turn_id]
            if len(candidates) != 1:
                return False
            target_job_id = candidates[0]
        entry = self._human_waiters.get(target_job_id)
        if entry is None or entry[0] != turn_id or entry[1].done():
            return False
        entry[1].set_result(payload)
        return True

    def has_human_waiter(self, turn_id: str) -> bool:
        """该 turn 是否存在在途的 human 等待器（resume 接管判定用）。"""
        return any(
            tid == turn_id and not future.done() for tid, future in self._human_waiters.values()
        )

    def abandon_human_waiters(self, turn_id: str) -> None:
        """放弃该 turn 的全部等待（turn 级超时终止等待用）：以 None 唤醒
        （T3 多播：并行分支可能同时有多个等待器）。"""
        for tid, future in list(self._human_waiters.values()):
            if tid == turn_id and not future.done():
                future.set_result(None)

    def cancel_human_wait(self, turn_id: str) -> bool:
        """取消 API 触发的等待终止（C5 §4.10.3）：以 None 哨兵唤醒该 turn
        的全部等待器。

        引擎侧以守卫式 update 落 job cancelled 并按 user_cancel_requested
        收口 turn；若提交已并发落定（job 已 completed）则本调用无效果。
        返回是否有在途等待器被唤醒。
        """
        woke = False
        for tid, future in list(self._human_waiters.values()):
            if tid == turn_id and not future.done():
                future.set_result(None)
                woke = True
        return woke

    def abandon_human_waiter(self, turn_id: str) -> None:
        """兼容别名（单数命名的历史调用点）：同 abandon_human_waiters。"""
        self.abandon_human_waiters(turn_id)

    # ---- 对外入口 ----

    async def run_turn(
        self,
        *,
        turn_id: str,
        session_id: str,
        template: dict,
        workdir: str,
        prompt_blocks: list[dict],
        default_provider: str | None,
        handle: OrchestrationHandle | None = None,
        resume_job_id: str | None = None,
        bridge: dict | None = None,
        resume_plan: ResumePlan | None = None,
    ) -> None:
        """驱动一个编排 turn 到终态（由 TurnManager 的任务调用，单一出口兜底）。

        handle 由发布方（TurnManager）创建并挂在占位上下文上——发布与引擎
        启动之间的取消空窗经它闭合（P2：占位 ctx 无句柄则此窗口取消无效）。
        resume_job_id（C5）：进程重启后从 waiting_human 的已提交 job 继续
        （转移评估接续，不重放已执行步骤）。
        resume_plan（维度二）：异常收尾后的接续方案——从断开步骤起跑，
        产物与循环预算按接续链继承。
        """
        if handle is None:
            handle = OrchestrationHandle()
        try:
            await self._run(
                handle,
                turn_id=turn_id,
                session_id=session_id,
                template=template,
                workdir=workdir,
                prompt_blocks=prompt_blocks,
                default_provider=default_provider,
                resume_job_id=resume_job_id,
                bridge=bridge,
                resume_plan=resume_plan,
            )
        except Exception as exc:  # noqa: BLE001 - 引擎内部异常兜底：turn 必达终态
            logger.exception("编排 turn %s 引擎异常", turn_id)
            await self._finalize_turn(
                handle=handle,
                turn_id=turn_id,
                session_id=session_id,
                status="failed",
                error_code="engine_error",
                error_message=str(exc)[:4096],
                jobs=[],
                template=template,
            )

    # ---- 主循环 ----

    async def resume_turn(
        self,
        *,
        turn_id: str,
        session_id: str,
        template: dict,
        workdir: str,
        prompt_blocks: list[dict],
        default_provider: str | None,
        resume_job_id: str,
        handle: OrchestrationHandle | None = None,
    ) -> None:
        """进程重启后从已提交的 waiting_human job 接续（C5 §4.10.3）。

        状态从库内重建：jobs / 迭代 / seq / 循环预算（转移审计）；
        不重放已执行步骤，直接进入该 job 的转移评估与后续推进。
        """
        await self.run_turn(
            turn_id=turn_id,
            session_id=session_id,
            template=template,
            workdir=workdir,
            prompt_blocks=prompt_blocks,
            default_provider=default_provider,
            resume_job_id=resume_job_id,
            handle=handle,
        )

    # ---- 主循环 ----

    async def _run(
        self,
        handle: OrchestrationHandle,
        *,
        turn_id: str,
        session_id: str,
        template: dict,
        workdir: str,
        prompt_blocks: list[dict],
        default_provider: str | None,
        resume_job_id: str | None = None,
        bridge: dict | None = None,
        resume_plan: ResumePlan | None = None,
    ) -> None:
        steps: dict = template.get("steps", {})
        rules_by_from: dict[str, list[dict]] = {}
        for rule in template.get("transitions", []):
            rules_by_from.setdefault(rule.get("from"), []).append(rule)
        user_text = blocks_to_user_text(prompt_blocks)
        seq_box = {"value": 0}
        iterations: dict[str, int] = {}
        rule_usage: dict[tuple[str, int], int] = {}
        # 激活登记计数：wave_seq 为轮编号（T2 口径：轮仅由分流评估创建，
        # 单目标到达归属来源 job 所在轮；entry 首 job 为 wave 0）、
        # activation seq 为登记顺序；接续场景从库内重建
        wave_box = {"value": 0}
        activation_seq_box = {"value": 0}
        ledger = ActivationLedger()
        jobs: list[dict] = []  # 已执行 job 行（usage 汇总与 final_response 缺省取值）
        # 接续链（新的在前）：普通 turn 只有它自己；接续 turn 是整条链。
        # 产物读取、append 累积、循环预算重建都按这条链来。
        chain: list[str] = await resume_chain_turn_ids(self._store, turn_id)

        # ---- T2/T3 调度状态（§4.2.3 / §4.3.2） ----
        # 就绪队列：未进入激活（含入口起始项 / 接续起跑项），按激活顺序排列；
        # 取用为扫描式（跳过未就绪的激活，禁止严格队首）
        queue: list[dict] = []
        # 到达载荷：step → [到达]（来源步骤、来源 job 终态、输出全文、来源
        # 迭代号），按到达登记顺序；步骤进入时整组消费（跨轮合并一次进入）
        arrivals: dict[str, list[dict]] = {}
        # 已激活但尚未完成转移评估的步骤集合（前向 join 等待判定的口径）
        active_steps: set[str] = set()
        # 轮收尾判定：出现过成功终结（to:null 命中或终态步骤完成）
        success_seen = False
        # T3 运行集合：在途分支任务 → 分支信息（item / 轮 / 取消标记 / 当前 jctx）
        running: dict[asyncio.Task, dict] = {}
        # 轮的执行方式与轮的父子关系（子树取消的依据）：
        # wave_modes[wave] = 该轮所属来源步骤的 mode（parallel / serial）；
        # wave_parent[子轮] = 产生它的评估所在轮（source_wave）
        wave_modes: dict[int, str] = {}
        wave_parent: dict[int, int | None] = {}
        # 已被取消的轮（join=any 触发的同轮 / 子树取消；取消的轮不再准入）
        cancelled_waves: set[int] = set()
        # 在途进程登记（turn 级超时的多播终止用；分支结束自行摘除）
        live_ctxs: list[ActiveTurn] = []
        # 模板级并发上限（§4.3.1：1–8，缺省 3；formatter 计入——分支任务
        # 存活期间其 step 与 formatter job 都占一个在途名额）
        try:
            max_parallel = int(template.get("max_parallel") or DEFAULT_MAX_PARALLEL)
        except (TypeError, ValueError):
            max_parallel = DEFAULT_MAX_PARALLEL

        async def _fail(code: str, message: str) -> None:
            await self._finalize_turn(
                handle=handle,
                turn_id=turn_id,
                session_id=session_id,
                status="failed",
                error_code=code,
                error_message=message,
                jobs=jobs,
                template=template,
                chain=chain,
            )

        async def _void_remaining_queue() -> None:
            """失败 / 死锁终止时，把队列里未进入的激活登记为 voided。"""
            for item in queue:
                activation_id = item["activation_id"]
                if activation_id is None:
                    continue
                ledger.mark(activation_id, ACTIVATION_VOIDED)
                await self._store.update_job_activation_state(activation_id, ACTIVATION_VOIDED)
            queue.clear()

        def _points_to(source_step: str, target_step: str) -> bool:
            """source_step 的预算内规则是否指向 target_step（前向判定的出边）。"""
            for index, rule in enumerate(rules_by_from.get(source_step, [])):
                used = rule_usage.get((source_step, index), 0)
                if used >= rule.get("max_loops", 3):
                    continue  # 预算耗尽的规则视为不可命中，不算出边
                if target_step in rule_step_targets(rule):
                    return True
            return False

        def _entry_satisfied(item: dict) -> bool:
            """前向 join 等待判定（§4.2.3）：不存在已激活但尚未完成转移评估
            的步骤 S（S ≠ 本步骤）其预算内规则指向本步骤。

            join=any 触发的进入项（force_ready）跳过前向等待——首个 completed
            到达即进入。只查当前在途 / 未进入步骤的静态出边，不做全图可达性
            计算；兄弟分支完成评估后即不再阻塞。
            """
            if item.get("force_ready"):
                return True
            step_id = item["step"]
            for source in active_steps:
                if source == step_id:
                    continue
                if _points_to(source, step_id):
                    return False
            return True

        def _take_entry_sources(step_id: str) -> tuple[str | None, list[tuple[str, str]] | None]:
            """步骤进入时消费其全部到达，返回 (单来源输出, 多来源列表)。

            - 恰 1 个 completed 到达：单来源现状格式（与存量模板字节级一致）；
            - 多个 completed 到达：多来源列表，同名来源小节带迭代号（仅同名
              时追加，如 plan（第 2 次））；
            - 0 个 completed 到达（全部到达为失败 / 取消）：两者皆 None，
              第二段整段省略（同入口省略规则，不留空标题）。
            """
            reached = arrivals.pop(step_id, [])
            completed = [a for a in reached if a["status"] == "completed"]
            if not completed:
                return None, None
            if len(completed) == 1:
                return completed[0]["output"], None
            named = [(a["source_step"], a["output"]) for a in completed]
            return None, annotate_same_names(named)

        def _step_mode(step_id: str) -> str:
            """步骤声明的执行方式（缺省 serial）。"""
            return (steps.get(step_id) or {}).get("mode") or "serial"

        def _wave_descendants(wave: int) -> set[int]:
            """轮及其全部子轮（子树取消的作用域，§4.3.2 取消作用域 a）。"""
            result = {wave}
            frontier = [wave]
            while frontier:
                current = frontier.pop()
                for child, parent in wave_parent.items():
                    if parent == current and child not in result:
                        result.add(child)
                        frontier.append(child)
            return result

        def _cancel_branch(info: dict) -> None:
            """取消一个在途分支：置取消标记并终止其当前进程（step 或
            formatter 的 baton）。分支协程在 job 对账落库后按标记收尾，
            不做转移评估、不产出新激活。

            人工步骤没有进程（分支任务停在等待人工提交的 future 上）：
            以 None 唤醒该分支 job 的等待器（等待器按 job 存放），让分支
            协程走到对账收口，否则失败快速终止 / join=any 同轮取消 /
            人工 terminate 收尾会被这个永不返回的等待卡死（决议 #16 a：
            子树递归取消覆盖子树内的等待）。"""
            info["ctl"]["cancelled"] = True
            jctx = info.get("jctx")
            if jctx is not None:
                if jctx.process is not None and jctx.process.returncode is None:
                    jctx.process.terminate()
                if jctx.job_id is not None:
                    entry = self._human_waiters.get(jctx.job_id)
                    if entry is not None and not entry[1].done():
                        entry[1].set_result(None)

        async def _void_queue_item(item: dict) -> None:
            activation_id = item["activation_id"]
            if activation_id is None:
                return
            ledger.mark(activation_id, ACTIVATION_VOIDED)
            await self._store.update_job_activation_state(activation_id, ACTIVATION_VOIDED)

        async def _cancel_round_siblings(keep_item: dict, wave: int) -> None:
            """join=any 触发进入后的同轮取消（§4.3.2 / 决议 #16）：
            a) 取消作用域 = 本轮各分支及其子轮整棵子树；
            b) 已被其它汇聚消费 / 进入的到达不追回（声明了 join 的在途汇聚
               照常执行，不在取消范围）；
            c) 跨轮指向同一步骤的 pending 到达作废（voided），来源分支不取消；
            d) serial 轮同样适用（队列摘除登记 voided）。"""
            waves = _wave_descendants(wave)
            cancelled_waves.update(waves)
            remaining: list[dict] = []
            for other in queue:
                if other is keep_item:
                    remaining.append(other)
                    continue
                if other["wave_seq"] in waves or other["step"] == keep_item["step"]:
                    await _void_queue_item(other)  # 同波兄弟 / 跨轮 pending 作废
                else:
                    remaining.append(other)
            queue[:] = remaining
            for task, info in running.items():
                if task.done():
                    continue
                if info["wave"] in waves and (steps.get(info["step"]) or {}).get("join") is None:
                    _cancel_branch(info)

        async def _run_branch(
            item: dict,
            merged_ids: tuple[int, ...],
            entry_prev_output: str | None,
            entry_upstream: list[tuple[str, str]] | None,
            info: dict,
            *,
            branch_resume_job: str | None = None,
            apply_bridge: bool = False,
        ) -> dict:
            """执行一个分支：进入步骤 → job 执行（含格式化与产物写入）→
            转移评估。返回分支结果（targets / waves / finish 等），turn 终态
            判定与激活登记归调度循环（§4.3.2 运行集合 + 完成事件驱动）。"""
            current_step = item["step"]
            extracted_output = None
            prev_output: str | None = None
            human_request: dict | None = None
            branch_ctxs: list[ActiveTurn] = []
            try:
                if branch_resume_job is not None:
                    # ---- C5 恢复：已提交的 human job 直接进入共享收尾 ----
                    job_row = jobs[-1]
                    job_id = branch_resume_job
                    status = job_row["status"]
                    prev_output = await self._job_response_text(turn_id, job_id)
                    extracted_output = (
                        json.loads(job_row["output_json"]) if job_row["output_json"] else None
                    )
                elif steps[current_step].get("type") == "human":
                    # ---- human 步骤（§4.10）：不 spawn，等待人工提交 ----
                    step = steps[current_step]
                    seq_box["value"] += 1
                    seq = seq_box["value"]
                    iterations[current_step] = iterations.get(current_step, 0) + 1
                    job_id = new_job_id()
                    now = now_ts()
                    # jobs.provider 恒有值（NOT NULL）：human 不声明 provider，
                    # 落会话缺省 provider（无则空串，仅作存储占位）
                    human_provider = default_provider or ""
                    await self._store.insert_job(
                        job_id=job_id,
                        turn_id=turn_id,
                        session_id=session_id,
                        kind="step",
                        step_id=current_step,
                        iteration=iterations[current_step],
                        seq=seq,
                        provider=human_provider,
                        agent=None,
                        workdir=step.get("workdir") or workdir,
                        conversation=current_step,
                        thought_level=None,
                        prompt_json="（人工确认节点：等待人工经 human-input 端点提交）",
                        status="waiting_human",
                        created_at=now,
                        # 等待类型：declared = 模板声明的人工步骤等待
                        # （没有进程，可跨重启保持；§4.4 的两类等待之一）。
                        # 请求原文同 agent_question 路径写进
                        # waiting_request_json（title = 步骤 config 摘要、
                        # options = marker 枚举），客户端据此渲染完整横幅；
                        # 见 human_request.declared_waiting_request
                        wait_kind=WAIT_KIND_DECLARED,
                        waiting_request_json=json.dumps(
                            declared_waiting_request(step), ensure_ascii=False
                        ),
                    )
                    # turn 保持 running（§4.10.3：等待期间会话占用语义）
                    await self._store.update_turn(turn_id, status="running")
                    jctx = ActiveTurn(
                        turn_id=turn_id,
                        session_id=session_id,
                        provider=human_provider,
                        agent=None,
                        workdir=step.get("workdir") or workdir,
                        prompt_blocks=[],
                        token=secrets.token_urlsafe(32),
                        created_at=now,
                        job_id=job_id,
                        job_provider=human_provider,
                        conversation=current_step,
                        orchestration=handle,
                    )
                    handle.contexts.append(jctx)
                    info["jctx"] = jctx
                    branch_ctxs.append(jctx)
                    live_ctxs.append(jctx)
                    if self._manager is not None:
                        self._manager.adopt_job_context(jctx)
                    await self._publish_job_frame(job_id)
                    # 进入补标记（job 行已创建，进入失败不会再发生）
                    await _mark_entered(item, merged_ids)
                    # 等待人工提交（步骤级 timeout_seconds 到点 → job
                    # cancelled，转移可按 status=cancelled 路由；turn 级超时
                    # 由外层 deadline 处理，等待以 None 唤醒后按标记收口）
                    payload = await self._wait_human_submit(
                        handle, turn_id, job_id, step.get("timeout_seconds")
                    )
                    if payload is None:
                        # 等待被终止（取消 API / 轮取消 / turn 级超时唤醒）：
                        # 守卫式落 cancelled——若提交已并发落定则按 completed 继续
                        applied = await self._store.cancel_waiting_human_job(
                            job_id, finished_at=now_ts()
                        )
                        if applied:
                            await self._publish_job_frame(job_id)
                    job_row = await self._store.get_job(job_id)
                    if job_row is not None:
                        jobs.append(job_row)
                    status = job_row["status"] if job_row else "failed"
                    prev_output = await self._job_response_text(turn_id, job_id)
                    if status == "completed":
                        # 契约值以 job 落定的 output_json 为准（提交端点为唯一
                        # 写入方，避免双权威）；内存侧供转移评估读取
                        extracted_output = (
                            json.loads(job_row["output_json"])
                            if job_row is not None and job_row["output_json"]
                            else None
                        )
                        jctx.extracted_output = extracted_output

                else:
                    # ---- agent 步骤 ----
                    step = steps[current_step]
                    provider = step.get("provider") or default_provider
                    if not provider:
                        return _branch_result(
                            item,
                            current_step,
                            "failed",
                            None,
                            None,
                            finish=(
                                "failed",
                                "provider_missing",
                                f"步骤 {current_step} 无法解析出 provider",
                            ),
                        )
                    seq_box["value"] += 1
                    seq = seq_box["value"]
                    iterations[current_step] = iterations.get(current_step, 0) + 1

                    # ---- 四段拼接（入口步骤省略「上一步骤输出」段，§4.1） ----
                    extra: list[tuple[str, str]] = []
                    missing_key = None
                    for key in step.get("extra_inputs") or []:
                        # 产物按接续链读取：接续链内的产物跨 turn 继承
                        # （普通 turn 的链只有它自己，行为不变）
                        content = await artifacts_mod.read_artifact_chain(self._store, chain, key)
                        if content is None:
                            # 静态校验保证不会发生；运行期防御（§4.4.6）
                            missing_key = key
                            break
                        extra.append((key, content))
                    if missing_key is not None:
                        return _branch_result(
                            item,
                            current_step,
                            "failed",
                            None,
                            None,
                            finish=(
                                "failed",
                                "artifact_missing",
                                f"步骤 {current_step} 读取产物 {missing_key!r} 时不存在",
                            ),
                        )
                    # C6 编排切换桥接：仅入口步骤第一个 job 消费一次
                    bridge_text = None
                    if apply_bridge:
                        bridge_text = render_bridge_sections(
                            prev_response=bridge.get("prev_response"),
                            history_url=bridge.get("history_url", ""),
                        )
                    prompt = render_step_prompt(
                        user_input=user_text,
                        config=str(step.get("config", "")),
                        previous_output=entry_prev_output,
                        upstream_sources=entry_upstream,
                        extra_inputs=extra,
                        bridge_text=bridge_text,
                    )
                    # 契约追加文本同受 1 MiB 拼接上限约束（§4.1 长度保护）
                    prompt = append_contract(prompt, step.get("output"))
                    # W3 附件路径拼接：附加段作为独立文本块追加在初始块列表
                    # 之后（由 turn 原始块里的 file:// resource_link 生成；
                    # 无附件时等价于现状的单文本块列表）。附加段只随初始块
                    # 列表下发——格式修复重跑的纠正提示（prompt_blocks 整替换
                    # 为 STEP_CORRECTION_HINT）与 formatter 提示词均不附加
                    job_prompt_blocks = [
                        {"type": "text", "text": prompt},
                        *attachment_hint_blocks(prompt_blocks),
                    ]
                    # 长度保护覆盖完整下发内容（§4.1）：prompt 文本 + 附加段
                    # 合计超 1 MiB 按 prompt_assembly_error 失败，不截断
                    try:
                        ensure_prompt_size(
                            "".join(str(b.get("text", "")) for b in job_prompt_blocks)
                        )
                    except PromptAssemblyError as exc:
                        return _branch_result(
                            item,
                            current_step,
                            "failed",
                            None,
                            None,
                            finish=("failed", PROMPT_ASSEMBLY_ERROR, str(exc)),
                        )

                    # ---- job 行与执行上下文 ----
                    job_id = new_job_id()
                    now = now_ts()
                    await self._store.insert_job(
                        job_id=job_id,
                        turn_id=turn_id,
                        session_id=session_id,
                        kind="step",
                        step_id=current_step,
                        iteration=iterations[current_step],
                        seq=seq,
                        provider=provider,
                        agent=step.get("agent"),
                        workdir=step.get("workdir") or workdir,
                        conversation=current_step,
                        thought_level=step.get("thought_level"),
                        prompt_json=json.dumps(job_prompt_blocks, ensure_ascii=False),
                        status="pending",
                        created_at=now,
                    )
                    jctx = ActiveTurn(
                        turn_id=turn_id,
                        session_id=session_id,
                        provider=provider,
                        agent=step.get("agent"),
                        workdir=step.get("workdir") or workdir,
                        prompt_blocks=job_prompt_blocks,
                        token=secrets.token_urlsafe(32),
                        created_at=now,
                        thought_level=step.get("thought_level"),
                        job_id=job_id,
                        job_provider=provider,
                        conversation=current_step,
                        orchestration=handle,
                    )
                    handle.contexts.append(jctx)
                    info["jctx"] = jctx
                    branch_ctxs.append(jctx)
                    live_ctxs.append(jctx)
                    if self._manager is not None:
                        self._manager.adopt_job_context(jctx)
                    await self._publish_job_frame(job_id)
                    # 进入补标记（补充登记 C：job 行已创建后才标 entered）
                    await _mark_entered(item, merged_ids)

                    # ---- 执行（含契约驱动的同 job 格式修复重跑，§4.3） ----
                    watermark = {"count": 0}
                    decider = self._make_step_decider(
                        turn_id=turn_id,
                        step_id=current_step,
                        step=step,
                        jctx=jctx,
                        watermark=watermark,
                    )
                    outcome = await self._run_with_step_timeout(
                        jctx, decider, step.get("timeout_seconds")
                    )
                    # 人工请求收尾标记（terminate 决定下发后由 baton_ws 写入；
                    # baton 收到决定才会收尾，故此处取值必定已定）
                    human_request = jctx.human_request
                    job_row = await self._store.get_job(job_id)
                    if job_row is not None:
                        jobs.append(job_row)
                    status = job_row["status"] if job_row else outcome.status
                    extracted_output = jctx.extracted_output
                    prev_output = await self._job_response_text(turn_id, job_id)

                # ---- job 终态后的收口判定 ----
                if info["ctl"]["cancelled"]:
                    # 分支被轮取消（join=any 同轮取消 / 失败快速终止）：
                    # 不做转移评估、不产出新激活（取消的分支到此收尾）
                    return _branch_result(
                        item, current_step, status, job_id, prev_output, skipped=True
                    )
                if handle.user_cancel_requested:
                    return _branch_result(
                        item,
                        current_step,
                        status,
                        job_id,
                        prev_output,
                        human_request=human_request,
                        extracted=extracted_output,
                        finish=("__cancel__",),
                    )
                if handle.deadline_exceeded:
                    return _branch_result(
                        item,
                        current_step,
                        status,
                        job_id,
                        prev_output,
                        human_request=human_request,
                        extracted=extracted_output,
                        finish=("__deadline__",),
                    )
                if human_request is not None and human_request.get("action") == (
                    ON_HUMAN_REQUEST_TERMINATE
                ):
                    # 人工请求收尾（terminate）：优先于 job 状态判定（agent
                    # 收到终止错误码后崩溃时问题依然要交付）；不做转移评估、
                    # 不写产物——收口归调度循环（其余分支一并终止）
                    return _branch_result(
                        item,
                        current_step,
                        status,
                        job_id,
                        prev_output,
                        human_request=human_request,
                        extracted=extracted_output,
                    )
                if status != "completed":
                    # job 失败 / 取消 / 错误 → 转移评估（status 条件可路由）；
                    # 不写产物（产物只属于完成的步骤）
                    result = await self._evaluate_transition(
                        turn_id=turn_id,
                        session_id=session_id,
                        from_step=current_step,
                        from_job_id=job_id,
                        job_status=status,
                        extracted=None,
                        rules=rules_by_from.get(current_step, []),
                        rule_usage=rule_usage,
                        source_wave=item["wave_seq"],
                        wave_box=wave_box,
                        activation_seq_box=activation_seq_box,
                        ledger=ledger,
                    )
                    result.update(
                        {
                            "step": current_step,
                            "wave": item["wave_seq"],
                            "status": status,
                            "job_id": job_id,
                            "prev_output": prev_output,
                            "iteration": iterations.get(current_step, 1),
                            "human_request": human_request,
                            "skipped": False,
                        }
                    )
                    return result
                result = await self._run_completed_path(
                    turn_id=turn_id,
                    session_id=session_id,
                    template=template,
                    workdir=workdir,
                    default_provider=default_provider,
                    step=steps[current_step],
                    current_step=current_step,
                    job_id=job_id,
                    status=status,
                    extracted_output=extracted_output,
                    prev_output=prev_output,
                    iteration=iterations[current_step],
                    rules=rules_by_from.get(current_step, []),
                    rule_usage=rule_usage,
                    source_wave=item["wave_seq"],
                    wave_box=wave_box,
                    activation_seq_box=activation_seq_box,
                    ledger=ledger,
                    seq_box=seq_box,
                    jobs=jobs,
                    chain=chain,
                    orchestration=handle,
                    info=info,
                    branch_ctxs=branch_ctxs,
                    live_ctxs=live_ctxs,
                )
                result.setdefault("step", current_step)
                result["wave"] = item["wave_seq"]
                result["status"] = status
                result["job_id"] = job_id
                result["prev_output"] = prev_output
                result["iteration"] = iterations.get(current_step, 1)
                result["human_request"] = human_request
                result["skipped"] = False
                return result
            finally:
                for ctx in branch_ctxs:
                    if ctx in live_ctxs:
                        live_ctxs.remove(ctx)

        def _branch_result(
            item: dict,
            step: str,
            status: str,
            job_id: str | None,
            prev_output: str | None,
            *,
            human_request: dict | None = None,
            extracted: dict | None = None,
            skipped: bool = False,
            finish: tuple | None = None,
        ) -> dict:
            """分支结果的统一骨架（无激活产出）。"""
            return {
                "step": step,
                "wave": item["wave_seq"],
                "status": status,
                "job_id": job_id,
                "prev_output": prev_output,
                "iteration": 0,
                "human_request": human_request,
                "skipped": skipped,
                "finish": finish,
                "success": False,
                "targets": [],
                "waves": {},
                "activation_ids": [],
                "extracted_output": extracted,
            }

        async def _mark_entered(item: dict, merged_ids: tuple[int, ...]) -> None:
            """进入补标记（补充登记 C：挪到 job 行创建之后——进入失败
            （provider_missing 等）时激活保持 pending，不被标成已执行）。
            合并消费的同步骤激活一并标记。"""
            ids: list[int] = []
            if item["activation_id"] is not None:
                ids.append(item["activation_id"])
            ids.extend(merged_ids)
            for activation_id in ids:
                ledger.mark(activation_id, ACTIVATION_ENTERED)
                await self._store.update_job_activation_state(activation_id, ACTIVATION_ENTERED)

        def _admit() -> bool:
            """准入扫描：从就绪队列取第一条可进入的激活并入运行集合。

            - 前向等待判定满足（join=any 触发项直接就绪）；
            - serial 轮保持一次一支（运行集合为空才准入，T2 行为逐字保持）；
            - parallel 轮受 max_parallel 限制（formatter 计入——分支任务
              存活期间占名额）；
            - 同步骤重入排队：该步骤已有在途 job 时排队等它完成（§4.3.2）。
            """
            for index, item in enumerate(queue):
                step = item["step"]
                # 已取消的轮不再准入（force_ready 的 any 触发项除外：它就是
                # 触发取消后保留进入的那一项）
                if item["wave_seq"] in cancelled_waves and not item.get("force_ready"):
                    continue
                if not _entry_satisfied(item):
                    continue
                # join=any：没有 completed 到达时不准入（全部到达均失败 /
                # 取消的清台交给 _void_any_all_failed，否则 X 会在等待集合
                # 完整后被误准入，决议 #2）
                if (steps.get(step) or {}).get("join") == "any" and not any(
                    a["status"] == "completed" for a in (arrivals.get(step) or [])
                ):
                    continue
                wave = item["wave_seq"]
                mode = wave_modes.get(wave, "serial")
                if mode == "parallel":
                    if len(running) >= max_parallel:
                        continue
                elif running:
                    continue  # serial 轮：全空才进入
                if any(
                    (not task.done()) and info["step"] == step for task, info in running.items()
                ):
                    continue  # 同步骤重入排队
                # 就绪：消费该步骤的全部队列项（跨轮合并一次进入）与到达
                queue.pop(index)
                merged_ids = tuple(
                    q["activation_id"]
                    for q in queue
                    if q["step"] == step and q["activation_id"] is not None
                )
                queue[:] = [q for q in queue if q["step"] != step]
                entry_prev_output, entry_upstream = _take_entry_sources(step)
                info: dict = {
                    "item": item,
                    "step": step,
                    "wave": wave,
                    "ctl": {"cancelled": False},
                    "jctx": None,
                }
                task = asyncio.get_running_loop().create_task(
                    _run_branch(
                        item,
                        merged_ids,
                        entry_prev_output,
                        entry_upstream,
                        info,
                        branch_resume_job=item.get("resume_job"),
                        apply_bridge=item.pop("apply_bridge", False),
                    )
                )
                running[task] = info
                return True
            return False

        async def _void_any_all_failed() -> bool:
            """join=any 的全失败到达清台（§4.3.2 / 决议 #2）：等待集合完整且
            全部到达均非 completed 时，X 的 pending 激活作废（voided）并转入
            轮收尾判定——否则 X 的激活永远停在 pending，会误触死锁防护。"""
            changed = False
            for item in list(queue):
                step = item["step"]
                if (steps.get(step) or {}).get("join") != "any":
                    continue
                if not _entry_satisfied(item):
                    continue
                reached = arrivals.get(step) or []
                if any(a["status"] == "completed" for a in reached):
                    continue
                for other in [q for q in queue if q["step"] == step]:
                    await _void_queue_item(other)
                queue[:] = [q for q in queue if q["step"] != step]
                arrivals.pop(step, None)
                changed = True
            return changed

        async def _drive() -> None:
            """调度循环（§4.3.2 运行集合 + 完成事件驱动）：
            收割完成分支 → 登记激活 / 触发 any → 准入 → 等待完成事件；
            无在途且无准入时按轮收尾判定或死锁防护收口（§4.2.3）。"""
            nonlocal success_seen
            halt: dict | None = None  # 首个定局的终态（首发分支优先）
            activation_rows: list[dict] = []
            start_step: str = template["entry"]
            resume_job = None
            if resume_job_id is not None:
                # C5 恢复：从已提交的 waiting_human job 接续（转移评估起，
                # 不重放）
                resume_row = await self._store.get_job(resume_job_id)
                start_step = resume_row["step_id"]
                jobs.extend(await self._store.list_jobs_by_turn(turn_id))
                seq_box["value"] = max((j["seq"] for j in jobs), default=0)
                resume_job = resume_job_id
            if resume_plan is not None:
                # 维度二接续：从断开步骤起跑；「上一步骤输出」段按激活登记
                # 重建（多来源列表或单来源输出，断开步骤是入口步骤时无来源，
                # 该段整段省略）
                start_step = resume_plan.start_step
            if resume_job is not None or resume_plan is not None:
                # 迭代次数与循环预算按接续链重建（链上全部环节累计）
                iterations.update(await resume_rebuild_iterations(self._store, chain))
                rule_usage.update(await resume_rebuild_rule_usage(self._store, chain))
                # 激活登记计数按本 turn 已有行重建（接续的后续转移命中接着
                # 写行）；旧 run 未消费 pending 激活的目标会作为断开步骤
                # （resume.py 扩展），起跑后照常进入调度队列
                activation_rows = await self._store.list_job_activations_by_turn(turn_id)
                wave_box["value"] = max((row["wave_seq"] for row in activation_rows), default=0)
                activation_seq_box["value"] = len(activation_rows)
            # 旧 run 未消费的 pending 激活（§4.2.4 / 决议 #21）：维度二按
            # 接续链查各环 turn、C5 按本 turn，按（链上位置从旧到新、turn 内
            # seq）全部重建进就绪队列（voided / entered 不算）
            stale_pending: list[dict] = []
            if resume_job is not None or resume_plan is not None:
                for stale_turn_id in reversed(chain):
                    rows = (
                        activation_rows
                        if stale_turn_id == turn_id
                        else await self._store.list_job_activations_by_turn(stale_turn_id)
                    )
                    stale_pending.extend(row for row in rows if row["state"] == ACTIVATION_PENDING)
            # 起始项入队（入口步骤 / 接续起跑步骤）：无激活登记；接续起跑
            # 步骤沿用其激活行的轮编号（含旧 run 的 pending 激活行），普通
            # 入口为 wave 0
            start_wave = 0
            for row in reversed(activation_rows + stale_pending):
                if row["target_step_id"] == start_step and row["state"] in (
                    ACTIVATION_PENDING,
                    ACTIVATION_ENTERED,
                ):
                    start_wave = row["wave_seq"]
                    break
            wave_modes.setdefault(start_wave, "serial")
            start_item: dict = {
                "activation_id": None,
                "step": start_step,
                "wave_seq": start_wave,
                "apply_bridge": bridge is not None,
            }
            if resume_job is not None:
                start_item["resume_job"] = resume_job
            queue.append(start_item)
            if resume_plan is not None and (
                resume_plan.upstream_sources or resume_plan.prev_output is not None
            ):
                sources = resume_plan.upstream_sources or [("", resume_plan.prev_output or "")]
                arrivals[start_step] = [
                    {
                        "source_step": name,
                        "status": "completed",
                        "output": text,
                        "iteration": 1,
                    }
                    for name, text in sources
                ]
            # 旧 pending 激活全部恢复（决议 #21：就绪队列与等待集合按激活
            # 登记重建）：起跑步骤的旧激活行由起始项消费（补标 entered，
            # 不重复入队）；其余目标按恢复顺序入队，并按来源 job 回查登记
            # 到达载荷与激活集合（前向 join 等待判定的口径）
            for row in stale_pending:
                target = row["target_step_id"]
                source_job = (
                    await self._store.get_job(row["source_job_id"])
                    if row["source_job_id"]
                    else None
                )
                wave_modes.setdefault(
                    row["wave_seq"],
                    _step_mode(str((source_job or {}).get("step_id") or "")),
                )
                # 已知近似（T3 交接）：激活登记没有持久化轮的父子关系，
                # 恢复重建时子轮的父轮记 None——serial+any+嵌套分流接续后
                # 若再触发子树取消，取消范围不含这些失联的子轮（结果仍
                # 正确收口，只是取消范围不全）；见计划文档「已知近似」R2/R5
                wave_parent.setdefault(row["wave_seq"], None)
                if target == start_step:
                    # 起跑步骤的旧激活行由起始项消费：补标 entered，避免
                    # 再次接续时误判为未消费
                    await self._store.update_job_activation_state(row["id"], ACTIVATION_ENTERED)
                    continue
                ledger.register(
                    row["id"],
                    wave_seq=row["wave_seq"],
                    target=target,
                    state=ACTIVATION_PENDING,
                )
                queue.append(
                    {
                        "activation_id": row["id"],
                        "step": target,
                        "wave_seq": row["wave_seq"],
                    }
                )
                active_steps.add(target)
                source_output = (
                    await self._store.get_job_response_text(row["turn_id"], row["source_job_id"])
                    if row["source_job_id"]
                    else None
                )
                arrivals.setdefault(target, []).append(
                    {
                        "source_step": str((source_job or {}).get("step_id") or ""),
                        "status": str((source_job or {}).get("status") or "completed"),
                        "output": source_output,
                        "iteration": int((source_job or {}).get("iteration") or 1),
                    }
                )

            while True:
                # ---- 推进前检查（P2：取消 / 超时空窗闭合——到点恰在两 job
                # 之间时，下一个 job 不再 spawn） ----
                if halt is None and handle.user_cancel_requested:
                    halt = {"kind": "cancel"}
                if halt is None and handle.deadline_exceeded:
                    halt = {"kind": "deadline"}
                # ---- 收割已完成的分支（完成事件驱动） ----
                done_tasks = [task for task in running if task.done()]
                if done_tasks:
                    for task in done_tasks:
                        info = running.pop(task)
                        result = task.result()
                        active_steps.discard(result["step"])
                        if result["skipped"]:
                            continue  # 被取消的分支：不登记、不定局
                        if halt is not None:
                            continue  # 终局已定：剩余结果只收尾不登记
                        if (
                            result.get("human_request") is not None
                            and result["human_request"].get("action") == ON_HUMAN_REQUEST_TERMINATE
                        ):
                            # 人工请求收尾（terminate）：本轮结束，turn 终态 =
                            # completed + stop_reason=human_request（无错误码），
                            # 回复 = 问题原文——final_response 规则在该
                            # stop_reason 下不适用（提问的步骤没达成目标，
                            # 不写产物、不做转移评估；其余分支一并收口）
                            await _void_remaining_queue()
                            for other_info in running.values():
                                _cancel_branch(other_info)
                            halt = {"kind": "human", "result": result}
                            continue
                        finish = result["finish"]
                        if finish is not None and finish[0] == "__branch_cancelled__":
                            # 分支被轮取消（join=any 同轮取消）：按
                            # skipped 收尾，不定局、不登记
                            continue
                        if finish is not None:
                            # 失败终结（to:"failed" / no_transition / 产物与
                            # 格式化阶段失败）或终态步骤的非成功终态：立即
                            # 收口——队列剩余未进入激活登记 voided，其余在途
                            # 分支取消（失败快速终止，§4.3.2）
                            await _void_remaining_queue()
                            for other_info in running.values():
                                _cancel_branch(other_info)
                            if finish[0] == "__cancel__":
                                halt = {"kind": "cancel"}
                            elif finish[0] == "__deadline__":
                                halt = {"kind": "deadline"}
                            elif finish[0] == "failed":
                                message = finish[2]
                                if (
                                    finish[1] == "terminated"
                                    and wave_modes.get(result["wave"], "serial") == "parallel"
                                ):
                                    # 并行轮：错误信息标明首发分支（§4.3.2）
                                    prefix = f"分支 {result['step']} 触发失败终止"
                                    message = f"{prefix}：{message}" if message else prefix
                                halt = {"kind": "failed", "code": finish[1], "message": message}
                            else:  # ("status", 终态)——终态步骤 job 非 completed
                                halt = {"kind": "status", "status": finish[1]}
                            continue
                        if result["success"]:
                            # 成功终结（to:null 命中或终态步骤完成）：登记后
                            # 继续推进——分流模板里单个分支走到成功终态不再
                            # 单独决定 turn 终态（轮收尾判定，§4.2.3）
                            success_seen = True
                        for target, activation_id in zip(  # B905
                            result["targets"], result["activation_ids"], strict=True
                        ):
                            wave = result["waves"][target]
                            if wave != result["wave"] and wave not in wave_modes:
                                # 新轮：执行方式继承来源步骤的 mode（§4.3.1
                                # 轮的执行方式声明在步骤级），并登记轮的父子
                                # 关系（子树取消的作用域依据）
                                wave_modes[wave] = _step_mode(result["step"])
                                wave_parent[wave] = result["wave"]
                            new_item = {
                                "activation_id": activation_id,
                                "step": target,
                                "wave_seq": wave,
                            }
                            queue.append(new_item)
                            arrivals.setdefault(target, []).append(
                                {
                                    "source_step": result["step"],
                                    "status": result["status"],
                                    "output": result["prev_output"],
                                    "iteration": result["iteration"],
                                }
                            )
                            active_steps.add(target)
                            if (steps.get(target) or {}).get("join") == "any" and result[
                                "status"
                            ] == "completed":
                                # join=any：轮内首个 completed 到达即进入，
                                # 同轮其余分支取消（§4.3.2）
                                new_item["force_ready"] = True
                                await _cancel_round_siblings(new_item, wave)
                    continue
                if halt is not None:
                    # 终局已定：等剩余分支收尾（对账落库必须完成），随后落
                    # turn 终态
                    if running:
                        await asyncio.gather(*running, return_exceptions=True)
                        for task in list(running):
                            info = running.pop(task)
                            active_steps.discard(info["step"])
                        continue
                    if halt["kind"] == "cancel":
                        await self._finalize_turn(
                            handle=handle,
                            turn_id=turn_id,
                            session_id=session_id,
                            status="cancelled",
                            jobs=jobs,
                            template=template,
                        )
                    elif halt["kind"] == "deadline":
                        await _fail(
                            "turn_timeout",
                            f"编排 turn 超过总时长上限（{template.get('timeout_seconds')}s）",
                        )
                    elif halt["kind"] == "failed":
                        await _fail(halt["code"], halt["message"])
                    elif halt["kind"] == "status":
                        await self._finalize_turn(
                            handle=handle,
                            turn_id=turn_id,
                            session_id=session_id,
                            status=halt["status"],
                            jobs=jobs,
                            template=template,
                        )
                    else:  # human：人工请求收尾（回复 = 问题原文）
                        request = halt["result"]["human_request"]
                        await self._finalize_turn(
                            handle=handle,
                            turn_id=turn_id,
                            session_id=session_id,
                            status="completed",
                            stop_reason=HUMAN_REQUEST_STOP_REASON,
                            response_text=await self.human_request_reply(
                                turn_id, halt["result"]["job_id"], request
                            ),
                            jobs=jobs,
                            template=template,
                        )
                    return
                # ---- 准入：运行集合补入 ----
                if _admit():
                    continue
                if running:
                    # 有在途分支、暂无可准入激活：等待任一分支完成（串行 /
                    # 并行同构；human 等待同样发生在分支任务内部）
                    await asyncio.wait(set(running), return_when=asyncio.FIRST_COMPLETED)
                    continue
                # ---- 无在途分支、无可准入激活 ----
                if self.has_human_waiter(turn_id):  # pragma: no cover - 防御
                    await asyncio.sleep(0.02)
                    continue
                if await _void_any_all_failed():
                    continue
                if queue:
                    # 死锁防护（显式前提已满足：无在途 job 含 formatter——
                    # running 为空；无等待人工应答的 job——human 等待发生在
                    # 分支任务内部）：互相等待环终结（§4.2.3 / §4.3.2）
                    waiting_desc = []
                    for item in queue:
                        blockers = sorted(
                            s
                            for s in active_steps
                            if s != item["step"] and _points_to(s, item["step"])
                        )
                        waiting_desc.append(
                            f"{item['step']}（等待 {'/'.join(blockers)} 的转移评估）"
                            if blockers
                            else f"{item['step']}（无可见阻塞来源，疑似等待环）"
                        )
                    await _void_remaining_queue()
                    await _fail(
                        "join_deadlock",
                        "分流分支互相等待、无法推进：" + "；".join(waiting_desc),
                    )
                    return
                # 队列已清空：按轮收尾判定收尾（§4.2.3）——出现过成功终结且
                # 无失败终结（失败终结已即时收口，走不到这里）
                if success_seen:
                    await self._finalize_turn(
                        handle=handle,
                        turn_id=turn_id,
                        session_id=session_id,
                        status="completed",
                        jobs=jobs,
                        template=template,
                    )
                    return
                await _fail(
                    "no_transition",
                    "分流轮内未出现任何成功终结，turn 按失败收尾",
                )
                return

        turn_timeout = template.get("timeout_seconds")
        drive_task = asyncio.get_running_loop().create_task(_drive())
        if not turn_timeout:
            await drive_task
            return
        # turn 级超时（§4.8）：等待总时长上限；到点后置标记并终止全部在途
        # baton 进程（T3 多播：运行集合内全部 step 与 formatter 进程，§4.3.3），
        # 引擎在当前各 job 对账完成后停止推进——不取消引擎协程本身
        # （run_job 被取消会丢失对账落库）。
        # human 等待同样以 None 唤醒（§4.10.3：turn 级超时对
        # waiting_human 照常生效）。
        done, _ = await asyncio.wait({drive_task}, timeout=turn_timeout)
        if drive_task in done:
            return
        handle.deadline_exceeded = True
        self.abandon_human_waiters(turn_id)
        for jctx in list(live_ctxs):
            proc = jctx.process
            if proc is not None and proc.returncode is None:
                proc.terminate()
        await drive_task

    # ---- 人工输入等待（C5） ----

    async def _wait_human_submit(
        self, handle, turn_id: str, job_id: str, timeout_seconds
    ) -> dict | None:
        """等待 human 步骤的人工提交。

        返回提交载荷（{"text", "verdict"}）；None = 等待被终止（步骤级超时
        → job 已落 cancelled；取消 / 轮取消 / turn 级超时 → 由调用方按句柄
        标记收口）。T3：等待器按 job 存放。
        """
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self._human_waiters[job_id] = (turn_id, future)
        try:
            if timeout_seconds:
                try:
                    # shield：超时竞争失败（提交已落定）时结果仍可经 future 取回
                    return await asyncio.wait_for(asyncio.shield(future), timeout=timeout_seconds)
                except TimeoutError:
                    applied = await self._store.cancel_waiting_human_job(
                        job_id, finished_at=now_ts()
                    )
                    if applied:
                        await self._publish_job_frame(job_id)
                        return None  # 超时收口（job 已 cancelled）
                    # 未生效：提交已并发落定 → 忽略超时，按提交结果继续
                    return await future
            return await future
        finally:
            self._human_waiters.pop(job_id, None)

    async def _job_response_text(self, turn_id: str, job_id: str) -> str | None:
        """job 的最终 response 全文。

        agent 步骤取最终 assistant 消息；human 步骤（§4.10.3）取其物化记录
        （role=user、origin=human 的归因消息）。
        """
        return await self._store.get_job_response_text(turn_id, job_id)

    # ---- 执行与格式化 ----

    async def _run_with_step_timeout(self, jctx, decider, timeout_seconds):
        """执行一个 job；步骤级超时（§4.8）终止进程走既有取消通道（job
        cancelled 可被转移条件路由），不取消执行协程（对账落库必须完成）。"""
        task = asyncio.get_running_loop().create_task(
            self._runner.run_job(jctx, retry_decider=decider)
        )
        if not timeout_seconds:
            return await task
        done, _ = await asyncio.wait({task}, timeout=timeout_seconds)
        if task in done:
            return task.result()
        # 超时：终止当前 baton 进程（SIGTERM 优雅取消），等对账自然收口
        if jctx.process is not None and jctx.process.returncode is None:
            jctx.process.terminate()
        return await task

    def _make_step_decider(self, *, turn_id, step_id, step, jctx, watermark):
        """step job 的格式修复重跑判定（§4.3：C1 retry_decider 的 C3 接线）。

        每次 _execute_once 结束后调用：取本 job 本轮新增的最终 assistant
        消息做确定性提取；失败 → 纠正提示增量下发（ctx.prompt_blocks 替换为
        纠正提示，同槽位续接）并要求同 job 重跑；预算耗尽 → job 落
        failed(output_format_error)。
        """
        output_spec = step.get("output")
        allowed = step.get("format_retries", 1)

        async def decide(c) -> bool:
            messages = await self._store.list_job_messages(turn_id, jctx.job_id, role="assistant")
            new_messages = messages[watermark["count"] :]
            watermark["count"] = len(messages)
            if not output_spec:
                return False
            if not new_messages:
                reason = "本轮执行无最终 assistant 消息"
            else:
                try:
                    extracted = extract_output(output_spec, new_messages[-1]["content_text"])
                except ValueError as exc:
                    reason = str(exc)
                else:
                    jctx.extracted_output = extracted
                    await self._store.update_job(
                        jctx.job_id,
                        output_json=json.dumps(extracted, ensure_ascii=False),
                    )
                    return False
            if c.format_retry_count >= allowed:
                await self._store.update_job(
                    jctx.job_id,
                    status="failed",
                    error_code="output_format_error",
                    error_message=f"步骤 {step_id} 契约解析失败：{reason}",
                )
                return False
            # 纠正提示增量下发（不重发四段完整 prompt，§4.3(2)）
            c.prompt_blocks = [{"type": "text", "text": STEP_CORRECTION_HINT}]
            await self._append_prompt_history(jctx.job_id, STEP_CORRECTION_HINT)
            return True

        return decide

    async def _run_formatter(
        self,
        *,
        turn_id,
        session_id,
        step_id,
        step,
        template,
        workdir,
        default_provider,
        orchestration,
        info,
        branch_ctxs,
        live_ctxs,
        response_text,
        iteration,
        seq_box,
        jobs,
    ) -> tuple[str | None, str | None]:
        """formatter job（§4.4.3）：response + 格式化要求 + 指令 → 解析校验。

        返回 (格式化结果 JSON 文本, None) 或 (None, 失败原因)。失败（解析 /
        校验耗尽、formatter 执行失败）由调用方转 turn failed(format_failed)
        ——formatter 失败不走转移规则（§4.4.4 有意设计）；formatter 执行
        期间的取消 / turn 级超时经句柄标记上报，由调度循环统一收口（优先于
        format_failed）。T3：formatter job 属于所在分支，计入 max_parallel
        的在途合计（分支任务存活期间占名额）；info 传入用于把 formatter 的
        执行上下文回写到分支信息——分支取消（失败快速终止 / join=any 同轮
        取消）时终止的才是 formatter 进程（设计 §4.3.2：取消其余在途分支
        含其格式化执行）。
        """
        format_spec = step.get("artifact", {}).get("format", {})
        fmt_config = template.get("formatter") or {}
        # provider 三级回退与步骤同款（§4.5：jobs.provider 恒有值）
        provider = fmt_config.get("provider") or step.get("provider") or default_provider
        agent = fmt_config.get("agent")
        prompt = render_formatter_prompt(response_text=response_text, format_spec=format_spec)
        job_id = new_job_id()
        seq_box["value"] += 1
        await self._store.insert_job(
            job_id=job_id,
            turn_id=turn_id,
            session_id=session_id,
            kind="formatter",
            step_id=step_id,
            iteration=iteration,
            seq=seq_box["value"],
            provider=provider,
            agent=agent,
            workdir=step.get("workdir") or workdir,
            conversation=f"{step_id}__formatter",
            thought_level=None,
            prompt_json=prompt,
            status="pending",
            created_at=now_ts(),
        )
        jctx = ActiveTurn(
            turn_id=turn_id,
            session_id=session_id,
            provider=provider,
            agent=agent,
            workdir=step.get("workdir") or workdir,
            prompt_blocks=[{"type": "text", "text": prompt}],
            token=secrets.token_urlsafe(32),
            created_at=now_ts(),
            job_id=job_id,
            job_provider=provider,
            conversation=f"{step_id}__formatter",
            orchestration=orchestration,
        )
        orchestration.contexts.append(jctx)
        branch_ctxs.append(jctx)
        live_ctxs.append(jctx)
        # 回写分支信息：取消路径按 info["jctx"] 终止当前进程（formatter
        # 在途时它就是 formatter 的上下文）
        info["jctx"] = jctx
        if self._manager is not None:
            self._manager.adopt_job_context(jctx)
        await self._publish_job_frame(job_id)
        watermark = {"count": 0}
        parsed_holder: dict = {}

        async def decide(c) -> bool:
            messages = await self._store.list_job_messages(turn_id, job_id, role="assistant")
            new_messages = messages[watermark["count"] :]
            watermark["count"] = len(messages)
            reason: str | None
            if not new_messages:
                reason = "formatter 执行无最终 assistant 消息"
            else:
                try:
                    parsed = parse_json_block(new_messages[-1]["content_text"])
                    error = artifacts_mod.check_format_value(format_spec, parsed)
                    if error is not None:
                        reason = error
                    else:
                        parsed_holder["value"] = parsed
                        return False
                except ValueError as exc:
                    reason = str(exc)
            # formatter 的修复重跑预算与步骤 format_retries 共用（§4.4.4 同机制）
            allowed = step.get("format_retries", 1)
            if c.format_retry_count >= allowed:
                await self._store.update_job(
                    job_id,
                    status="failed",
                    error_code="format_failed",
                    error_message=f"步骤 {step_id} 的格式化结果不符合要求：{reason}",
                )
                return False
            hint = FORMATTER_CORRECTION_HINT.format(reason=reason)
            c.prompt_blocks = [{"type": "text", "text": hint}]
            await self._append_prompt_history(job_id, hint)
            return True

        outcome = await self._runner.run_job(jctx, retry_decider=decide)
        job_row = await self._store.get_job(job_id)
        if job_row is not None:
            jobs.append(job_row)
        if job_row is None or job_row["status"] != "completed":
            reason = (job_row or {}).get("error_message") or f"formatter 终态 {outcome.status}"
            return None, reason
        if "value" not in parsed_holder:
            return None, "formatter 未产出合法结果"
        return json.dumps(parsed_holder["value"], ensure_ascii=False), None

    # ---- 转移评估与终态 ----

    async def _run_completed_path(
        self,
        *,
        turn_id,
        session_id,
        template,
        workdir,
        default_provider,
        step,
        current_step,
        job_id,
        status,
        extracted_output,
        prev_output,
        iteration,
        rules,
        rule_usage,
        source_wave,
        wave_box,
        activation_seq_box,
        ledger,
        seq_box,
        jobs,
        chain,
        orchestration,
        info,
        branch_ctxs,
        live_ctxs,
    ) -> dict:
        """completed 路径：产物写入（先 formatter 后转移评估，§4.4.3）+ 转移
        评估。T3 起各失败不再就地收口 turn——统一以 finish 结果交调度循环
        处理（失败快速终止会取消其余在途分支，§4.3.2）。finish 取值：
        - ("failed", 错误码, 说明)：产物 / 格式化阶段失败；
        - ("__cancel__",) / ("__deadline__",)：句柄标记（更高层停止语义）；
        - ("__branch_cancelled__",)：分支被轮取消（join=any 同轮取消等），
          调度循环按 skipped 收尾；
        成功路径返回转移评估结果（finish/success/targets/waves/activation_ids）。

        局部助手：三个结果骨架（无激活产出）。"""

        def _fail_result(code: str, message: str) -> dict:
            return {
                "finish": ("failed", code, message),
                "success": False,
                "targets": [],
                "waves": {},
                "activation_ids": [],
            }

        def _sentinel(name: str) -> dict:
            return {
                "finish": (name,),
                "success": False,
                "targets": [],
                "waves": {},
                "activation_ids": [],
            }

        artifact = step.get("artifact")
        if artifact:
            if prev_output is None:
                # 声明了产物但无可写入的 response（§4.4.6 防御）
                return _fail_result(
                    "artifact_not_found",
                    f"步骤 {current_step} 无 assistant 消息可写入产物 {artifact['name']!r}",
                )
            format_spec = artifact.get("format")
            content: str | None
            formatted = False
            if format_spec:
                formatted_text, error = await self._run_formatter(
                    turn_id=turn_id,
                    session_id=session_id,
                    step_id=current_step,
                    step=step,
                    template=template,
                    workdir=workdir,
                    default_provider=default_provider,
                    orchestration=orchestration,
                    info=info,
                    branch_ctxs=branch_ctxs,
                    live_ctxs=live_ctxs,
                    response_text=prev_output or "",
                    iteration=iteration,
                    seq_box=seq_box,
                    jobs=jobs,
                )
                if error is not None:
                    # formatter 期间的取消 / turn 超时优先于 format_failed
                    # （句柄标记是更高层的停止语义）
                    if orchestration.user_cancel_requested:
                        return _sentinel("__cancel__")
                    if orchestration.deadline_exceeded:
                        return _sentinel("__deadline__")
                    return _fail_result(
                        "format_failed",
                        f"步骤 {current_step} 的产物 {artifact['name']!r} 格式化失败：{error}",
                    )
                # formatter 成功路径同样检查句柄标记（取消 / 超时可能
                # 打在 formatter 在途期间，优先于继续推进）
                if orchestration.user_cancel_requested:
                    return _sentinel("__cancel__")
                if orchestration.deadline_exceeded:
                    return _sentinel("__deadline__")
                if info["ctl"]["cancelled"]:
                    return _sentinel("__branch_cancelled__")
                content = formatted_text
                formatted = True
            else:
                content = prev_output
            try:
                await artifacts_mod.write_artifact(
                    self._store,
                    turn_id=turn_id,
                    session_id=session_id,
                    name=artifact["name"],
                    job_id=job_id,
                    content=content or "",
                    formatted=formatted,
                    format_spec=format_spec if formatted else None,
                    update_mode=artifact.get("update_mode", "overwrite"),
                    created_at=now_ts(),
                    # append 的累积范围：普通 turn 是本 turn 内，
                    # 接续 turn 是本接续链内
                    chain_turn_ids=chain,
                )
            except artifacts_mod.ArtifactOverflow as exc:
                return _fail_result("artifact_overflow", str(exc))
        if info["ctl"]["cancelled"]:
            return _sentinel("__branch_cancelled__")
        result = await self._evaluate_transition(
            turn_id=turn_id,
            session_id=session_id,
            from_step=current_step,
            from_job_id=job_id,
            job_status=status,
            extracted=extracted_output,
            rules=rules,
            rule_usage=rule_usage,
            source_wave=source_wave,
            wave_box=wave_box,
            activation_seq_box=activation_seq_box,
            ledger=ledger,
        )
        return result

    async def _evaluate_transition(
        self,
        *,
        turn_id,
        session_id,
        from_step,
        from_job_id,
        job_status,
        extracted,
        rules,
        rule_usage: dict[tuple[str, int], int],
        source_wave: int,
        wave_box: dict,
        activation_seq_box: dict,
        ledger: ActivationLedger,
    ) -> dict:
        """转移评估（T2 分流的权威语义，§4.2.2）。

        按声明顺序逐条评估：裸值 / match 等值、in、contains、contains_any、
        status（裸值或 in）、规则级 always（无条件命中）、otherwise（此前
        无任何命中）；命中规则若声明 continue 则继续评估，否则评估终止。
        全部命中规则的目标取并集（同轮同步骤去重）构成激活集合。

        返回 {"finish": tuple | None, "success": bool, "targets": list[str],
        "waves": dict[str, int], "activation_ids": list[int]}：
        - finish = ("failed", 错误码, 说明)（to:"failed" 命中 / no_transition）
          或 ("status", 终态)（无规则的终态步骤 job 非 completed）——调用方
          立即收口 turn；
        - success = 出现成功终结（to:null 命中或终态步骤 completed）——只
          登记，不收口（轮收尾判定归调度循环）；
        - targets / waves / activation_ids：本次评估产生的激活（登记顺序）。
        转移审计行与激活登记行在同一事务内提交；审计明细逐规则记录
        eligible / matched（未命中规则 matched=false，可回答"join 为何不等
        某条路径"），next_step_id 记激活顺序的第一个目标。
        """
        detail_rules: list[dict] = []
        targets: list[str] = []  # 激活目标（去重，按激活顺序）
        waves: dict[str, int] = {}
        matched_index: int | None = None
        finish: tuple | None = None
        success = False
        any_hit = False
        fan_out = False  # 本次评估是否为分流评估（产生新轮）

        for index, rule in enumerate(rules):
            max_loops = rule.get("max_loops", 3)
            # 预算按 (步骤, 规则下标) 计数：不同步骤的同下标规则各自独立；
            # 预算耗尽的规则视为不可命中、跳过，不中断连续评估
            used = rule_usage.get((from_step, index), 0)
            eligible = used < max_loops
            when = rule.get("when")
            if when == "always":
                condition_ok = True
            elif when == "otherwise":
                condition_ok = not any_hit  # 此前无任何规则命中时才命中
            elif isinstance(when, dict):
                condition_ok = condition_matches(extracted, when, job_status=job_status)
            else:
                condition_ok = False
            matched = eligible and condition_ok
            detail_rules.append(
                {
                    "index": index,
                    "when": when,
                    "to": rule.get("to"),
                    "eligible": eligible,
                    "matched": bool(matched),
                }
            )
            if not matched:
                continue
            any_hit = True
            if matched_index is None:
                matched_index = index
            to = rule.get("to")
            if to is None:
                success = True
                break
            if to == "failed":
                finish = ("failed", "terminated", str(rule.get("message", "")))
                break
            rule_targets = rule_step_targets(rule)
            if isinstance(to, list):
                fan_out = True
            for target in rule_targets:
                if target not in targets:
                    targets.append(target)
            if rule_targets:
                # 循环预算照常按规则计数（每条命中且转向步骤的规则各计一次）
                rule_usage[(from_step, index)] = used + 1
            if not rule.get("continue", False):
                break  # 命中即终止评估（缺省语义，与现行一致）

        if not rules:
            # 终态步骤：completed → 成功终结（由轮收尾判定归口）；其它终态
            # → turn 按同样状态收尾（§4.2，调用方立即收口）
            success = job_status == "completed"
            if not success:
                finish = ("status", job_status)
        elif matched_index is None and finish is None:
            # 全部不命中（含预算耗尽且无 otherwise）→ no_transition（§4.2）
            finish = (
                "failed",
                "no_transition",
                f"步骤 {from_step} 终态（{job_status}）后无命中转移规则",
            )

        # 轮编号（T2 口径）：轮仅由分流评估创建（目标列表规则命中或连续
        # 评估产生多命中）；单目标到达归属来源 job 所在轮
        wave = source_wave
        activations: list[dict] = []
        if targets:
            if fan_out or len(targets) > 1:
                wave_box["value"] += 1
                wave = wave_box["value"]
            for target in targets:
                waves[target] = wave
                activation_seq_box["value"] += 1
                activations.append(
                    {
                        "seq": activation_seq_box["value"],
                        "wave_seq": wave,
                        "source_job_id": from_job_id,
                        "target_step_id": target,
                        "state": ACTIVATION_PENDING,
                        "created_at": now_ts(),
                    }
                )

        activation_ids = await self._store.record_transition_with_activations(
            turn_id=turn_id,
            from_job_id=from_job_id,
            step_id=from_step,
            matched=matched_index,
            detail_json=json.dumps(
                {"job_status": job_status, "rules": detail_rules}, ensure_ascii=False
            ),
            next_step_id=targets[0] if targets else None,
            created_at=now_ts(),
            activations=activations,
        )
        for activation_id, activation in zip(activation_ids, activations, strict=True):
            ledger.register(
                activation_id,
                wave_seq=activation["wave_seq"],
                target=activation["target_step_id"],
                state=activation["state"],
            )
        return {
            "finish": finish,
            "success": success,
            "targets": targets,
            "waves": waves,
            "activation_ids": activation_ids,
        }

    async def _finalize_turn(
        self,
        *,
        handle,
        turn_id,
        session_id,
        status,
        jobs,
        template,
        error_code=None,
        error_message=None,
        stop_reason=None,
        response_text=None,
        chain: list[str] | None = None,
    ) -> None:
        """turn 终态落库（回复按 final_response 规则计算 §4.2）+ usage 汇总 + 帧。

        stop_reason：人工请求收尾时写 human_request（podium 的判定值，与
        agent 自己上报的 stop_reason 是两个来源）。
        response_text：显式给定回复时用它（人工请求收尾：问题原文，
        final_response 规则在该 stop_reason 下不适用）；不给则按 final_response
        规则计算。
        chain：接续链（新的在前）；不给时按本 turn 的 resumed_from 现算——
        final_response 引用的产物按链读取（产物跨 turn 继承，仅限链内）。
        """
        if chain is None:
            chain = await resume_chain_turn_ids(self._store, turn_id)
        fields: dict[str, Any] = {"status": status, "finished_at": now_ts()}
        if status == "completed":
            fields["response_text"] = (
                response_text
                if response_text is not None
                else await self._final_response_text(turn_id, jobs, template, chain)
            )
        else:
            fields["response_text"] = None  # 失败 / 中断终态回复恒为空（§4.2）
        if stop_reason:
            fields["stop_reason"] = stop_reason
        if error_code:
            fields["error_code"] = error_code
        elif stop_reason == HUMAN_REQUEST_STOP_REASON:
            # 人工请求收尾不带错误码（问题已交付，不是出错）
            fields["error_code"] = None
        if error_message:
            fields["error_message"] = error_message[:4096]
        # usage / 时长汇总（§4.8）：各 job 累加
        usage = None
        duration = 0
        for job_row in jobs:
            usage = merge_usage(
                usage, json.loads(job_row["usage_json"]) if job_row["usage_json"] else None
            )
            if job_row.get("duration_ms"):
                duration += job_row["duration_ms"]
        fields["usage_json"] = json.dumps(usage, ensure_ascii=False) if usage else None
        if duration:
            fields["duration_ms"] = duration
        await self._store.update_turn(turn_id, **fields)
        # 「最近任务活动时间」口径的第二个刷新点：turn 终态写入
        await self._store.touch_session_activity(session_id, fields["finished_at"])
        row = await self._store.get_turn(turn_id)
        if row is not None:
            self._bus.publish(
                session_id=session_id,
                turn_id=turn_id,
                frame={"frame": "turn", "turn_id": turn_id, "turn": turn_to_api(row)},
            )
        # 释放编排登记（占位上下文 + 全部 job 上下文的令牌与活跃映射）
        if self._manager is not None:
            for jctx in handle.contexts:
                self._manager.release_job_context(jctx)
            self._manager.release_orchestration(turn_id)
            # 排队队列的终态钩子（设计 §4.4）：编排 turn 终态同样触发排空
            await self._manager.drain_session_queue(session_id)

    # ---- 查询辅助 ----

    async def human_request_reply(self, turn_id: str, job_id: str | None, request: dict) -> str:
        """人工请求收尾的回复文本（问题原文必定到达用户）。

        优先取该 job 的最终 assistant 消息（里面含问题时直接用）；否则用
        事件里的标题与正文合成——事件里有完整问题原文，不依赖 agent 配合。
        """
        title = str(request.get("title") or "")
        description = str(request.get("description") or "")
        assistant = await self._job_response_text(turn_id, job_id) if job_id else None
        return question_reply(assistant, title, description)

    async def _final_response_text(
        self, turn_id: str, jobs: list[dict], template: dict, chain: list[str]
    ):
        """turn 成功终态的回复（§4.2）：引用 key 取 content；缺省取最后执行的
        step 输出（seq 最大且 kind=step；formatter 不算）。

        引用 key 按接续链读取：接续链内的产物跨 turn 继承（普通 turn 的
        链只有它自己，行为不变）。
        """
        cfg = template.get("final_response")
        if isinstance(cfg, dict) and "artifact" in cfg:
            return await artifacts_mod.read_artifact_chain(self._store, chain, cfg["artifact"])
        step_jobs = sorted(
            (job for job in jobs if job.get("kind") == "step"),
            key=lambda job: job.get("seq", 0),
        )
        if not step_jobs:
            return None
        return await self._job_response_text(turn_id, step_jobs[-1]["job_id"])

    async def _append_prompt_history(self, job_id: str, hint: str) -> None:
        """纠正提示追加进 prompt_history_json（§4.3：复现与审计）。"""
        job_row = await self._store.get_job(job_id)
        if job_row is None:
            return
        history = (
            json.loads(job_row["prompt_history_json"]) if job_row["prompt_history_json"] else []
        )
        history.append(hint)
        await self._store.update_job(
            job_id, prompt_history_json=json.dumps(history, ensure_ascii=False)
        )

    async def _publish_job_frame(self, job_id: str) -> None:
        """job 帧（§8.4 C3）：创建（pending）即推；运行 / 终态由 JobRunner 推。"""
        row = await self._store.get_job(job_id)
        if row is not None:
            self._bus.publish(
                session_id=row["session_id"],
                turn_id=row["turn_id"],
                frame={"frame": "job", "turn_id": row["turn_id"], "job": job_to_api(row)},
            )
