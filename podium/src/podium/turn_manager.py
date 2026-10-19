"""turn_manager：发布 → 登记 → 委派 JobRunner 执行（设计文档 D3 / D13 / D14 / D16 / §6.4）。

职责边界（§5.2）：本模块管 turn 生命周期——发布校验、per-session 锁
（D13）、turn 行登记、令牌索引（D16）、取消 API、启动恢复、优雅关停；
「spawn → 监控 → 对账 → 冲刷」的执行细节委托 conductor.jobs.JobRunner
按 job 粒度执行（C1 起，简单 turn 也产生隐式 `_main` job 走同一路径）。

- **发布**：校验 prompt 块白名单 → per-session 锁内「查在途 → 插行 → 登记」
  （D13：锁只覆盖毫秒级临界区，第二个并发请求随即因在途校验失败被拒）；
- **隐式 job**：每个简单 turn 登记时同步插入一条 `_main` job 行
  （kind=step，conversation 为 NULL 等价主槽），messages / events 按
  job_id 归因；
- **启动恢复**（D14）：起监听之前把全部非终态 turn 与非终态 job 批量置
  incomplete（error_code=server_restarted），防止崩溃重启后 session 永久 409；
- **关停**（§6.7）：对在途 baton 发 SIGTERM，最多等 10 秒收尸（无孤儿双保险之一）。
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import secrets
from dataclasses import dataclass, field
from typing import Any, Protocol

from podium.aggregator import TurnAggregator
from podium.bus import Bus
from podium.conductor.jobs import (
    STDERR_TAIL_MAX,
    JobOutcome,
    JobRunner,
    reconcile_exit,
)
from podium.ids import new_command_id, new_job_id, new_turn_id, now_ts
from podium.serializers import turn_to_api
from podium.store import NONTERMINAL_STATUSES, Store
from podium.textutil import text_content

logger = logging.getLogger("podium.turn")

# 协议 §3：prompt[] 只允许 text / resource_link 两类块
ALLOWED_PROMPT_BLOCK_TYPES = {"text", "resource_link"}
SHUTDOWN_GRACE_SECONDS = 10.0

# 重导出：执行侧的对账矩阵与常量从此前的 turn_manager 位置迁移到
# conductor.jobs（既有导入路径保持可用）
__all__ = [
    "ActiveTurn",
    "CommandChannel",
    "InvalidPromptBlock",
    "SessionBusy",
    "SessionNotFound",
    "TurnManager",
    "STDERR_TAIL_MAX",
    "reconcile_exit",
    "validate_prompt_blocks",
]


class SessionBusy(Exception):
    """会话已有在途 turn（D13 互斥）。"""


class SessionNotFound(Exception):
    """会话不存在（发布锁内校验；API 层转 404，封堵与删除的交错竞态）。"""


class InvalidPromptBlock(ValueError):
    """prompt 块类型不在白名单（协议 §3 只允许 text / resource_link）。"""


class CommandChannel(Protocol):
    """可下发命令帧的连接通道（internal/baton_ws.BatonConnection 实现）。"""

    async def send_json(self, frame: dict) -> None:
        """把一帧命令序列化后写入 WS（协议 §3 命令下行）。"""
        ...


@dataclass
class ActiveTurn:
    """一个在途 turn 的内存上下文（token / 连接 / 进程只在内存，不落库）。

    简单 turn 的在途执行就是它的隐式 `_main` job：job_id 指向 jobs 表行，
    job_provider 是当前在途 job 的 provider（attach 校验依据；简单 turn
    与 turn 的 provider 相同）。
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
    # 行为与旧版逐字一致）；编排步骤的槽位寻址属 C3
    conversation: str | None = None
    # 格式修复重跑计数（同 job 重跑不新增行；重跑触发判定在 JobRunner）
    format_retry_count: int = 0
    baton_instance: str | None = None
    process: asyncio.subprocess.Process | None = None
    stop_reason: str | None = None  # turn_finished 事件先行置态
    task: asyncio.Task | None = field(default=None, repr=False)
    # 活动 WS 连接（/ws/baton attach 后由 baton_ws 挂上）
    connection: CommandChannel | None = None
    # 消息聚合器（§5.5；turn 生命周期 = 聚合器生命周期，进程退出兜底冲刷）
    aggregator: TurnAggregator = field(default_factory=TurnAggregator, repr=False)


