"""JobRunner：按 job 粒度执行一个 baton 进程（设计文档 §4.0 / §5.2 / WBS C1）。

从 turn_manager 抽出的「spawn → 监控 → 对账 → 冲刷」执行体，一个 job =
一段连续执行（初始执行 + 至多 format_retries 次格式修复重跑；重跑是同一个
job 的再次执行，不新增 job 行）。简单 turn 的隐式 `_main` job 也走同一条
路径（行为保持：turn 状态机、退出码对账矩阵、WS 帧序与重构前完全一致）。

- **spawn**：每 job 一个 `baton run` 子进程，注入 job 级一次性令牌
  （BATON_AUTH_TOKEN，D16）与回环 server-url，按需附加 `--agent`（决策 11）；
- **对账**（§6.4）：进程退出是权威终态信号——turn_finished 事件先行置态
  （stop_reason），reconcile_exit 做最终校验与补态。对账之前先等 baton 的
  事件流排空（连接摘除），避免把「事件还没处理」当成「事件没来」；
- **格式修复重跑的执行框架**：run_job 的重跑循环已就位（同 job 重跑、
  format_retry_count 递增），重跑的触发判定（输出契约解析）属 C3 交付，
  C1 阶段 retry_decider 恒不触发。**重跑的完整语义随 C3 交付**：纠正提示
  增量下发（不重发完整原文）、prompt_history_json 记录、usage 累加——
  C1 的重跑仅验证「同一 job 再次执行」的执行框架本身（状态重置、计数、
  不新增行）。

用法示例：
    runner = JobRunner(store=store, bus=bus, baton_exec="baton")
    outcome = await runner.run_job(ctx)   # ctx: ActiveTurn（含 job_id）
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from podium.aggregator import AggregatedMessage, TurnAggregator
from podium.bus import Bus
from podium.ids import now_ts
from podium.serializers import job_to_api, turn_to_api
from podium.store import Store

logger = logging.getLogger("podium.jobs")

# 退出码 2 时 error_message 携带的 stderr 尾巴上限（§6.4：≤4KB）
STDERR_TAIL_MAX = 4096
# stderr 持续排空的累积上限（防止管道写满阻塞子进程）
STDERR_DRAIN_CAP = 64 * 1024
# format_retries 允许的配置上限（设计 §4.3：可配 0-2；重跑预算的执行侧硬上限）
MAX_FORMAT_RETRIES = 2
# 退出码对账前等 baton 事件流排空的上限（秒）：连接异常时不能把对账卡死
EVENT_STREAM_DRAIN_TIMEOUT = 2.0
# 等事件流排空时的轮询间隔（秒）：连接摘除是毫秒级的事，间隔小一点更准
EVENT_STREAM_DRAIN_POLL_INTERVAL = 0.01


class CommandChannel(Protocol):
    """可下发命令帧的连接通道（internal/baton_ws.BatonConnection 实现）。"""

    async def send_json(self, frame: dict) -> None:
        """把一帧命令序列化后写入 WS（协议 §3 命令下行）。"""
        ...


# eq=False：上下文按对象身份参与集合 / 字典（T3 多在途的会话 → 上下文
# 集合需要可哈希）；字段相等不构成同一上下文
@dataclass(eq=False)
class ActiveTurn:
    """一个在途 turn / 在途 job 的内存上下文（token / 连接 / 进程只在内存，不落库）。

    简单 turn 的在途执行就是它的隐式 `_main` job：job_id 指向 jobs 表行，
    job_provider 是当前在途 job 的 provider（attach 校验依据；简单 turn
    与 turn 的 provider 相同）。conversation 是对话槽位（§4.7，None = 主槽
    main；编排步骤的槽位 = step id）。orchestration 指向所属编排的句柄
    （编排 turn 的用户取消标记经它传递，引擎在 job 终态后检查）。
    """

    turn_id: str
    session_id: str
    provider: str
    agent: str | None
    workdir: str
    prompt_blocks: list[dict]
    token: str
    created_at: str
    thought_level: str | None = None
    job_id: str | None = None
    job_provider: str | None = None
    # 对话槽位（设计 §4.7，C2）：None = 主槽 main（简单 turn，spawn 不传参，
    # 行为与旧版逐字一致）；编排步骤的槽位 = step id
    conversation: str | None = None
    # 格式修复重跑计数（同 job 重跑不新增行；重跑触发判定在 JobRunner）
    format_retry_count: int = 0
    baton_instance: str | None = None
    process: asyncio.subprocess.Process | None = None
    stop_reason: str | None = None  # turn_finished 事件先行置态
    task: asyncio.Task | None = field(default=None, repr=False)
    # 活动 WS 连接（/ws/baton attach 后由 baton_ws 挂上）
    connection: CommandChannel | None = None
    # 消息聚合器（§5.5；job 生命周期 = 聚合器生命周期，进程退出兜底冲刷）
    aggregator: TurnAggregator = field(default_factory=TurnAggregator, repr=False)
    # 所属编排句柄（编排 turn 的 job 上下文携带；简单 turn 为 None）
    orchestration: Any | None = None
    # 契约提取结果（decider 写入，引擎转移评估读取；§4.3）
    extracted_output: dict | None = None
    # 人工请求（agent 运行中发起，需要人应答）：决定与请求原文。
    # baton_ws 收到 human_request 事件后按步骤属性决定并下发命令，决定与
    # 原文记在这里；引擎与 turn 管理器据此写终态（stop_reason=human_request）
    # 与回复（问题原文）。
    human_request: dict[str, Any] | None = None
    # 已提交但还没送达 baton 的回答（pause 等待期间 WS 断开时暂存；
    # 重连后补发，delivered 标记是否已送达）
    human_answer: dict[str, Any] | None = None


def reconcile_exit(
    exit_code: int, stop_reason: str | None, stderr_tail: str
) -> tuple[str, str | None, str | None]:
    """退出码对账矩阵（§6.4 权威表）。返回 (终态, error_code, error_message)。

    进程退出是权威终态信号：turn_finished 事件先行置态（stop_reason），
    这里做最终校验与补态。
    """
    if exit_code == 0:
        if stop_reason == "cancelled":
            return "cancelled", None, None
        if stop_reason == "error":
            return "error", None, None
        if stop_reason is not None:
            return "completed", None, None
        # exit 0 但 turn_finished 未达（对账兜底）
        return "incomplete", None, None
    if exit_code == 2:
        return "failed", "startup_check_failed", (stderr_tail.strip() or None)
    if exit_code == 3:
        return "failed", "attach_rejected", None
    if exit_code == 4:
        return "error", None, None
    # 130（信号杀死）/ 其他异常退出：结果未知，人工裁决
    return "incomplete", None, None


async def drain_stderr(stream: asyncio.StreamReader | None, cap: int = STDERR_DRAIN_CAP) -> bytes:
    """持续排空 stderr（防管道写满阻塞子进程），保留末尾 cap 字节。"""
    if stream is None:
        return b""
    tail = bytearray()
    while True:
        chunk = await stream.read(4096)
        if not chunk:
            break
        tail.extend(chunk)
        if len(tail) > cap:
            del tail[:-cap]
    return bytes(tail)


@dataclass
class JobOutcome:
    """一次 job 执行的对账结果（调用方据此落终态）。"""

    status: str
    error_code: str | None = None
    error_message: str | None = None
    exit_code: int | None = None


class _JobLike(Protocol):
    """重跑判定可见的执行上下文最小面（ActiveTurn 满足此形态）。"""

    job_id: str | None
    format_retry_count: int


class JobRunner:
    """按 job 粒度的执行体：spawn / 监控 / 对账 / 冲刷（唯一 spawn 与对账的地方）。"""

    def __init__(
        self,
        store: Store,
        bus: Bus,
        baton_exec: str,
        *,
        spawn_env: dict[str, str] | None = None,
    ) -> None:
        self._store = store
        self._bus = bus
        self._baton_exec = baton_exec
        self._spawn_env = dict(spawn_env or {})
        # spawn 注入的 server 地址（起监听后由 serve() 设置为实际回环地址）
        self.server_base_url = ""
        # 格式修复重跑的触发判定（C3 的契约解析接线处）：签名
        # async def decide(ctx) -> bool；C1 阶段恒为 None（不触发重跑）
        self.retry_decider: Callable[[_JobLike], Awaitable[bool]] | None = None

    # ---- spawn ----

    def build_spawn_argv(self, ctx) -> list[str]:
        """组装 spawn argv（--agent / --thought-level 按需附加；server-url 注入回环地址）。

        --thought-level 一律等号形式（设计 D5）：argparse 对 --opt=value 把
        = 后整体视为值，值以 - 开头（如 -x、--foo）也不会被解析成旗标，
        杜绝 argv 值注入。
        """
        argv = [
            self._baton_exec,
            "run",
            "--provider",
            ctx.provider,
            "--session",
            ctx.session_id,
            "--workdir",
            ctx.workdir,
        ]
        if ctx.agent:
            argv += ["--agent", ctx.agent]
        if ctx.thought_level:
            argv.append(f"--thought-level={ctx.thought_level}")
        # 对话槽位（设计 §4.7）：仅显式槽位才传参（缺省不传 = 主槽 main，
        # 与旧版 baton / 旧版 argv 逐字一致）
        if getattr(ctx, "conversation", None):
            argv += ["--conversation", ctx.conversation]
        argv += ["--server-url", self.server_base_url]
        return argv

    async def spawn(self, ctx) -> tuple[asyncio.subprocess.Process | None, str | None]:
        """spawn baton 子进程（注入 job 级令牌）。失败返回 (None, 错误消息)。"""
        env = {**os.environ, **self._spawn_env, "BATON_AUTH_TOKEN": ctx.token}
        try:
            proc = await asyncio.create_subprocess_exec(
                *self.build_spawn_argv(ctx),
                env=env,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            return None, str(exc)
        return proc, None

    # ---- 执行（spawn → 置 running → 等退出 → 对账） ----

    async def run_job(self, ctx, *, retry_decider=None) -> JobOutcome:
        """执行一个 job：初始执行 + 至多 MAX_FORMAT_RETRIES 次同 job 重跑。

        重跑不新增 job 行（同一 job_id），format_retry_count 递增；是否重跑
        由 retry_decider 判定（参数优先，缺省回落实例属性——C1 测试用属性
        注入；C3 引擎按每次调用传入，避免并发编排互相覆盖判定器）。
        """
        decider = retry_decider if retry_decider is not None else self.retry_decider
        outcome = await self._execute_once(ctx)
        while (
            decider is not None
            and ctx.format_retry_count < MAX_FORMAT_RETRIES
            and await decider(ctx)
        ):
            ctx.format_retry_count += 1
            # 重跑前重置上一轮遗留的可变执行态：stop_reason 是先行置态信号，
            # 不清掉会让第二轮 reconcile_exit 直接误判为上轮的终态；
            # process / baton_instance 属于上一轮的进程与连接归属
            ctx.stop_reason = None
            ctx.process = None
            ctx.baton_instance = None
            if ctx.job_id is not None:
                await self._store.update_job(ctx.job_id, format_retry_count=ctx.format_retry_count)
            logger.info("job %s 格式修复重跑（第 %s 次）", ctx.job_id, ctx.format_retry_count)
            outcome = await self._execute_once(ctx)
        return outcome

    async def _execute_once(self, ctx) -> JobOutcome:
        """单次执行：spawn → 置 running → 等退出 → 等事件排空 → 冲刷 → 对账。

        对账前等事件流排空的原因见 _wait_event_stream_drained 的说明。
        """
        proc, spawn_error = await self.spawn(ctx)
        if proc is None:
            logger.warning("job %s spawn 失败：%s", ctx.job_id, spawn_error)
            if ctx.job_id is not None:
                await self._store.update_job(
                    ctx.job_id,
                    status="failed",
                    error_code="spawn_failed",
                    error_message=(spawn_error or "")[:STDERR_TAIL_MAX],
                    finished_at=now_ts(),
                )
                await self._publish_job_frame(ctx)
            return JobOutcome(
                status="failed",
                error_code="spawn_failed",
                error_message=(spawn_error or "")[:STDERR_TAIL_MAX],
            )
        ctx.process = proc
        await self._store.update_turn(ctx.turn_id, status="running")
        if ctx.job_id is not None:
            # started_at 取首次开始时间（job 整体生命周期归因）：重跑不覆盖
            fields: dict[str, object] = {"status": "running"}
            if ctx.format_retry_count == 0:
                fields["started_at"] = now_ts()
            await self._store.update_job(ctx.job_id, **fields)
            await self._publish_job_frame(ctx)
        # turn 帧：running（spawn 成功）
        await self._publish_turn_frame(ctx)
        stderr_task = asyncio.get_running_loop().create_task(drain_stderr(proc.stderr))
        exit_code = await proc.wait()
        # 进程退出被观测到，不等于 baton 上报的事件已经处理完：事件帧可能还
        # 留在 socket 里等着被读。先等事件流排空，再做退出码对账（见
        # _wait_event_stream_drained 的说明）。
        await self._wait_event_stream_drained(ctx)
        stderr_tail = (await stderr_task).decode("utf-8", errors="replace")
        # 进程退出兜底冲刷（§7.3：聚合缓冲不丢；未闭合 → ended_at=None）
        await self.flush_aggregator(ctx, None)
        status, error_code, error_message = reconcile_exit(exit_code, ctx.stop_reason, stderr_tail)
        logger.info(
            "job %s 进程退出：exit=%s → %s（stop_reason=%s）",
            ctx.job_id,
            exit_code,
            status,
            ctx.stop_reason,
        )
        if ctx.job_id is not None:
            await self._store.update_job(
                ctx.job_id,
                status=status,
                exit_code=exit_code,
                error_code=error_code,
                error_message=None if error_message is None else error_message[:STDERR_TAIL_MAX],
                finished_at=now_ts(),
                # 等待信息只在 waiting_human 状态有意义：job 进终态即清空
                wait_kind=None,
                waiting_request_json=None,
            )
            await self._publish_job_frame(ctx)
        return JobOutcome(
            status=status,
            error_code=error_code,
            error_message=error_message,
            exit_code=exit_code,
        )

    # ---- 事件流排空 ----

    async def _wait_event_stream_drained(
        self, ctx, timeout: float = EVENT_STREAM_DRAIN_TIMEOUT
    ) -> None:
        """等 baton 的事件流排空（连接摘除）之后再做退出码对账。

        为什么必须等：baton 通过 WebSocket 上报 `turn_finished`，podium 收到
        这个事件时才会把 stop_reason 写进上下文（设计文档说的「先行置态」）。
        进程退出被观测到（proc.wait() 返回）并不代表这个事件已经处理完——
        事件帧可能还留在 socket 里等着被读。少了这一环就会把「还没处理」
        当成「没有」：读到的 stop_reason 是空，退出码 0 会被判成
        incomplete，模板里按 cancelled 做的转移就不命中，turn 被记成
        failed(no_transition)。

        怎么知道排空：服务端的 WebSocket 连接是在事件循环收尾时摘除的
        （internal/baton_ws 的 finally 里摘连接），连接摘除就等于这条连接
        上的帧全部处理完了，所以等连接摘除即可。

        边界：
        - 等要有上限：连接异常时不能把对账卡死，超时就按现状继续对账；
        - baton 根本没连上来时上下文里没有连接，直接跳过等待；
        - 重连时连接会被换成新的，最后一条连接关闭即摘除，等待自然结束。
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while ctx.connection is not None:
            if loop.time() >= deadline:
                logger.warning(
                    "job %s 等 baton 事件流排空超过 %.1f 秒，继续按现状对账",
                    ctx.job_id,
                    timeout,
                )
                return
            await asyncio.sleep(EVENT_STREAM_DRAIN_POLL_INTERVAL)

    # ---- 冲刷与帧 ----

    async def flush_aggregator(self, ctx, ts: str | None) -> None:
        """冲刷聚合缓冲并落库（turn_finished / 进程退出兜底；§7.3 消息不丢）。

        消息按 job 归因（job_id = 在途 job；简单 turn 为隐式 _main job）。
        """
        closed = ctx.aggregator.flush(ts)
        if closed is not None:
            row_id = await self._store.insert_message(
                turn_id=ctx.turn_id,
                session_id=ctx.session_id,
                message_id=closed.message_id,
                role=closed.role,
                origin="agent",
                subagent=closed.subagent,
                content_blocks=closed.content,
                content_text=closed.text,
                synthetic=closed.synthetic,
                started_at=closed.started_at,
                ended_at=closed.ended_at,
                job_id=ctx.job_id,
            )
            # message 帧：聚合闭合即推（兜底冲刷的消息同样推给订阅者）
            self._publish_message_frame(ctx, row_id, closed)

    async def _publish_turn_frame(self, ctx) -> None:
        """turn 帧广播（§8.4：创建 / 运行 / 终态每次变更推全量快照）。"""
        row = await self._store.get_turn(ctx.turn_id)
        if row is not None:
            self._bus.publish(
                session_id=ctx.session_id,
                turn_id=ctx.turn_id,
                frame={"frame": "turn", "turn_id": ctx.turn_id, "turn": turn_to_api(row)},
            )

    async def _publish_job_frame(self, ctx) -> None:
        """job 帧广播（§8.4 C3：job 状态每次变更推全量快照，含 formatter job）。"""
        if ctx.job_id is None:
            return
        row = await self._store.get_job(ctx.job_id)
        if row is not None:
            self._bus.publish(
                session_id=ctx.session_id,
                turn_id=ctx.turn_id,
                frame={"frame": "job", "turn_id": ctx.turn_id, "job": job_to_api(row)},
            )

    def _publish_message_frame(self, ctx, row_id: int, msg: AggregatedMessage) -> None:
        """message 帧广播（§8.4：聚合闭合即推，形态同历史接口条目）。"""
        self._bus.publish(
            session_id=ctx.session_id,
            turn_id=ctx.turn_id,
            frame={
                "frame": "message",
                "turn_id": ctx.turn_id,
                "message": msg.to_api(
                    id=row_id, turn_id=ctx.turn_id, session_id=ctx.session_id, origin="agent"
                ),
            },
        )
