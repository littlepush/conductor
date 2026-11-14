"""单 turn 状态机与父进程死亡检测（设计文档 §2.11 / §3.3）。

每 turn 一个 baton 进程，状态单向流转：

    INIT → ATTACHED → ESTABLISHED → WAIT_PROMPT → RUNNING → FINISHED / FAILED

- attach：WS 握手，被拒即终态（退出码 3）；
- establish：binding 交换 + 打开会话 + session_started 事件上行（编排方回调）；
- wait_prompt：等待 server 下发的 prompt 命令（收到 session_started 后才下发）；
  每进程只应收到一条 prompt，第二条视为协议违反，回 error（duplicate_prompt）；
- running：session 事件流经单出口顺序上行；cancel_turn → session/cancel；
  turn_finished 必达（流异常终止时合成 error 结尾）；
- 命令级失败约定（§2.9）：unknown_command / bad_params / session_mismatch /
  duplicate_prompt，error 事件回填 cmd_id。

父进程死亡检测（§2.11，P5 落地）：Linux prctl(PR_SET_PDEATHSIG) 尽力注册 +
通用轮询 getppid() 变化（间隔默认 1s）；server 死 → baton 随即退出（无孤儿）。
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import os
from collections.abc import AsyncIterator, Callable
from enum import Enum
from typing import Any

from baton.events import (
    EVENT_ERROR,
    EVENT_TURN_FINISHED,
    BatonEvent,
    make_event,
)
from baton.providers.base import TurnContext
from baton.upstream.buffer import BufferOverflow
from baton.upstream.ws import WsChannel

# 父进程死亡检测参数（§2.11：间隔 1s，开销可忽略）
PARENT_POLL_INTERVAL = 1.0
_PR_SET_PDEATHSIG = 1  # Linux prctl 选项
_SIGTERM = 15
_SIGKILL = 9


class TurnState(Enum):
    """单 turn 状态机的状态。"""

    INIT = "init"
    ATTACHED = "attached"
    ESTABLISHED = "established"
    WAIT_PROMPT = "wait_prompt"
    RUNNING = "running"
    FINISHED = "finished"
    FAILED = "failed"


class TurnRunner:
    """单 turn 的状态机与命令处理。事件上行走通道单出口（暂存 + 断线整体重发）。"""

    def __init__(
        self,
        channel: WsChannel,
        ctx: TurnContext,
        baton_instance: str,
    ) -> None:
        self._channel = channel
        self._ctx = ctx
        self._baton_instance = baton_instance
        self.state = TurnState.INIT
        self._command_queue: asyncio.Queue = asyncio.Queue()
        self._valid_prompt_received = False
        self._cancel_event = asyncio.Event()
        # 在途会话：人工请求决定命令要交给它执行（run_turn 时填入）
        self._session: Any = None
        channel.on_command = self.handle_command

    # ---- 命令入口（通道收循环回调，同步） ----

    def handle_command(self, cmd: dict) -> None:
        """命令分发：cancel 置位、prompt 入队或拒绝、人工请求决定转交会话、未知命令回 error。"""
        name = cmd.get("cmd")
        if name == "cancel_turn":
            self._cancel_event.set()
            return
        if name == "prompt":
            if self._valid_prompt_received or self.state in (
                TurnState.RUNNING,
                TurnState.FINISHED,
                TurnState.FAILED,
            ):
                # §2.9：每个进程只应收到一条 prompt，第二条视为协议违反
                self._fire_error(
                    "duplicate_prompt",
                    "prompt already received for this turn",
                    recoverable=False,
                    cmd_id=cmd.get("cmd_id"),
                )
                return
            self._command_queue.put_nowait(cmd)
            return
        if name == "human_request_resolve":
            self._handle_human_request_resolve(cmd)
            return
        self._fire_error(
            "unknown_command",
            f"unknown command: {name}",
            recoverable=False,
            cmd_id=cmd.get("cmd_id"),
        )

    # ---- 阶段 ----

    async def attach(self) -> dict:
        """INIT → ATTACHED：WS attach 握手（被拒抛 AttachRejected，终态）。"""
        if self.state is not TurnState.INIT:
            raise RuntimeError(
                f"attach can only be called in the INIT state (current {self.state})"
            )
        ack = await self._channel.connect_and_attach()
        self.state = TurnState.ATTACHED
        return ack

    async def establish(self, events: AsyncIterator[BatonEvent]) -> None:
        """ATTACHED → ESTABLISHED：上行建立阶段事件（session_started 等，编排方回调产出）。"""
        if self.state is not TurnState.ATTACHED:
            raise RuntimeError(
                f"establish can only be called in the ATTACHED state (current {self.state})"
            )
        async for event in events:
            await self.send_event(event)
        self.state = TurnState.ESTABLISHED

    async def wait_prompt(self) -> tuple[str | None, list[dict]]:
        """Receive accepted prompt blocks after checking command identity and shape.

        The producer owns prompt resource validation. This receiver checks the
        session, command state, and required frame fields without another block allowlist.
        """
        if self.state is not TurnState.ESTABLISHED:
            raise RuntimeError(
                f"wait_prompt can only be called in the ESTABLISHED state (current {self.state})"
            )
        self.state = TurnState.WAIT_PROMPT
        while True:
            cmd = await self._command_queue.get()
            cmd_id = cmd.get("cmd_id")
            if cmd.get("session_id") != self._ctx.session_id:
                self._send_error_nowait(
                    "session_mismatch", "session does not match the connection", cmd_id
                )
                continue
            blocks = cmd.get("prompt")
            if not isinstance(blocks, list) or not blocks:
                self._send_error_nowait(
                    "bad_params", "prompt is missing or is not a list of blocks", cmd_id
                )
                continue
            self._valid_prompt_received = True
            # 已接受合法 prompt：排队中的其余 prompt 均为协议违反（§2.9）
            while not self._command_queue.empty():
                extra = self._command_queue.get_nowait()
                self._fire_error(
                    "duplicate_prompt",
                    "prompt already received for this turn",
                    recoverable=False,
                    cmd_id=extra.get("cmd_id"),
                )
            return cmd_id if isinstance(cmd_id, str) else None, blocks

    async def run_turn(self, session, blocks: list[dict], output_mode: str = "stream") -> str:
        """RUNNING：执行 turn，事件流单出口上行，返回 stop_reason。

        turn_finished 必达（§2.7 保证 6）：流异常终止时合成 error 结尾。
        """
        if self.state is not TurnState.WAIT_PROMPT:
            raise RuntimeError(
                f"run_turn can only be called in the WAIT_PROMPT state (current {self.state})"
            )
        self.state = TurnState.RUNNING
        self._session = session
        stop_reason: str | None = None

        async def watcher() -> None:
            """cancel_turn 命令 → session/cancel（不等下一条事件才触发）。"""
            await self._cancel_event.wait()
            with contextlib.suppress(Exception):
                await session.cancel()

        watcher_task = asyncio.create_task(watcher())
        try:
            stream = session.prompt(self._ctx, blocks)
            if output_mode == "message":
                from baton.output_mode import apply_output_mode

                stream = apply_output_mode(stream)
            async for event in stream:
                await self.send_event(event)
                if event.event == EVENT_TURN_FINISHED:
                    stop_reason = str(event.data.get("stop_reason"))
        finally:
            watcher_task.cancel()

        if stop_reason is None:
            # 流异常终止：合成 error 结尾，server 侧状态机不悬空
            await self.send_event(self._synthetic_finished())
            stop_reason = "error"

        self.state = TurnState.FAILED if stop_reason == "error" else TurnState.FINISHED
        return stop_reason

    async def send_event(self, event: BatonEvent) -> None:
        """事件单出口上行（通道内暂存 + 断线整体重发）。"""
        await self._channel.send_event_frame(event.to_dict())

    def _handle_human_request_resolve(self, cmd: dict) -> None:
        """人工请求决定命令（human_request_resolve）：转交在途会话执行。

        命令字段（协议文档 §3）：
        - request_id：对应挂起请求的标识（必需）；
        - action：terminate（终止本轮）、answer（给出答案）或 decline（用户
          拒绝做选择——Issue #102 起由 baton 合成成 DECLINE_TEXT 文本应答，
          让 agent 用推荐答案继续，不是取消提问）；
        - choice / text：单问题 answer 时的选项与补充说明（decline 两者恒空）；
        - answers：多问题 answer 时的逐问答案（{choice, text} 对象数组，顺序
          与请求 questions 一致，每问可选项 + 自由输入；decline 恒不带）；
        - job_id：baton 不感知（启动参数与 attach 帧都不带 job_id），
          仅供 server 内部路由与日志关联，忽略即可。
        """
        cmd_id = cmd.get("cmd_id")
        if cmd.get("session_id") != self._ctx.session_id:
            self._fire_error(
                "session_mismatch",
                "session does not match the connection",
                recoverable=False,
                cmd_id=cmd_id,
            )
            return
        session = self._session
        if session is None:
            self._fire_error(
                "bad_params",
                "no running session for this turn, the human request decision cannot run",
                recoverable=False,
                cmd_id=cmd_id,
            )
            return
        resolved = session.resolve_human_request(
            cmd.get("request_id"),
            cmd.get("action"),
            cmd.get("choice"),
            cmd.get("text"),
            cmd.get("answers"),
        )
        if not resolved:
            # 迟到的决定（请求已被解除或从未存在）：幂等回绝，不影响 turn
            self._fire_error(
                "bad_params",
                f"the human request decision found no matching suspended request: "
                f"request_id={cmd.get('request_id')}",
                recoverable=True,
                cmd_id=cmd_id,
            )

    def request_cancel(self) -> None:
        """请求取消在途 turn（SIGTERM 优雅路径与 cancel_turn 命令共用入口）。

        效果等同 cancel_turn 命令：session/cancel → turn_finished(cancelled)
        → 优雅关闭 → 退出码 0（取消是正常终态，§2.11）。
        """
        self._cancel_event.set()

    async def wait_cancel(self) -> None:
        """Await a cancel request (the SIGTERM handler or the cancel_turn command).

        The pre-run guard in app.py races this against session establishment
        (Issue #229): without the race, a cancel that arrives while the
        provider is still being set up is only observed inside run_turn,
        which is never reached — the process waits forever.
        """
        await self._cancel_event.wait()

    async def abort_cancelled(self) -> None:
        """Best-effort report of a cancel that arrived before run_turn (Issue #229).

        The run_turn path emits turn_finished(cancelled) through the event
        stream; before run_turn there is no stream running, so the same frame
        is synthesized over the raw channel (unbuffered, best effort). The
        server reconciles exit 0 + stop_reason=cancelled into the cancelled
        terminal state, keeping the graceful SIGTERM path over all phases.
        """
        await self._send_raw_turn_finished("cancelled")

    async def abort_startup_timeout(self, timeout_seconds: float) -> None:
        """Best-effort report of a pre-run timeout: error + synthetic turn_finished (Issue #229).

        Raw (unbuffered) sends — the process exits right after with code 4;
        the server carries the stdout line into the error message and
        reconciles the turn to the error terminal state.
        """
        error = make_event(
            EVENT_ERROR,
            {
                "code": "startup_timeout",
                "message": (
                    "the agent did not complete session establishment within "
                    f"{timeout_seconds:.0f}s"
                ),
                "recoverable": False,
            },
            ctx_session_id=self._ctx.session_id,
            provider=self._ctx.provider,
            baton_instance=self._baton_instance,
        )
        with contextlib.suppress(Exception):
            await self._channel.send_raw(error.to_dict())
        await self._send_raw_turn_finished("error")

    async def _send_raw_turn_finished(self, stop_reason: str) -> None:
        event = make_event(
            EVENT_TURN_FINISHED,
            {
                "stop_reason": stop_reason,
                "usage": None,
                "duration_ms": None,
                "open_tool_calls": [],
            },
            ctx_session_id=self._ctx.session_id,
            provider=self._ctx.provider,
            baton_instance=self._baton_instance,
        )
        with contextlib.suppress(Exception):
            await self._channel.send_raw(event.to_dict())

    async def abort_overflow(self) -> None:
        """暂存超上限的放弃路径：尽力直发 error + 合成 turn_finished（不经暂存）。"""
        error = make_event(
            EVENT_ERROR,
            {
                "code": "buffer_overflow",
                "message": "event buffer over the limit, giving up this turn",
                "recoverable": False,
            },
            ctx_session_id=self._ctx.session_id,
            provider=self._ctx.provider,
            baton_instance=self._baton_instance,
        )
        with contextlib.suppress(Exception):
            await self._channel.send_raw(error.to_dict())
        with contextlib.suppress(Exception):
            await self._channel.send_raw(self._synthetic_finished().to_dict())

    async def finish(self) -> None:
        """优雅关闭通道（close 握手保证送达；超时由通道直接放弃）。"""
        await self._channel.close()

    # ---- 内部 ----

    def _synthetic_finished(self) -> BatonEvent:
        return make_event(
            EVENT_TURN_FINISHED,
            {"stop_reason": "error", "usage": None, "duration_ms": None, "open_tool_calls": []},
            ctx_session_id=self._ctx.session_id,
            provider=self._ctx.provider,
            baton_instance=self._baton_instance,
        )

    def _send_error_nowait(self, code: str, message: str, cmd_id: object) -> None:
        """校验类失败：回 error（回填 cmd_id）并继续等待合法 prompt。"""
        event = make_event(
            EVENT_ERROR,
            {"code": code, "message": message, "recoverable": code == "bad_params"},
            ctx_session_id=self._ctx.session_id,
            provider=self._ctx.provider,
            baton_instance=self._baton_instance,
            cmd_id=cmd_id if isinstance(cmd_id, str) else None,
        )
        self._schedule_send(event)

    def _fire_error(self, code: str, message: str, recoverable: bool, cmd_id: object) -> None:
        event = make_event(
            EVENT_ERROR,
            {"code": code, "message": message, "recoverable": recoverable},
            ctx_session_id=self._ctx.session_id,
            provider=self._ctx.provider,
            baton_instance=self._baton_instance,
            cmd_id=cmd_id if isinstance(cmd_id, str) else None,
        )
        self._schedule_send(event)

    def _schedule_send(self, event: BatonEvent) -> None:
        async def _send() -> None:
            with contextlib.suppress(BufferOverflow, ConnectionError):
                await self.send_event(event)

        asyncio.get_running_loop().create_task(_send())


# ---- 父进程死亡检测（§2.11，P5 落地） ----


def set_pdeathsig(sig: int = _SIGTERM) -> bool:
    """Linux prctl(PR_SET_PDEATHSIG)：父进程死亡时内核直接给 baton 发信号。

    尽力而为：非 Linux / libc 不可用返回 False；prctl 失败（返回 -1）同样
    返回 False（轮询兜底仍在）。
    """
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        return libc.prctl(_PR_SET_PDEATHSIG, sig, 0, 0, 0) == 0
    except Exception:  # noqa: BLE001 - 尽力而为的注册，失败走轮询兜底
        return False


async def watch_parent_die(
    on_death: Callable[[], None],
    *,
    interval: float = PARENT_POLL_INTERVAL,
    initial_ppid: int | None = None,
    get_ppid: Callable[[], int] = os.getppid,
) -> None:
    """轮询父进程死亡：getppid() 变化（被收养）即触发 on_death（§2.11）。

    initial_ppid / get_ppid 可注入（测试用）；生产用默认值。
    触发后返回（调用方负责退出路径）。
    """
    baseline = initial_ppid if initial_ppid is not None else get_ppid()
    while True:
        await asyncio.sleep(interval)
        if get_ppid() != baseline:
            on_death()
            return


def _preexec_set_pdeathsig(sig: int = _SIGKILL) -> None:
    """子进程 preexec 钩子：为「即将 exec 的子进程」注册 PDEATHSIG。

    用途（PDEATHSIG 双保险的内核侧）：agent 子进程的父是 baton——baton 无论
    以何种方式死亡（含 os._exit 跳过清理），内核都会把 sig 发给 agent，
    保证不留孤儿。信号用 SIGKILL：不可被 agent 捕获或忽略。仅在 preexec_fn
    中调用（fork 后、exec 前的窗口内执行）。
    """
    try:
        libc = ctypes.CDLL(None)
        libc.prctl(_PR_SET_PDEATHSIG, sig, 0, 0, 0)
    except Exception:  # noqa: BLE001 - 尽力而为，失败不影响 spawn
        pass