def validate_prompt_blocks(prompt_blocks: list[dict]) -> None:
    """prompt 块白名单校验：非空列表 + 每块是 dict 且 type ∈ {text, resource_link}。"""
    if not isinstance(prompt_blocks, list) or not prompt_blocks:
        raise InvalidPromptBlock("prompt 不能为空（必须至少一个块）")
    for block in prompt_blocks:
        if not isinstance(block, dict) or block.get("type") not in ALLOWED_PROMPT_BLOCK_TYPES:
            raise InvalidPromptBlock(
                f"prompt 块类型不在白名单（只允许 {sorted(ALLOWED_PROMPT_BLOCK_TYPES)}）"
            )


class TurnManager:
    """turn 生命周期管理：发布 / 登记 / 取消 / 恢复 / 关停（执行委托 JobRunner）。"""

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
        self._runner = JobRunner(store, bus, baton_exec, spawn_env=spawn_env)
        self._locks: dict[str, asyncio.Lock] = {}
        self._active: dict[str, ActiveTurn] = {}  # session_id -> ctx
        self._tokens: dict[str, ActiveTurn] = {}  # token -> ctx（D16 握手比对集合）

    @property
    def server_base_url(self) -> str:
        """spawn 注入的 server 地址（透传给 JobRunner）。"""
        return self._runner.server_base_url

    @server_base_url.setter
    def server_base_url(self, value: str) -> None:
        self._runner.server_base_url = value

    # ---- D16：令牌 ----

    def resolve_token(self, token: str | None) -> ActiveTurn | None:
        """令牌 → turn 上下文（对在途 turn 令牌全集逐个恒定时间比对）。"""
        if not token:
            return None
        for expected, ctx in self._tokens.items():
            if hmac.compare_digest(expected, token):
                return ctx
        return None

    # ---- 连接管理（/ws/baton 用） ----

    def attach_connection(self, ctx: ActiveTurn, connection) -> None:
        """attach 完成后挂上活动连接（命令下发的通道）。"""
        ctx.connection = connection

    def detach_connection(self, ctx: ActiveTurn, connection) -> None:
        """连接断开后摘除（幂等；重连会挂新连接）。"""
        if ctx.connection is connection:
            ctx.connection = None

    async def send_command(self, ctx: ActiveTurn, cmd: str, extra: dict | None = None) -> bool:
        """经活动连接下发命令帧（无活动连接返回 False，由调用方走兜底路径）。"""
        connection = ctx.connection
        if connection is None:
            return False
        frame: dict[str, Any] = {
            "frame": "command",
            "cmd": cmd,
            "cmd_id": new_command_id(),
            "session_id": ctx.session_id,
        }
        frame.update(extra or {})
        await connection.send_json(frame)
        return True

    async def cancel_turn(self, ctx: ActiveTurn) -> bool:
        """下发 cancel_turn 命令（S2 取消 API 的命令路径；无连接由调用方 SIGTERM 兜底）。"""
        return await self.send_command(ctx, "cancel_turn")

    # ---- 取消 API（§6.5：命令优先 / SIGTERM 兜底） ----

    def active_turn_by_id(self, turn_id: str) -> ActiveTurn | None:
        """按 turn id 找在途上下文（在途数量级极小，线性查找无碍）。"""
        for ctx in self._active.values():
            if ctx.turn_id == turn_id:
                return ctx
        return None

    async def cancel(self, ctx: ActiveTurn) -> str:
        """取消在途 turn（§6.5）：有活动连接优先发命令，无连接向进程发 SIGTERM。

        返回实际采取的手段："command" | "sigterm" | "none"（无连接且无进程，
        例如 spawn 尚未落地；turn 会按既定路径走到终态）。
        """
        if ctx.connection is not None and await self.cancel_turn(ctx):
            return "command"
        proc = ctx.process
        if proc is not None and proc.returncode is None:
            proc.terminate()
            logger.info("turn %s 取消：无活动连接，已向 baton 发送 SIGTERM", ctx.turn_id)
            return "sigterm"
        return "none"

    # ---- 发布 ----

    async def publish_turn(
        self,
        *,
        session_id: str,
        provider: str,
        workdir: str,
        prompt_blocks: list[dict],
        agent: str | None = None,
        thought_level: str | None = None,
    ) -> ActiveTurn:
        """发布一个 turn：校验 → 登记（锁内）→ 异步执行。返回在途上下文。"""
        validate_prompt_blocks(prompt_blocks)
        ctx = await self.open_turn(
            session_id=session_id,
            provider=provider,
            workdir=workdir,
            prompt_blocks=prompt_blocks,
            agent=agent,
            thought_level=thought_level,
        )
        ctx.task = asyncio.get_running_loop().create_task(self._run_turn(ctx))
        return ctx

    async def open_turn(
        self,
        *,
        session_id: str,
        provider: str,
        workdir: str,
        prompt_blocks: list[dict],
        agent: str | None = None,
        thought_level: str | None = None,
        ensure_session: bool = True,
    ) -> ActiveTurn:
        """登记在途 turn（不 spawn）：锁内「查会话 → 查在途 → 插行 → 登记」。

        同时插入隐式 `_main` job 行（C1：简单 turn 的执行单位；messages /
        events 按其 job_id 归因）。ensure_session=True 时在锁内校验会话存在
        （SessionNotFound）——与 DELETE 共用同一把锁（D13），封堵「校验存在 /
        无在途」与删除之间的交错竞态。测试与 /ws/baton 单测可直接用它拿到
        令牌与上下文（不经过真实子进程）。
        """
        lock = self._locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            if ensure_session and not await self._store.session_exists(session_id):
                raise SessionNotFound(f"session 不存在：{session_id}")
            active = await self._store.get_active_turn(session_id)
            if active is not None:
                raise SessionBusy(f"session 已有在途 turn：{active['turn_id']}")
            turn_id = new_turn_id()
            job_id = new_job_id()
            now = now_ts()
            await self._store.insert_turn(
                turn_id=turn_id,
                session_id=session_id,
                provider=provider,
                agent=agent,
                thought_level=thought_level,
                workdir=workdir,
                prompt_blocks=prompt_blocks,
                status="pending",
                created_at=now,
            )
            # 隐式 `_main` job（§4.0 不变量：每个 turn 至少有一个 job；
            # conversation 为 NULL，等价主槽）
            await self._store.insert_job(
                job_id=job_id,
                turn_id=turn_id,
                session_id=session_id,
                kind="step",
                step_id="_main",
                iteration=1,
                seq=1,
                provider=provider,
                agent=agent,
                workdir=workdir,
                conversation=None,
                thought_level=thought_level,
                prompt_json=json.dumps(prompt_blocks, ensure_ascii=False),
                status="pending",
                created_at=now,
            )
            # user prompt 落库（§7.3：发布请求内同步完成，保证历史可见；
            # origin=podium，message_id 由 podium 合成，发布即闭合；
            # 归因到隐式 _main job）
            await self._store.insert_message(
                turn_id=turn_id,
                session_id=session_id,
                message_id=f"p_{turn_id}",
                role="user",
                origin="podium",
                content_blocks=prompt_blocks,
                content_text=text_content(prompt_blocks),
                started_at=now,
                ended_at=now,
                job_id=job_id,
            )
            ctx = ActiveTurn(
                turn_id=turn_id,
                session_id=session_id,
                provider=provider,
                agent=agent,
                workdir=workdir,
                prompt_blocks=prompt_blocks,
                token=secrets.token_urlsafe(32),
                created_at=now,
                thought_level=thought_level,
                job_id=job_id,
                job_provider=provider,
            )
            self._active[session_id] = ctx
            self._tokens[ctx.token] = ctx
            # turn 帧：pending（创建）即推（订阅者先于 spawn 收到创建快照）
            await self._publish_turn_frame(ctx)
            return ctx

    def session_lock(self, session_id: str) -> asyncio.Lock:
        """会话的发布锁（D13：DELETE 与发布共用，调用方显式 async with）。"""
        return self._locks.setdefault(session_id, asyncio.Lock())

    # ---- 执行（委派 JobRunner）与终态 ----

    async def _run_turn(self, ctx: ActiveTurn) -> None:
        """执行隐式 _main job（spawn/监控/对账/冲刷在 JobRunner）→ turn 终态落库。"""
        outcome: JobOutcome = await self._runner.run_job(ctx)
        await self._finalize(
            ctx,
            status=outcome.status,
            error_code=outcome.error_code,
            error_message=outcome.error_message,
            exit_code=outcome.exit_code,
        )

    async def _publish_turn_frame(self, ctx: ActiveTurn) -> None:
        """turn 帧广播（§8.4：创建 / 运行 / 终态每次变更推全量快照）。"""
        row = await self._store.get_turn(ctx.turn_id)
        if row is not None:
            self._bus.publish(
                session_id=ctx.session_id,
                turn_id=ctx.turn_id,
                frame={"frame": "turn", "turn_id": ctx.turn_id, "turn": turn_to_api(row)},
            )

    async def _finalize(
        self,
        ctx: ActiveTurn,
        *,
        status: str,
        error_code: str | None = None,
        error_message: str | None = None,
        exit_code: int | None = None,
    ) -> None:
        """终态落库 + 释放活跃映射 / 令牌 + 总线广播（唯一释放出口）。"""
        fields: dict[str, Any] = {"status": status, "finished_at": now_ts()}
        if exit_code is not None:
            fields["exit_code"] = exit_code
        if error_code is not None:
            fields["error_code"] = error_code
        if error_message is not None:
            fields["error_message"] = error_message
        await self._store.update_turn(ctx.turn_id, **fields)

        if self._active.get(ctx.session_id) is ctx:
            self._active.pop(ctx.session_id, None)
        self._tokens.pop(ctx.token, None)
        # D13：session 无在途 turn 后清理锁字典条目（防无限增长）
        lock = self._locks.get(ctx.session_id)
        if lock is not None:
            async with lock:
                if ctx.session_id not in self._active:
                    self._locks.pop(ctx.session_id, None)

        # turn 帧：终态（对账后全量快照）
        await self._publish_turn_frame(ctx)

    # ---- 生命周期 ----

    async def recover_on_startup(self) -> int:
        """启动恢复（D14）：全部非终态 turn 与非终态 job 置 incomplete。

        必须在起监听之前调用。
        """
        count = await self._store.mark_nonterminal_incomplete("server_restarted", now_ts())
        job_count = await self._store.mark_nonterminal_jobs_incomplete("server_restarted", now_ts())
        if count or job_count:
            logger.warning(
                "启动恢复：%s 个非终态 turn、%s 个非终态 job 置 incomplete（server_restarted）",
                count,
                job_count,
            )
        return count

    async def shutdown_gracefully(self, timeout: float = SHUTDOWN_GRACE_SECONDS) -> None:
        """关停（§6.7）：对在途 baton 发 SIGTERM，最多等 timeout 秒收尸，超时硬杀。

        进程退出后还要等对账任务跑完（finalize 落库必须在关库之前完成）。
        """
        active = list(self._active.values())
        if not active:
            return
        procs = [
            ctx.process
            for ctx in active
            if ctx.process is not None and ctx.process.returncode is None
        ]
        for proc in procs:
            proc.terminate()
        try:
            async with asyncio.timeout(timeout):
                await asyncio.gather(*(proc.wait() for proc in procs))
        except TimeoutError:
            logger.warning("关停超时（%.0fs），对残余 baton 硬杀", timeout)
            for proc in procs:
                if proc.returncode is None:
                    proc.kill()
        # 对账任务收尾（kill 后 proc.wait 立即返回，任务会很快跑完）
        tasks = [ctx.task for ctx in active if ctx.task is not None and not ctx.task.done()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    # ---- 查询 ----

    def active_turn(self, session_id: str) -> ActiveTurn | None:
        """会话的在途上下文（无则 None）。"""
        return self._active.get(session_id)

    @property
    def active_count(self) -> int:
        return len(self._active)

    @staticmethod
    def nonterminal_statuses() -> tuple[str, ...]:
        return NONTERMINAL_STATUSES
