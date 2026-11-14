"""exec 模式执行器：子进程 + 超时 + 退出码映射（设计文档 §3.5）。

无状态兜底 provider：每 turn 一次子进程执行（与 ACP 的 turn 级进程模型一致），
无会话语义——binding 恒 miss、不写回、resumed=new、agent_session_id 恒空、
每次全新上下文，保真度如实标注 degraded。

退出码映射（§2.12）：0 → end_turn；超时被杀 → cancelled；非 0 → error
（附 error 事件，携带退出码与 stderr 尾巴）。
安全同红线：命令必须来自内置 catalog（resolve 闸门保证）。
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import time
from dataclasses import replace

from baton.catalog import (
    ProviderEntry,
    StartupCheckError,
    provider_binary_error,
    resolve_provider_binary,
)
from baton.events import (
    EVENT_ERROR,
    EVENT_MESSAGE_CHUNK,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    BatonEvent,
    make_event,
)
from baton.providers.acp.session import new_baton_instance
from baton.providers.acp.toolmap import clean_targets
from baton.providers.acp.toolmap import resolve as resolve_tool_action
from baton.providers.base import Binding, TurnContext
from baton.providers.exec_mode.parsers import KIND_ERROR, KIND_TEXT, KIND_TOOL, build_parser
from baton.turn import _preexec_set_pdeathsig

_PROMPT_PLACEHOLDER = "{prompt}"
_STDERR_TAIL_LINES = 8


class ExecProvider:
    """exec 模式 provider：每 turn 一次子进程执行。"""

    def __init__(self, entry: ProviderEntry) -> None:
        self._entry = entry
        self.name = entry.name
        self.mode = entry.mode

    async def start(self) -> None:
        """启动自检：安装校验 + exec 字段合法性。不 spawn 进程。

        校验通过后把 command 换成解析出的绝对路径——PATH 里没有该命令时
        照样能拉起 agent（设计决定 D-7 的三层解析）。
        """
        resolution = resolve_provider_binary(self._entry)
        if not resolution.path:
            raise StartupCheckError(provider_binary_error(self._entry, resolution))
        self._entry = replace(self._entry, command=resolution.path)
        if self._entry.prompt_via not in ("stdin", "argv"):
            raise StartupCheckError(
                f"prompt_via for provider {self.name} only supports stdin / argv; "
                f"got: {self._entry.prompt_via}"
            )
        if self._entry.parser not in ("plain", "jsonl"):
            raise StartupCheckError(
                f"the parser for provider {self.name} only supports plain / jsonl; got: {self._entry.parser}"
            )
        if self._entry.timeout_seconds <= 0:
            raise StartupCheckError(
                f"timeout_seconds for provider {self.name} must be a positive number"
            )

    async def open_session(
        self,
        workdir: str,
        binding: Binding | None,
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        *,
        human_request_wait: bool = True,
    ) -> ExecSession:
        """打开 exec 会话：无状态——binding 恒按 miss 处理（§3.5），resumed=new。

        exec 模式无 agent 概念（评审决策 11）：携带 --agent 即配置非法（退出码 2）。
        exec 模式无 ACP 会话（设计 D4 情形④）：携带 thought_level / model 降级
        不抛异常，原因分别记录在 session.thought_level_apply_error /
        session.model_apply_error，turn 照常执行。
        exec 模式没有反向请求通道，人工请求相关的参数不生效。
        """
        if agent:
            raise StartupCheckError(
                f"provider {self.name} runs in exec mode (it has no agent concept), so --agent is not supported: {agent}"
            )
        session = ExecSession(
            entry=self._entry,
            workdir=workdir,
            baton_instance=new_baton_instance(),
        )
        if thought_level:
            session.thought_level_apply_error = (
                "thought_level_apply_failed: exec mode has no ACP session, "
                f"so the reasoning level cannot be set: {thought_level}"
            )
        if model:
            session.model_apply_error = f"model_apply_failed: exec mode has no ACP session, so the model cannot be set: {model}"
        return session

    async def stop(self) -> None:
        """provider 级资源回收：无。"""


class ExecSession:
    """一次 exec 会话：单 turn 子进程执行，产出归一化事件流。"""

    def __init__(self, entry: ProviderEntry, workdir: str, baton_instance: str) -> None:
        self._entry = entry
        self._workdir = workdir
        self._baton_instance = baton_instance
        self._proc: asyncio.subprocess.Process | None = None
        self._cancel_requested = False
        self._turn_seq = itertools.count(1)
        self._tool_seq = itertools.count(1)
        # 会话语义（§3.5）：无状态
        self.agent_session_id = ""  # 恒空：exec 无 provider 会话 id
        self.resumed = "new"
        # thought_level 降级原因（设计 D4 情形④）：exec 模式恒无法设置，非空即降级
        self.thought_level_apply_error: str | None = None
        # model 降级原因（Issue #21）：exec 模式恒无法指定，非空即降级
        self.model_apply_error: str | None = None

    # ---- 属性 ----

    @property
    def baton_instance(self) -> str:
        """进程随机标识（与 AcpSession.baton_instance 对齐，事件 envelope 回填用）。"""
        return self._baton_instance

    @property
    def fidelity(self) -> str:
        """保真度：degraded（静态标定）。"""
        from baton.catalog import fidelity_of

        return fidelity_of(self._entry)

    def capability_summary(self) -> str:
        """session_started 的能力摘要（exec 无运行时探测，如实标注形态）。"""
        return f"prompt_via={self._entry.prompt_via}, parser={self._entry.parser}"

    # ---- turn 执行 ----

    async def prompt(self, turn: TurnContext, blocks: list[dict]):
        """执行一个 turn：spawn → 流式解析 stdout → 退出码映射 → turn_finished。"""
        parser = build_parser(self._entry.parser)
        message_id = f"exec_{next(self._turn_seq):06d}"
        yield make_event(
            EVENT_TURN_STARTED,
            {"prompt_summary": _prompt_summary(blocks), "block_count": len(blocks)},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
        )

        started = time.monotonic()
        argv = self._render_argv(blocks)
        self._proc = await asyncio.create_subprocess_exec(
            self._entry.command,
            *argv,
            cwd=self._workdir,
            stdin=asyncio.subprocess.PIPE if self._entry.prompt_via == "stdin" else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            # PDEATHSIG 双保险（内核侧）：baton 死 → 内核终止 exec 子进程
            preexec_fn=_preexec_set_pdeathsig,
        )
        if self._entry.prompt_via == "stdin" and self._proc.stdin is not None:
            self._proc.stdin.write(_prompt_text(blocks).encode("utf-8"))
            await self._proc.stdin.drain()
            self._proc.stdin.close()

        stderr_tail: list[str] = []
        stderr_task = asyncio.create_task(self._drain_stderr(stderr_tail))
        queue: asyncio.Queue = asyncio.Queue()
        stdout_task = asyncio.create_task(self._read_stdout(queue, parser))

        # 消费循环：解析条目与进程退出赛跑，条目即到即发（流式）。
        # 未决的 queue.get 任务必须先取消再分支（否则僵尸 get 会偷走后续条目）。
        deadline = started + self._entry.timeout_seconds
        loop = asyncio.get_running_loop()
        proc = self._proc
        pending_wait = asyncio.create_task(proc.wait())
        timed_out = False
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                timed_out = True
                break
            get_task = asyncio.create_task(queue.get())
            done, _ = await asyncio.wait(
                {get_task, pending_wait},
                timeout=remaining,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if get_task not in done:
                # get 未决：先取消（条目仍在队列，不会丢），再按分支处理
                get_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await get_task
                if pending_wait in done:
                    # 进程已退：阻塞排空到 EOF 哨兵（哨兵由收循环 finally 保证）
                    while True:
                        item = await queue.get()
                        if item is None:
                            break
                        for event in self._item_events(item, turn, message_id):
                            yield event
                    break
                # 超时：杀进程（§2.12 → cancelled），收循环随 EOF 收尾
                timed_out = True
                self._kill()
                break
            item = get_task.result()
            if item is None:
                break  # stdout EOF
            for event in self._item_events(item, turn, message_id):
                yield event
        pending_wait.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await pending_wait
        await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)

        rc = proc.returncode
        if rc is None:
            await proc.wait()
            rc = proc.returncode
        duration_ms = int((time.monotonic() - started) * 1000)
        stop_reason = self._map_exit_code(rc, timed_out)
        if stop_reason == "error":
            tail = " | ".join(stderr_tail[-_STDERR_TAIL_LINES:]) or "(empty)"
            yield self._error_event(
                turn,
                code="exec_exit_nonzero",
                message=f"the exec process exited non-zero (rc={rc}); stderr tail: {tail}",
            )
        yield make_event(
            EVENT_TURN_FINISHED,
            {
                "stop_reason": stop_reason,
                "usage": None,
                "duration_ms": duration_ms,
                "open_tool_calls": [],  # exec 无长生命周期工具
            },
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
        )

    async def cancel(self) -> None:
        """取消在途 turn：杀子进程（退出码映射为 cancelled，§2.12）。"""
        self._cancel_requested = True
        self._kill()

    def resolve_human_request(
        self,
        request_id: object,
        action: object,
        choice: object,
        text: object,
    ) -> bool:
        """exec 模式没有反向请求通道，没有人工请求可决定（恒 False）。"""
        return False

    async def close(self) -> None:
        """结束会话：exec 进程随 turn 结束，无持久资源。"""
        self._kill()

    def kill_child(self) -> None:
        """同步立即终止 exec 子进程（父死路径专用，无优雅窗口）。"""
        self._kill()

    # ---- 内部 ----

    def _render_argv(self, blocks: list[dict]) -> list[str]:
        """渲染 argv：argv 模式下 {prompt} 占位替换（无占位则追加为最后一个参数）。"""
        if self._entry.prompt_via != "argv":
            return list(self._entry.args)
        prompt = _prompt_text(blocks)
        rendered = [arg.replace(_PROMPT_PLACEHOLDER, prompt) for arg in self._entry.args]
        if not any(_PROMPT_PLACEHOLDER in arg for arg in self._entry.args):
            rendered.append(prompt)
        return rendered

    async def _read_stdout(self, queue: asyncio.Queue, parser) -> None:
        """逐行读 stdout → 解析条目入队，EOF 后放哨兵。"""
        proc = self._proc
        assert proc is not None and proc.stdout is not None
        try:
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                for item in parser.feed(raw.decode("utf-8", errors="replace")):
                    queue.put_nowait(item)
        except asyncio.CancelledError:
            raise
        finally:
            queue.put_nowait(None)  # EOF 哨兵

    async def _drain_stderr(self, tail: list[str]) -> None:
        """收 stderr 尾巴（非零退出时的诊断信息）。"""
        proc = self._proc
        assert proc is not None and proc.stderr is not None
        try:
            async for raw in proc.stderr:
                tail.append(raw.decode("utf-8", errors="replace").rstrip())
        except asyncio.CancelledError:
            pass

    def _kill(self) -> None:
        proc = self._proc
        if proc is not None and proc.returncode is None:
            proc.kill()

    def _map_exit_code(self, rc: int | None, timed_out: bool) -> str:
        """退出码映射（§3.5）：0 → end_turn；超时被杀 → cancelled；非 0 → error。"""
        if timed_out or self._cancel_requested:
            return "cancelled"
        if rc == 0:
            return "end_turn"
        return "error"

    def _item_events(self, item, turn: TurnContext, message_id: str) -> list[BatonEvent]:
        """解析条目 → 归一化事件（文本块 / 工具调用 / error）。"""
        if item.kind == KIND_TEXT:
            return [
                make_event(
                    EVENT_MESSAGE_CHUNK,
                    {
                        "message_id": message_id,
                        "role": "assistant",
                        "block_index": 0,
                        "content": {"type": "text", "text": str(item.payload)},
                        "synthetic_message_id": True,
                    },
                    ctx_session_id=turn.session_id,
                    provider=self._entry.name,
                    baton_instance=self._baton_instance,
                )
            ]
        if item.kind == KIND_TOOL:
            payload = item.payload if isinstance(item.payload, dict) else {}
            name = str(payload.get("name") or payload.get("title") or "")
            raw_input = payload.get("rawInput")
            action, targets = resolve_tool_action(name, raw_input, None, self._workdir)
            targets = clean_targets(targets, self._workdir)
            return [
                make_event(
                    EVENT_TOOL_CALL,
                    {
                        "tool_call_id": f"exec_{next(self._tool_seq):06d}",
                        "title": str(payload.get("title") or name),
                        "name": name or None,
                        "kind": None,
                        "action": action,
                        "targets": targets,
                        "status": str(payload.get("status") or "completed"),
                        "background": None,
                        "content": None,
                        "locations": None,
                        "raw": {"rawInput": raw_input, "rawOutput": payload.get("rawOutput")},
                    },
                    ctx_session_id=turn.session_id,
                    provider=self._entry.name,
                    baton_instance=self._baton_instance,
                )
            ]
        if item.kind == KIND_ERROR:
            return [
                make_event(
                    EVENT_ERROR,
                    {"code": "exec_reported", "message": str(item.payload), "recoverable": False},
                    ctx_session_id=turn.session_id,
                    provider=self._entry.name,
                    baton_instance=self._baton_instance,
                )
            ]
        return []

    def _error_event(self, turn: TurnContext, code: str, message: str) -> BatonEvent:
        return make_event(
            EVENT_ERROR,
            {"code": code, "message": message, "recoverable": False},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
        )


def _prompt_text(blocks: list[dict]) -> str:
    """prompt 块 → 文本：text 原样、resource_link 取其本地地址（§2.9 输入方向）。"""
    parts: list[str] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            parts.append(str(block.get("text", "")))
        elif block.get("type") == "resource_link":
            parts.append(str(block.get("uri", "")))
    return "\n".join(parts)


def _prompt_summary(blocks: list[dict]) -> str:
    """首段文本截断（turn_started 的 prompt_summary）。"""
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text", "")).strip()
            if text:
                return text[:50]
    return ""
