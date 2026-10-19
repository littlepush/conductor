"""编排引擎：单 turn 多 agent 调度状态机（设计文档 §4.2 / §4.3 / §4.4 / §6）。

一个编排 turn = 「四段拼接 → 逐步调度 → 契约提取 → 转移评估 → 终态判定」
的循环：

- **逐步调度**：按转移规则依次进入步骤，每步一个 step job（conversation
  槽位 = step id，同槽位跨 job 续接 agent 会话）；声明 format 的步骤在
  job 完成后追加 formatter job（kind=formatter，槽位 <step_id>__formatter）；
- **上下文拼接**：四段式（renderer），「上一步骤输出」= 触发转移的来源
  job 的最终 assistant 消息全文；extra_inputs 按 key 读取产物注入第四段；
- **转移评估**：规则按声明顺序逐条判定（条件等值 + 循环预算），首条命中
  即生效；每次评估记 job_transitions 审计行；无命中 → no_transition 失败；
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
from podium.conductor.jobs import ActiveTurn
from podium.conductor.renderer import (
    PROMPT_ASSEMBLY_ERROR,
    PromptAssemblyError,
    ensure_prompt_size,
    render_formatter_prompt,
    render_step_prompt,
)
from podium.ids import new_job_id, now_ts
from podium.serializers import job_to_api, turn_to_api
from podium.store import Store

logger = logging.getLogger("podium.engine")

# formatter 格式修复重跑的纠正提示权威措辞（§4.4.4；{reason} 为具体校验错误）
FORMATTER_CORRECTION_HINT = (
    "你上一次输出的格式化结果不符合要求（失败原因：{reason}），请重新输出，"
    "并确保以 ```json 围栏代码块结尾、块内为符合要求的结果本身。"
)
# job 的非终态集合（等待执行 / 执行中）
JOB_NONTERMINAL = ("pending", "running")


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
    ) -> None:
        """驱动一个编排 turn 到终态（由 TurnManager 的任务调用，单一出口兜底）。

        handle 由发布方（TurnManager）创建并挂在占位上下文上——发布与引擎
        启动之间的取消空窗经它闭合（P2：占位 ctx 无句柄则此窗口取消无效）。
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
    ) -> None:
        steps: dict = template.get("steps", {})
        rules_by_from: dict[str, list[dict]] = {}
        for rule in template.get("transitions", []):
            rules_by_from.setdefault(rule.get("from"), []).append(rule)
        user_text = blocks_to_user_text(prompt_blocks)
        seq_box = {"value": 0}
        iterations: dict[str, int] = {}
        rule_usage: dict[int, int] = {}
        current_step: str = template["entry"]
        prev_output: str | None = None  # 触发转移的来源 job 最终消息全文
        jobs: list[dict] = []  # 已执行 job 行（usage 汇总与 final_response 缺省取值）
        current_jctx: ActiveTurn | None = None
        jctx_slot: dict = {"current": None}  # formatter 等 helper 也登记（turn 超时终止用）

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
            )

        async def _drive() -> None:
            nonlocal current_step, prev_output, current_jctx
            while True:
                # ---- 推进前检查（P2：取消 / 超时空窗闭合——到点恰在两 job
                # 之间时，下一个 job 不再 spawn） ----
                if handle.user_cancel_requested:
                    await self._finalize_turn(
                        handle=handle,
                        turn_id=turn_id,
                        session_id=session_id,
                        status="cancelled",
                        jobs=jobs,
                        template=template,
                    )
                    return
                if handle.deadline_exceeded:
                    await self._finalize_turn(
                        handle=handle,
                        turn_id=turn_id,
                        session_id=session_id,
                        status="failed",
                        error_code="turn_timeout",
                        error_message=f"编排 turn 超过总时长上限（{turn_timeout}s）",
                        jobs=jobs,
                        template=template,
                    )
                    return
                step = steps[current_step]
                # ---- 步骤解析与防御 ----
                if step.get("type") == "human":
                    # human 步骤属 C5（等待人工提交）；本阶段模板校验允许
                    # 声明，运行到这里即终止并给出明确错误
                    await _fail(
                        "step_unsupported",
                        f"步骤 {current_step} 为 human 类型（人工确认节点属 C5 交付）",
                    )
                    return
                provider = step.get("provider") or default_provider
                if not provider:
                    await _fail(
                        "provider_missing",
                        f"步骤 {current_step} 无法解析出 provider",
                    )
                    return
                seq_box["value"] += 1
                seq = seq_box["value"]
                iterations[current_step] = iterations.get(current_step, 0) + 1

                # ---- 四段拼接（入口步骤省略「上一步骤输出」段，§4.1） ----
                extra: list[tuple[str, str]] = []
                missing_key = None
                for key in step.get("extra_inputs") or []:
                    content = await artifacts_mod.read_artifact(self._store, turn_id, key)
                    if content is None:
                        # 静态校验保证不会发生；运行期防御（§4.4.6）
                        missing_key = key
                        break
                    extra.append((key, content))
                if missing_key is not None:
                    await _fail(
                        "artifact_missing",
                        f"步骤 {current_step} 读取产物 {missing_key!r} 时不存在",
                    )
                    return
                prompt = render_step_prompt(
                    user_input=user_text,
                    config=str(step.get("config", "")),
                    previous_output=prev_output,
                    extra_inputs=extra,
                )
                # 契约追加文本同受 1 MiB 拼接上限约束（§4.1 长度保护）
                prompt = append_contract(prompt, step.get("output"))
                try:
                    ensure_prompt_size(prompt)
                except PromptAssemblyError as exc:
                    await _fail(PROMPT_ASSEMBLY_ERROR, str(exc))
                    return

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
                    prompt_json=prompt,
                    status="pending",
                    created_at=now,
                )
                jctx = ActiveTurn(
                    turn_id=turn_id,
                    session_id=session_id,
                    provider=provider,
                    agent=step.get("agent"),
                    workdir=step.get("workdir") or workdir,
                    prompt_blocks=[{"type": "text", "text": prompt}],
                    token=secrets.token_urlsafe(32),
                    created_at=now,
                    thought_level=step.get("thought_level"),
                    job_id=job_id,
                    job_provider=provider,
                    conversation=current_step,
                    orchestration=handle,
                )
                handle.contexts.append(jctx)
                current_jctx = jctx
                jctx_slot["current"] = jctx
                if self._manager is not None:
                    self._manager.adopt_job_context(jctx)
                await self._publish_job_frame(job_id)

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
                job_row = await self._store.get_job(job_id)
                if job_row is not None:
                    jobs.append(job_row)
                status = job_row["status"] if job_row else outcome.status
                prev_output = await self._job_response_text(turn_id, job_id)

                if handle.user_cancel_requested:
                    # 取消传播（§4.2）：剩余步骤不再执行，turn cancelled
                    await self._finalize_turn(
                        handle=handle,
                        turn_id=turn_id,
                        session_id=session_id,
                        status="cancelled",
                        jobs=jobs,
                        template=template,
                    )
                    return
                if handle.deadline_exceeded:
                    # turn 级超时（§4.8）：总时长上限，停止推进
                    await self._finalize_turn(
                        handle=handle,
                        turn_id=turn_id,
                        session_id=session_id,
                        status="failed",
                        error_code="turn_timeout",
                        error_message=f"编排 turn 超过总时长上限（{turn_timeout}s）",
                        jobs=jobs,
                        template=template,
                    )
                    return

                if status != "completed":
                    # job 失败 / 取消 / 错误 → 转移评估（status 条件可路由）
                    routed = await self._evaluate_transition(
                        turn_id=turn_id,
                        session_id=session_id,
                        from_step=current_step,
                        from_job_id=job_id,
                        job_status=status,
                        extracted=None,
                        rules=rules_by_from.get(current_step, []),
                        rule_usage=rule_usage,
                        jobs=jobs,
                        template=template,
                        handle=handle,
                    )
                    if isinstance(routed, str):
                        current_step = routed
                        continue
                    return  # True / None：turn 已终态

                # ---- 产物写入（§4.4：先 formatter 后转移评估，§4.4.3） ----
                artifact = step.get("artifact")
                if artifact:
                    if prev_output is None:
                        # 声明了产物但无可写入的 response（§4.4.6 防御）
                        await _fail(
                            "artifact_not_found",
                            f"步骤 {current_step} 无 assistant 消息可写入产物 {artifact['name']!r}",
                        )
                        return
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
                            handle=handle,
                            jctx_slot=jctx_slot,
                            response_text=prev_output or "",
                            iteration=iterations[current_step],
                            seq_box=seq_box,
                            jobs=jobs,
                        )
                        if error is not None:
                            # formatter 期间的取消 / turn 超时优先于
                            # format_failed（句柄标记是更高层的停止语义）
                            if handle.user_cancel_requested:
                                await self._finalize_turn(
                                    handle=handle,
                                    turn_id=turn_id,
                                    session_id=session_id,
                                    status="cancelled",
                                    jobs=jobs,
                                    template=template,
                                )
                                return
                            if handle.deadline_exceeded:
                                await self._finalize_turn(
                                    handle=handle,
                                    turn_id=turn_id,
                                    session_id=session_id,
                                    status="failed",
                                    error_code="turn_timeout",
                                    error_message=(f"编排 turn 超过总时长上限（{turn_timeout}s）"),
                                    jobs=jobs,
                                    template=template,
                                )
                                return
                            await _fail(
                                "format_failed",
                                f"步骤 {current_step} 的产物 {artifact['name']!r}"
                                f" 格式化失败：{error}",
                            )
                            return
                        # formatter 成功路径同样检查句柄标记（取消 / 超时可能
                        # 打在 formatter 在途期间，优先于继续推进）
                        if handle.user_cancel_requested:
                            await self._finalize_turn(
                                handle=handle,
                                turn_id=turn_id,
                                session_id=session_id,
                                status="cancelled",
                                jobs=jobs,
                                template=template,
                            )
                            return
                        if handle.deadline_exceeded:
                            await self._finalize_turn(
                                handle=handle,
                                turn_id=turn_id,
                                session_id=session_id,
                                status="failed",
                                error_code="turn_timeout",
                                error_message=f"编排 turn 超过总时长上限（{turn_timeout}s）",
                                jobs=jobs,
                                template=template,
                            )
                            return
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
                        )
                    except artifacts_mod.ArtifactOverflow as exc:
                        await _fail("artifact_overflow", str(exc))
                        return

                # ---- 转移评估（completed 路径） ----
                routed = await self._evaluate_transition(
                    turn_id=turn_id,
                    session_id=session_id,
                    from_step=current_step,
                    from_job_id=job_id,
                    job_status=status,
                    extracted=jctx.extracted_output,
                    rules=rules_by_from.get(current_step, []),
                    rule_usage=rule_usage,
                    jobs=jobs,
                    template=template,
                    handle=handle,
                )
                if isinstance(routed, str):
                    current_step = routed
                    continue
                return  # True / None：turn 已终态

        turn_timeout = template.get("timeout_seconds")
        drive_task = asyncio.get_running_loop().create_task(_drive())
        if not turn_timeout:
            await drive_task
            return
        # turn 级超时（§4.8）：等待总时长上限；到点后置标记并终止当前 baton
        # 进程（走既有取消通道），引擎在当前 job 对账完成后停止推进——
        # 不取消引擎协程本身（run_job 被取消会丢失对账落库）
        done, _ = await asyncio.wait({drive_task}, timeout=turn_timeout)
        if drive_task in done:
            return
        handle.deadline_exceeded = True
        proc = jctx_slot["current"].process if jctx_slot["current"] is not None else None
        if proc is not None and proc.returncode is None:
            proc.terminate()
        await drive_task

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
        handle,
        jctx_slot,
        response_text,
        iteration,
        seq_box,
        jobs,
    ) -> tuple[str | None, str | None]:
        """formatter job（§4.4.3）：response + 格式化要求 + 指令 → 解析校验。

        返回 (格式化结果 JSON 文本, None) 或 (None, 失败原因)。失败（解析 /
        校验耗尽、formatter 执行失败）由调用方转 turn failed(format_failed)
        ——formatter 失败不走转移规则（§4.4.4 有意设计）；但 formatter 执行
        期间的取消 / turn 级超时经 orchestration 句柄上报，由调用方按
        cancelled / turn_timeout 收口（优先于 format_failed）。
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
            orchestration=handle,
        )
        jctx_slot["current"] = jctx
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

    async def _evaluate_transition(
        self,
        *,
        handle,
        turn_id,
        session_id,
        from_step,
        from_job_id,
        job_status,
        extracted,
        rules,
        rule_usage,
        jobs,
        template,
    ) -> Any:
        """转移评估（§4.2 权威语义）。返回下一个步骤 id；turn 已终态返回 True。"""
        detail_rules = []
        next_step: str | None = None
        matched_index: int | None = None
        final_error: tuple[str, str] | None = None  # (error_code, error_message)
        turn_status: str | None = None

        if rules:
            for index, rule in enumerate(rules):
                max_loops = rule.get("max_loops", 3)
                # 预算按 (步骤, 规则下标) 计数：不同步骤的同下标规则各自独立
                used = rule_usage.get((from_step, index), 0)
                eligible = used < max_loops
                when = rule.get("when")
                matched = eligible and (
                    when == "otherwise"
                    or (
                        isinstance(when, dict)
                        and condition_matches(extracted, when, job_status=job_status)
                    )
                )
                detail_rules.append(
                    {
                        "index": index,
                        "when": when,
                        "eligible": eligible,
                        "matched": bool(matched),
                    }
                )
                if matched:
                    matched_index = index
                    target = rule.get("to")
                    if target is None:
                        turn_status = "completed"
                    elif target == "failed":
                        turn_status = "failed"
                        final_error = ("terminated", str(rule.get("message", "")))
                    else:
                        next_step = target
                        rule_usage[(from_step, index)] = used + 1
                    break
            if matched_index is None:
                # 全部不命中（含预算耗尽且无 otherwise）→ no_transition（§4.2）
                turn_status = "failed"
                final_error = (
                    "no_transition",
                    f"步骤 {from_step} 终态（{job_status}）后无命中转移规则",
                )
        else:
            # 终态步骤：completed → 成功收尾；其它 → 按同样状态收尾（§4.2）
            turn_status = "completed" if job_status == "completed" else job_status

        await self._store.insert_job_transition(
            turn_id=turn_id,
            from_job_id=from_job_id,
            step_id=from_step,
            matched=matched_index,
            detail_json=json.dumps(
                {"job_status": job_status, "rules": detail_rules}, ensure_ascii=False
            ),
            next_step_id=next_step,
            created_at=now_ts(),
        )

        if turn_status == "failed":
            code, message = final_error or ("failed", "")
            await self._finalize_turn(
                handle=handle,
                turn_id=turn_id,
                session_id=session_id,
                status="failed",
                error_code=code,
                error_message=message or None,
                jobs=jobs,
                template=template,
            )
            return True
        if turn_status == "completed":
            await self._finalize_turn(
                handle=handle,
                turn_id=turn_id,
                session_id=session_id,
                status="completed",
                jobs=jobs,
                template=template,
            )
            return True
        if turn_status is not None:
            # 其它终态（error / cancelled / incomplete）：turn 按同样状态收尾
            # （§4.2 终态步骤；回复恒为空）
            await self._finalize_turn(
                handle=handle,
                turn_id=turn_id,
                session_id=session_id,
                status=turn_status,
                jobs=jobs,
                template=template,
            )
            return True
        return next_step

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
    ) -> None:
        """turn 终态落库（回复按 final_response 规则计算 §4.2）+ usage 汇总 + 帧。"""
        fields: dict[str, Any] = {"status": status, "finished_at": now_ts()}
        if status == "completed":
            fields["response_text"] = await self._final_response_text(turn_id, jobs, template)
        else:
            fields["response_text"] = None  # 失败 / 中断终态回复恒为空（§4.2）
        if error_code:
            fields["error_code"] = error_code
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

    # ---- 查询辅助 ----

    async def _job_response_text(self, turn_id: str, job_id: str) -> str | None:
        """job 的最终 assistant 消息全文（§4.1「上一步骤输出」取值；human 例外属 C5）。"""
        messages = await self._store.list_job_messages(turn_id, job_id, role="assistant")
        return messages[-1]["content_text"] if messages else None

    async def _final_response_text(self, turn_id: str, jobs: list[dict], template: dict):
        """turn 成功终态的回复（§4.2）：引用 key 取 content；缺省取最后执行的
        step 输出（seq 最大且 kind=step；formatter 不算）。"""
        cfg = template.get("final_response")
        if isinstance(cfg, dict) and "artifact" in cfg:
            return await artifacts_mod.read_artifact(self._store, turn_id, cfg["artifact"])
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
