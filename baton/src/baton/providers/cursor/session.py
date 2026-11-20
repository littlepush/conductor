"""cursor 模式的 Provider 与 AgentSession 实现（print stream-json 私有方言）。

run 通道是 `cursor-agent -p --output-format stream-json --stream-partial-output`
（catalog args 固定参数 + 会话层按启动参数追加 --resume / --mode / --model）：
每 turn 一个 print 进程、prompt 经 stdin 下发、stdout 逐行 JSON 事件。
进程在收到 stdin 的 prompt 之前阻塞（实测 2026.11.05-86047df），因此 spawn
发生在 prompt() 内；open_session 只记录会话参数，不 spawn。

与 ACP 的结构差异（对齐 zcode 先例的处理方式）：
- 无 initialize 握手——能力摘要是适配层按已知事实给出的静态描述；
- binding 命中时 spawn 参数带 `--resume <旧 session_id>`（print 语义：接续
  上下文、不重放历史），resumed 记 "resume"；
- turn 终态靠事件流的 result 事件（success → end_turn，其余 subtype → error）
  判定，result 的 usage 五分类经 build_turn_usage 组装 turn_finished.usage；
- 取消 = kill 进程（SIGTERM 实测退出码 143、无 result 事件）+ 合成 cancelled。

事件流：stdout 逐行事件经 providers/cursor/events.py 翻译成 ACP 形态 update
后交给既有 acp/normalizer 归一化——消息分段、工具行为判定、targets 绝对化
零重复实现。`-f` 恒放行使人工请求能力不存在（yolo 语义，kimi default_mode
先例）：resolve_human_request 恒 False、无 human_request 事件。

usage 键形（真机实测）：inputTokens / outputTokens / cacheReadTokens（无 d）/
cacheWriteTokens / reasoningTokens，inputTokens 不含 cacheReadTokens
（样本 76 < 12288 数学上不可能包含）——直接交 build_turn_usage，不需做减法。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from dataclasses import replace
from typing import TYPE_CHECKING

from baton.catalog import (
    ProviderEntry,
    StartupCheckError,
    fidelity_of,
    provider_binary_error,
    resolve_provider_binary,
)
from baton.events import (
    EVENT_ERROR,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    BatonEvent,
    make_event,
)
from baton.protocol.prompt import prompt_text
from baton.providers.acp.normalizer import Normalizer
from baton.providers.acp.session import new_baton_instance
from baton.providers.base import Binding, TurnContext, build_turn_usage
from baton.providers.cursor.events import (
    TURN_TIMEOUT_SECONDS,
    CursorEventTranslator,
    TurnOutcome,
)
from baton.providers.no_response import NoResponsePolicy, NoResponseWatch
from baton.providers.process_io import drain_stderr_lines
from baton.turn import _preexec_set_pdeathsig

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

logger = logging.getLogger("baton.cursor.session")

# prompt 摘要截断长度（turn_started 的 prompt_summary）
_SUMMARY_MAX = 50

# open_session 阶段可用的 mode 词表（与 metadata 主通道 configOptions[mode]
# 同源；agent 参数按词表校验，未收录即启动自检失败退出码 2——对齐评审决策 11）
_KNOWN_MODES = ("agent", "plan", "ask")

_STOP_ERROR = "error"


class CursorAgentInfo:
    """cursor print 通道无 initialize 握手，能力摘要由适配层按已知事实给出。"""

    agent_name = "cursor"
    agent_version: str | None = None

    def capability_summary(self) -> str:
        """probe / session_started 用的人类可读能力摘要。"""
        return "stream-json events, resume, mode(agent/plan/ask), model, per-turn usage"


class CursorProvider:
    """cursor 模式 provider：每 turn 一个 print 进程（spawn 在 prompt 内）。"""

    def __init__(
        self,
        entry: ProviderEntry,
        *,
        no_response: NoResponsePolicy | None = None,
    ) -> None:
        self._entry = entry
        self.name = entry.name
        self.mode = entry.mode
        # 无响应双计时（Issue #278）：server spawn 时下发，未传 = 关闭
        self._no_response = no_response

    async def start(self) -> None:
        """启动自检：三层解析可执行文件。不 spawn 进程。

        校验通过后把 command 换成解析出的绝对路径——PATH 里没有该命令时
        照样能拉起 agent（设计决定 D-7 的三层解析，与 exec 模式同款）。
        """
        resolution = resolve_provider_binary(self._entry)
        if not resolution.path:
            raise StartupCheckError(provider_binary_error(self._entry, resolution))
        self._entry = replace(self._entry, command=resolution.path)

    async def open_session(
        self,
        workdir: str,
        binding: Binding | None,
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        *,
        human_request_wait: bool = True,
    ) -> CursorSession:
        """记录会话参数并返回会话对象（spawn 延迟到 prompt 内）。

        --agent 即 cursor 的执行模式（agent / plan / ask），未知值 →
        StartupCheckError（退出码 2，对齐评审决策 11；agent 是缺省模式不传参）。
        --thought-level 无对应能力（档位编在 modelId 方括号参数里）→ 降级
        不抛异常，原因记录在 session.thought_level_apply_error。
        --model 直接透传（metadata models 条目 id 即 CLI 的 modelId 形态）。
        human_request_wait 不使用（print 通道无人工请求），保留签名对齐协议。
        """
        if agent is not None and agent not in _KNOWN_MODES:
            known = "/".join(_KNOWN_MODES)
            raise StartupCheckError(
                f"agent is not accepted: {agent} is not in the list of agents available "
                f'in provider "{self.name}" ({known})'
            )
        session = CursorSession(
            entry=self._entry,
            workdir=workdir,
            baton_instance=new_baton_instance(),
            resume_session_id=binding.agent_session_id if binding is not None else None,
            mode=agent,
            model=model,
            no_response=self._no_response,
        )
        if thought_level:
            session.thought_level_apply_error = (
                "thought_level_apply_failed: the provider declares no thought_level option "
                "(the level is encoded in the model id's bracket arguments), "
                f"so the level cannot be set: {thought_level}"
            )
        return session

    async def stop(self) -> None:
        """provider 级资源回收：无。"""


class CursorSession:
    """一次 cursor 会话：单 turn 子进程执行，产出归一化事件流。

    print 进程与 turn 一一对应（跑完即退出）；同一 chat session 的多个 turn
    经 `--resume <session_id>` 接续上下文，session_id 由首个 turn 的
    system/init 事件产生（spawn 时 CLI 阻塞读 stdin，故在 prompt 内捕获）。
    """

    def __init__(
        self,
        entry: ProviderEntry,
        workdir: str,
        baton_instance: str,
        resume_session_id: str | None = None,
        mode: str | None = None,
        model: str | None = None,
        no_response: NoResponsePolicy | None = None,
    ) -> None:
        self._entry = entry
        self._workdir = workdir
        self._baton_instance = baton_instance
        self._resume_session_id = resume_session_id
        self._mode = mode
        self._model = model
        self._proc: asyncio.subprocess.Process | None = None
        self._cancel_requested = False
        # binding 命中且 id 非空 → resume 接续；否则 new（首 turn）
        self.resumed = "resume" if resume_session_id else "new"
        # 由 system/init 事件填充；new 情况在 prompt 中途才产生
        self.agent_session_id = resume_session_id or ""
        # thought_level 降级原因：None = 未尝试或已生效
        self.thought_level_apply_error: str | None = None
        # model 无运行时校验通道（print 模式不回显生效结果），不预置降级
        self.model_apply_error: str | None = None
        # 无响应双计时（Issue #278）：spawn 未传时为 None = 关闭，行为不变
        self._no_response = no_response
        self._agent_info = CursorAgentInfo()

    # ---- 属性 ----

    @property
    def fidelity(self) -> str:
        """保真度静态标定：catalog missing 非空即 partial（标定逻辑归 catalog）。"""
        return fidelity_of(self._entry)

    @property
    def agent_info(self) -> CursorAgentInfo:
        return self._agent_info

    @property
    def baton_instance(self) -> str:
        return self._baton_instance

    # ---- turn 执行 ----

    async def prompt(self, turn: TurnContext, blocks: list[dict]) -> AsyncIterator[BatonEvent]:
        """执行一个 turn：spawn → stdin 下发 prompt → 逐行事件翻译 → turn_finished。

        事件顺序：turn_started → message_chunk / tool_call… → turn_finished。
        终态判据是 result 事件；进程异常退出 / 超时 / 取消按对应语义合成收尾。
        """
        normalizer = Normalizer(
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id or None,
            workdir=self._workdir,
        )
        content = prompt_text(blocks)
        yield make_event(
            EVENT_TURN_STARTED,
            {"prompt_summary": content[:_SUMMARY_MAX], "block_count": len(blocks)},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id or None,
        )

        argv = list(self._entry.args)
        if self._resume_session_id:
            argv.extend(["--resume", self._resume_session_id])
        if self._mode and self._mode != "agent":
            argv.extend(["--mode", self._mode])
        if self._model:
            argv.extend(["--model", self._model])
        self._proc = await asyncio.create_subprocess_exec(
            self._entry.command,
            *argv,
            cwd=self._workdir,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            # PDEATHSIG 双保险（内核侧）：baton 死 → 内核终止 print 子进程
            preexec_fn=_preexec_set_pdeathsig,
        )
        assert self._proc.stdin is not None
        self._proc.stdin.write(content.encode("utf-8"))
        await self._proc.stdin.drain()
        self._proc.stdin.close()

        stderr_tail: list[str] = []
        stderr_task = asyncio.create_task(drain_stderr_lines(self._proc.stderr, stderr_tail))
        queue: asyncio.Queue = asyncio.Queue()
        stdout_task = asyncio.create_task(self._read_stdout(queue))
        proc = self._proc
        pending_wait = asyncio.create_task(proc.wait())

        translator = CursorEventTranslator()
        started = time.monotonic()
        deadline = started + TURN_TIMEOUT_SECONDS
        terminal: TurnOutcome | None = None
        failure: str | None = None
        timed_out = False
        # 无响应双计时（Issue #278）：print 通道一 turn 一进程，一个 watch 覆盖
        # 整轮；到点走整轮超时同一条杀进程收尾路径
        watch = NoResponseWatch(self._no_response)
        no_response_reason: str | None = None
        try:
            while True:
                expired = watch.expired()
                if expired is not None:
                    timed_out = True
                    no_response_reason = expired
                    self._kill()
                    break
                get_task = asyncio.create_task(queue.get())
                # 等待时长被整轮截止与无响应计时中较早的一个限制：本循环
                # 不做短轮询（acp / zcode / codex 是 0.05 秒轮询，天然反复
                # 检查计时），不限的话静默进程要等到整轮 3600 秒上限才醒
                wait_timeout = max(0.05, deadline - time.monotonic())
                until_expiry = watch.seconds_until_expiry()
                if until_expiry is not None:
                    wait_timeout = max(0.05, min(wait_timeout, until_expiry))
                done, _ = await asyncio.wait(
                    {get_task, pending_wait},
                    timeout=wait_timeout,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if get_task not in done:
                    get_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await get_task
                    if pending_wait in done:
                        # 进程已退：排空剩余事件到 EOF 哨兵
                        while True:
                            item = queue.get_nowait()
                            if item is None:
                                break
                            for event in self._feed(translator, normalizer, item, turn):
                                yield event
                        if terminal is None and translator.last_outcome is not None:
                            terminal = translator.last_outcome
                        break
                    # 等待到点：先看是不是无响应计时（等待时长被它限制过），
                    # 是则按无响应收尾；否则才是整轮 3600 秒上限
                    expired = watch.expired()
                    if expired is not None:
                        timed_out = True
                        no_response_reason = expired
                        self._kill()
                        break
                    # 超时：杀进程，收循环随 EOF 收尾
                    timed_out = True
                    self._kill()
                    break
                item = get_task.result()
                if item is None:
                    # stdout EOF（result 已处理则正常路径退出）
                    break
                watch.note_activity()
                for event in self._feed(translator, normalizer, item, turn):
                    yield event
                if terminal is None and translator.last_outcome is not None:
                    terminal = translator.last_outcome
        finally:
            pending_wait.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await pending_wait
            await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)

        rc = proc.returncode
        if rc is None:
            await proc.wait()
            rc = proc.returncode
        duration_ms = int((time.monotonic() - started) * 1000)
        normalizer.end_turn()
        # 统一终态判定（循环内两条退出路径共用）：事件流闭合却没等到 result
        # 事件且不是主动取消 / 超时 → 按输出丢失收尾（进程退出与 EOF 哨兵的
        # 到达顺序有竞态，判定不能只挂在其中一条路径上）
        if terminal is None and failure is None and not timed_out and not self._cancel_requested:
            failure = "the agent output stream ended early; no result event was received"

        stop_reason: str | None = None
        if terminal is not None:
            stop_reason = terminal.stop_reason or _STOP_ERROR
            if terminal.failed:
                yield self._error_event(
                    turn,
                    code="agent_turn_failed",
                    message=terminal.error_message or "cursor turn failed",
                )
        if no_response_reason is not None:
            # 无响应超时是独立错误码（Issue #278）：message 写明是首 token 还是
            # 事件间隔超时，与整轮 3600 秒上限的 agent_timeout 区分开
            stop_reason = "error"
            yield self._error_event(
                turn,
                code="agent_no_response",
                message=no_response_reason,
            )
        elif timed_out:
            stop_reason = "error"
            yield self._error_event(
                turn,
                code="agent_timeout",
                message=(
                    f"the turn did not finish within {TURN_TIMEOUT_SECONDS:.0f}s; "
                    "the process was terminated"
                ),
            )
        elif self._cancel_requested:
            stop_reason = "cancelled"
        elif failure is not None:
            stop_reason = _STOP_ERROR
            tail = " | ".join(stderr_tail[-8:]) or "(empty)"
            yield self._error_event(
                turn,
                code="agent_connection_lost",
                message=f"{failure} (rc={rc}; stderr tail: {tail})",
            )

        yield make_event(
            EVENT_TURN_FINISHED,
            {
                "stop_reason": stop_reason or _STOP_ERROR,
                "usage": build_turn_usage(terminal.usage if terminal is not None else None, None),
                "duration_ms": duration_ms,
                "open_tool_calls": normalizer.open_tool_calls(),
            },
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id or None,
        )

    async def cancel(self) -> None:
        """取消在途 turn：杀 print 进程（退出码映射为 cancelled）。"""
        self._cancel_requested = True
        self._kill()

    def resolve_human_request(
        self,
        request_id: object,
        action: object,
        choice: object,
        text: object,
        answers: object = None,
    ) -> bool:
        """print 通道无人工请求（-f 恒放行），没有可决定的挂起请求（恒 False）。"""
        return False

    async def close(self) -> None:
        """结束会话：print 进程随 turn 退出，残留时补杀。"""
        self._kill()

    def kill_child(self) -> None:
        """同步立即终止 print 子进程（父死路径专用，无优雅窗口）。"""
        self._kill()

    # ---- 内部 ----

    def _feed(
        self,
        translator: CursorEventTranslator,
        normalizer: Normalizer,
        event: dict,
        turn: TurnContext,
    ) -> list[BatonEvent]:
        """一条 stream-json 事件 → 翻译 → Normalizer → 事件列表。"""
        events: list[BatonEvent] = []
        session_id = event.get("session_id")
        if self.agent_session_id != session_id and isinstance(session_id, str) and session_id:
            # 每条事件都带本进程会话 id（system/init 起）：以进程观测值为准覆盖。
            # new 场景在此产生 id；resume 场景真机返回同一 id（覆盖无感），
            # CLI 行为变化（返回新 id）时也能拿到真实值供 binding 写回。
            self.agent_session_id = session_id
        outcome = translator.handle(event)
        if outcome.message_closed:
            # assistant 完整帧：消息闭合边界（下一 chunk 开新消息）
            normalizer.end_turn()
        for update in outcome.updates:
            events.extend(normalizer.handle_update(update, turn))
        return events

    async def _read_stdout(self, queue: asyncio.Queue) -> None:
        """逐行读 stdout → JSON 解析入队（坏行跳过不炸），EOF 后放哨兵。"""
        proc = self._proc
        assert proc is not None and proc.stdout is not None
        try:
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                try:
                    queue.put_nowait(json.loads(raw))
                except ValueError:
                    logger.warning("skipping a malformed cursor stdout line: %s", raw[:200])
        except asyncio.CancelledError:
            raise
        finally:
            queue.put_nowait(None)  # EOF 哨兵

    def _kill(self) -> None:
        proc = self._proc
        if proc is not None and proc.returncode is None:
            proc.kill()

    def _error_event(self, turn: TurnContext, code: str, message: str) -> BatonEvent:
        return make_event(
            EVENT_ERROR,
            {"code": code, "message": message, "recoverable": False},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id or None,
        )
