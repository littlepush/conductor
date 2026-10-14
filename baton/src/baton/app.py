"""启动序列编排。

两条分支（设计文档 §3.4，决策 22）：
- run（P2 已实现）：自检 → attach → binding HTTP 交换 → open_session →
  server 收到 session_started 事件后经 WS 命令下发 prompt → 执行 turn → 优雅退出；
- probe（P1 已实现，no-server 调试模式）：自检 → debug 缓存 → open_session →
  --prompt 执行 turn → 事件流全打 console → 退出。

失败路径（§2.12 退出码）：catalog 未命中 / 未安装 → 2，不连 server；
attach 被拒 → 3；turn 以 error 收尾 / 暂存超限 → 4。
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import os
import signal
import sys
import time
from collections.abc import AsyncIterator, Callable
from typing import IO, TextIO

import httpx

from baton.catalog import (
    CATALOG,
    ProviderEntry,
    StartupCheckError,
    apply_override,
    check_install,
    fidelity_of,
    resolve,
)
from baton.config import load_provider_overrides
from baton.config import server_url as config_server_url
from baton.debugcache import DebugCache
from baton.events import (
    EVENT_ERROR,
    EVENT_MESSAGE_CHUNK,
    EVENT_PLAN,
    EVENT_SESSION_STARTED,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    TOOL_STATUS_CANCELLED,
    TOOL_STATUS_COMPLETED,
    TOOL_STATUS_FAILED,
    BatonEvent,
    make_event,
)
from baton.logging_setup import configure_logging, log_dir_writable
from baton.providers.acp.rpc import RpcError
from baton.providers.acp.session import new_baton_instance
from baton.providers.base import Binding, TurnContext, kill_child_sync
from baton.providers.registry import build_provider
from baton.turn import TurnRunner, set_pdeathsig, watch_parent_die
from baton.upstream.buffer import BufferOverflow, EventBuffer
from baton.upstream.http import BindingClient, BindingHttpError
from baton.upstream.ws import AttachRejected, WsChannel

EXIT_OK = 0
EXIT_TURN_ERROR = 4
EXIT_ATTACH_REJECTED = 3
EXIT_STARTUP_CHECK = 2

_ROLE_TAGS = {"assistant": "[assistant] ", "reasoning": "[reasoning] ", "user": "[user] "}


def prepare_entry(provider_name: str) -> ProviderEntry:
    """启动自检：catalog 命中 → 本地覆盖 → 安装校验。

    失败抛 StartupCheckError（退出码 2），不产生任何进程与网络行为。
    """
    entry = resolve(provider_name)
    override = load_provider_overrides().get(provider_name, {})
    entry = apply_override(entry, override)
    if check_install(entry) is None:
        raise StartupCheckError(
            f"provider {provider_name} 未安装：找不到命令 `{entry.command}`，请先自行安装"
        )
    return entry


async def probe_main(
    provider_name: str,
    session_id: str,
    workdir: str,
    prompt: str,
    fresh: bool,
    out: TextIO | None = None,
) -> int:
    """probe 命令主体：不连 server 跑一个 turn，事件流全部打到 console。

    返回进程退出码：0 正常 / 2 启动自检失败 / 4 turn 以 error 收尾。
    out 为输出流（测试注入用，默认 stdout）。
    """
    configure_logging()
    try:
        entry = prepare_entry(provider_name)
    except StartupCheckError as exc:
        print(f"启动自检失败：{exc}", file=out or sys.stdout, flush=True)
        return exc.exit_code

    cache = DebugCache()
    if fresh:
        cache.clear(session_id)
    cached_id = cache.load(session_id).get(provider_name)

    provider = build_provider(entry)
    try:
        await provider.start()
        session = await provider.open_session(workdir, Binding(cached_id))
    except StartupCheckError as exc:
        print(f"启动自检失败：{exc}", file=out or sys.stdout, flush=True)
        return exc.exit_code
    except (RpcError, ConnectionError) as exc:
        # agent 起不来 / initialize 握手失败 / stdio 立断：人类可读错误 + 退出码 4（§2.11）
        print(f"agent 会话建立失败：{exc}", file=out or sys.stdout, flush=True)
        return EXIT_TURN_ERROR

    stream = out if out is not None else sys.stdout
    renderer = _Renderer(
        stream=stream,
        fidelity=fidelity_of(entry),
        capabilities=session.agent_info.capability_summary(),
    )
    # 第一行固定打印 binding 解析结果（设计文档 §3.4：多 turn 复用一眼可见）
    renderer.line(
        _binding_line(session_id, provider_name, session.resumed, session.agent_session_id)
    )

    turn = TurnContext(session_id=session_id, provider=provider_name)
    blocks = [{"type": "text", "text": prompt}]
    stop_reason: str | None = None
    started = time.monotonic()

    try:
        async for event in session.prompt(turn, blocks):
            renderer.render(event)
            if event.event == EVENT_TURN_FINISHED:
                stop_reason = str(event.data.get("stop_reason"))
    except (RpcError, ConnectionError) as exc:
        # turn 进行中通信断裂：人类可读错误 + 退出码 4（§2.11，对账兜底交给调用方）
        renderer.line(f"agent 通信失败：{exc}")
        return EXIT_TURN_ERROR
    except Exception as exc:  # noqa: BLE001 - 调试工具兜底：给人类可读错误，不给裸 traceback
        renderer.line(f"probe 运行异常：{type(exc).__name__}: {exc}")
        return EXIT_TURN_ERROR
    finally:
        await session.close()

    if stop_reason == "error":
        renderer.line(f"turn 以 error 收尾，用时 {time.monotonic() - started:.1f}s")
        return EXIT_TURN_ERROR

    cache.store(session_id, provider_name, session.agent_session_id)
    return EXIT_OK


def _binding_line(session_id: str, provider: str, resumed: str, agent_session_id: str) -> str:
    """binding 解析行：命中/未命中、动作、agent session id 一眼可见（§3.4）。"""
    if resumed == "new":
        return f"[会话] {session_id}：查无 binding → new（agent session: {agent_session_id}）"
    action_label = "resume" if resumed == "resume" else "load（吞 replay）"
    return (
        f"[会话] {session_id}：debug 缓存命中 → {action_label}"
        f"（agent session: {agent_session_id}，与上轮相同）"
    )


class _Renderer:
    """把事件流渲染成人类可读的 console 输出（设计文档 §3.4 输出示例）。"""

    def __init__(self, stream: TextIO, fidelity: str, capabilities: str) -> None:
        self._stream: IO[str] = stream
        self._fidelity = fidelity
        self._capabilities = capabilities
        self._last_message_id: str | None = None
        self._line_dirty = False
        self._tool_seen: set[str] = set()
        self._tool_seen_terminal: set[str] = set()

    def line(self, text: str) -> None:
        """输出一整行（行首若挂着半行消息先换行）。"""
        if self._line_dirty:
            self._piece("\n")
            self._line_dirty = False
        print(text, file=self._stream, flush=True)

    def render(self, event: BatonEvent) -> None:
        name = event.event
        data = event.data

        if name == EVENT_TURN_STARTED:
            self.line(f"[turn] 开始（保真度 {self._fidelity}，能力：{self._capabilities}）")
        elif name == EVENT_MESSAGE_CHUNK:
            self._render_chunk(event)
        elif name == EVENT_TOOL_CALL:
            self._render_tool_call(data)
        elif name == EVENT_PLAN:
            entries = data.get("entries") or []
            self.line(f"[plan] {len(entries)} 项")
        elif name == EVENT_ERROR:
            self.line(f"[error] {data.get('code')}: {data.get('message')}")
        elif name == EVENT_TURN_FINISHED:
            duration = data.get("duration_ms")
            seconds = f"{duration / 1000:.1f}s" if isinstance(duration, (int, float)) else "?"
            open_calls = data.get("open_tool_calls") or []
            suffix = f"（未完结工具：{len(open_calls)}）" if open_calls else ""
            self.line(f"[turn] 结束 stop_reason={data.get('stop_reason')} 用时 {seconds}{suffix}")
        # 其余事件（usage / notice 等）：安静忽略

    def _render_chunk(self, event: BatonEvent) -> None:
        """流式渲染消息 chunk：message 变化时换行打 role 标签，text 原样续打。"""
        data = event.data
        message_id = data.get("message_id")
        if message_id != self._last_message_id:
            if self._line_dirty:
                self._piece("\n")
            self._piece(_ROLE_TAGS.get(data.get("role"), ""))
            self._last_message_id = message_id
            self._line_dirty = True
        content = data.get("content")
        if isinstance(content, dict) and content.get("type") == "text":
            self._piece(str(content.get("text", "")))
        else:
            block_type = content.get("type") if isinstance(content, dict) else "未知"
            self._piece(f"[非文本块：{block_type}]\n")

    def _render_tool_call(self, data: dict) -> None:
        """工具调用渲染：title + action + targets + 状态。

        同一 tool_call 的中间帧（action / targets 刷新）不打重复行；
        最终快照（终态帧）单独输出结果。opencode 等流式入参的工具
        一帧只报一次开始、一次收尾。
        """
        status = data.get("status")
        tool_call_id = str(data.get("tool_call_id"))
        terminal = status in (TOOL_STATUS_COMPLETED, TOOL_STATUS_FAILED, TOOL_STATUS_CANCELLED)
        if not terminal and tool_call_id in self._tool_seen:
            return  # 中间帧：快照内容不变的不重复渲染
        if terminal and tool_call_id in self._tool_seen_terminal:
            return
        if terminal:
            self._tool_seen_terminal.add(tool_call_id)
        else:
            self._tool_seen.add(tool_call_id)
        targets = ", ".join(data.get("targets") or [])
        head = f"[tool_call] {data.get('title')}（action={data.get('action')}"
        if targets:
            head += f" → {targets}"
        head += "）"
        if status == TOOL_STATUS_COMPLETED:
            self.line(f"{head}…… 完成")
        elif status == TOOL_STATUS_FAILED:
            self.line(f"{head}…… 失败")
        elif status == TOOL_STATUS_CANCELLED:
            self.line(f"{head}…… 取消")
        else:
            self.line(f"{head}开始")

    def _piece(self, text: str) -> None:
        print(text, file=self._stream, end="", flush=True)


def probe_entry(args: argparse.Namespace) -> int:
    """probe 命令的同步入口（CLI 调用，内部转 asyncio）。"""
    return asyncio.run(
        probe_main(
            provider_name=args.provider,
            session_id=args.session,
            workdir=args.workdir,
            prompt=args.prompt,
            fresh=bool(args.fresh),
        )
    )


async def run_main(
    provider_name: str, session_id: str, workdir: str, server_url_cli: str | None
) -> int:
    """run 命令主体：server 按 turn spawn 的正式入口（设计文档 §4.1 全生命周期）。

    流程与退出码：自检（2）→ WS attach（被拒 3）→ binding HTTP 交换 → 打开会话
    （new 时写回 binding）→ session_started 上行 → 等待 prompt 命令 → 执行
    turn → turn_finished → 优雅关闭 → 退出码 0（error 收尾 / 暂存超限 4）。
    """

    def out_print(text: str) -> None:
        print(text, file=sys.stdout, flush=True)

    configure_logging()
    logging.getLogger("baton.app").info(
        "run 启动：provider=%s session=%s workdir=%s", provider_name, session_id, workdir
    )

    # 1. 启动自检（退出码 2）
    try:
        entry = prepare_entry(provider_name)
    except StartupCheckError as exc:
        out_print(f"启动自检失败：{exc}")
        return exc.exit_code
    server_url = config_server_url(server_url_cli)
    if not server_url:
        out_print("启动自检失败：缺少 server 地址（--server-url 或环境变量 BATON_SERVER_URL）")
        return EXIT_STARTUP_CHECK

    provider = build_provider(entry)
    try:
        await provider.start()
    except StartupCheckError as exc:
        out_print(f"启动自检失败：{exc}")
        return exc.exit_code

    baton_instance = new_baton_instance()
    ctx = TurnContext(session_id=session_id, provider=provider_name)
    channel = WsChannel(
        server_url,
        session_id=session_id,
        provider=provider_name,
        baton_instance=baton_instance,
        buffer=EventBuffer(),
    )
    runner = TurnRunner(channel=channel, ctx=ctx, baton_instance=baton_instance)

    # 0. 加固项：SIGTERM 优雅取消（走完 turn_finished(cancelled) → 退出码 0，§2.11/§2.12）
    #    + 父进程死亡检测（server 死 → baton 随即退出，无孤儿，§2.11）
    loop = asyncio.get_running_loop()
    holder: dict = {}
    parent_gone = asyncio.Event()

    def _on_sigterm() -> None:
        logging.getLogger("baton.app").info("收到 SIGTERM：优雅取消在途 turn")
        runner.request_cancel()

    install_sigterm(_on_sigterm, loop)

    def _on_parent_gone() -> None:
        # server 死后 WS 必断、prompt 必不到：随即退出（退出码 4，对账兜底标记失败）。
        # 注意：这里是同步回调，close/cancel 等 async 清理无法执行——
        # 必须走同步 kill_child 立即终止 agent（PDEATHSIG 作内核级兜底），
        # 随后 os._exit，不留孤儿。
        logging.getLogger("baton.app").critical("父进程（server）死亡，baton 随即退出")
        session = holder.get("session")
        if session is not None:
            kill_child_sync(session)
        parent_gone.set()
        os._exit(EXIT_TURN_ERROR)

    set_pdeathsig()  # Linux 尽力注册；非 Linux 走轮询兜底
    parent_watch = asyncio.create_task(watch_parent_die(_on_parent_gone, initial_ppid=os.getppid()))

    # 2. attach（被拒：退出码 3，终态）
    try:
        await runner.attach()
    except AttachRejected as exc:
        out_print(f"attach 被拒：{exc}")
        await _stop_parent_watch(parent_watch)
        return EXIT_ATTACH_REJECTED

    # 3. binding 交换 + 打开会话 + session_started 上行
    async def establish() -> AsyncIterator[BatonEvent]:
        client = BindingClient(server_url)
        if entry.mode == "exec":
            # §3.5：exec 无状态——binding 查询照走但恒按 miss 处理，
            # 无 provider 会话 id 可写回（不执行 PUT），不产生 binding 事件。
            with contextlib.suppress(BindingHttpError):
                await client.get(session_id, provider_name)
            agent_session_id = None
        else:
            try:
                agent_session_id = await client.get(session_id, provider_name)
            except BindingHttpError as exc:
                # 查询失败按 miss 继续本 turn（写回仍会尝试；server 可从 session_started 补记）
                yield make_event(
                    EVENT_ERROR,
                    {"code": "binding_query_failed", "message": str(exc), "recoverable": True},
                    ctx_session_id=session_id,
                    provider=provider_name,
                    baton_instance=baton_instance,
                )
                agent_session_id = None
        session = await provider.open_session(workdir, Binding(agent_session_id))
        holder["session"] = session
        if entry.mode != "exec" and session.resumed == "new":
            # 查无 binding → new → 写回；写回失败不阻断 turn（§2.3）
            written = await client.put(session_id, provider_name, session.agent_session_id)
            if not written:
                yield make_event(
                    EVENT_ERROR,
                    {
                        "code": "binding_write_failed",
                        "message": "binding 写回失败（已重试）",
                        "recoverable": True,
                    },
                    ctx_session_id=session_id,
                    provider=provider_name,
                    baton_instance=baton_instance,
                    agent_session_id=session.agent_session_id,
                )
        if entry.mode == "exec":
            capabilities = session.capability_summary()
        else:
            capabilities = session.agent_info.capability_summary()
        yield make_event(
            EVENT_SESSION_STARTED,
            {
                "agent_session_id": session.agent_session_id,
                "fidelity": fidelity_of(entry),
                "capabilities": capabilities,
                "resumed": session.resumed,
            },
            ctx_session_id=session_id,
            provider=provider_name,
            baton_instance=baton_instance,
            agent_session_id=session.agent_session_id,
        )

    try:
        await runner.establish(establish())
    except AttachRejected as exc:
        # 中 turn 重连被拒（版本 / session 失效）：终态，退出码 3
        out_print(f"attach 被拒：{exc}")
        await _stop_parent_watch(parent_watch)
        return EXIT_ATTACH_REJECTED
    except (RpcError, ConnectionError) as exc:
        out_print(f"agent 会话建立失败：{exc}")
        await _shutdown(runner, holder)
        await _stop_parent_watch(parent_watch)
        return EXIT_TURN_ERROR

    # 4. 等待 prompt 命令（server 收到 session_started 后下发；§2.2）
    _cmd_id, blocks = await runner.wait_prompt()

    # 5. 执行 turn（stream / message 模式经 output_mode 切换）
    stop_reason: str
    try:
        stop_reason = await runner.run_turn(
            holder["session"], blocks, output_mode=entry.output_mode
        )
    except AttachRejected as exc:
        out_print(f"attach 被拒：{exc}")
        await runner.finish()
        await _stop_parent_watch(parent_watch)
        return EXIT_ATTACH_REJECTED
    except BufferOverflow:
        # 暂存超上限：尽力上报后放弃（退出码 4，对账兜底；§2.11）
        logging.getLogger("baton.app").error("事件暂存超上限，放弃本 turn")
        await runner.abort_overflow()
        stop_reason = "error"
    finally:
        await _shutdown(runner, holder)
        await _stop_parent_watch(parent_watch)

    logging.getLogger("baton.app").info("turn 结束：stop_reason=%s", stop_reason)
    return EXIT_OK if stop_reason != "error" else EXIT_TURN_ERROR


async def _shutdown(runner: TurnRunner, holder: dict) -> None:
    """turn 收尾：优雅关闭通道 + 终止 agent 子进程（不留孤儿）。"""
    session = holder.get("session")
    if session is not None:
        with contextlib.suppress(Exception):
            await session.close()
    with contextlib.suppress(Exception):
        await runner.finish()


async def _stop_parent_watch(parent_watch: asyncio.Task) -> None:
    """停掉父死监控任务并等待其真正退出（避免悬空任务告警）。"""
    parent_watch.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await parent_watch


def install_sigterm(handler: Callable[[], None], loop: asyncio.AbstractEventLoop) -> bool:
    """注册 SIGTERM 优雅处理（unix）；注册失败返回 False（不阻塞启动）。

    时序说明：SIGTERM 到达即置取消标记；若此刻还在 wait_prompt 阶段（agent
    会话未开跑），要等下一条 prompt 命令被接受、run_turn 启动后取消才生效
    （延迟一个 prompt 周期，行为可接受——server 本不该在无 prompt 前乱发信号）。
    """
    try:
        loop.add_signal_handler(signal.SIGTERM, handler)
        return True
    except (NotImplementedError, RuntimeError, OSError):
        return False


def run_entry(args: argparse.Namespace) -> int:
    """run 命令的同步入口（CLI 调用，内部转 asyncio）。"""
    return asyncio.run(
        run_main(
            provider_name=args.provider,
            session_id=args.session,
            workdir=args.workdir,
            server_url_cli=args.server_url,
        )
    )


def doctor_entry(args: argparse.Namespace) -> int:
    """doctor：内部排障自检（设计文档 §3.4）——安装状态 / server 可达性 / 日志目录可写性。

    退出码：0 = 无硬性故障；1 = 存在故障（server 已配置但不可达 / 日志目录不可写）。
    """
    failures = 0
    print("== provider 安装状态 ==")
    for entry in sorted(CATALOG.values(), key=lambda e: e.name):
        installed = check_install(entry)
        mark = "OK  " if installed else "INFO"
        where = installed if installed else "未安装（run 该 provider 会以退出码 2 失败）"
        print(f"[{mark}] {entry.name}（{entry.mode}）：{where}")

    print("== 日志目录可写性 ==")
    ok, detail = log_dir_writable()
    print(f"[{'OK  ' if ok else 'FAIL'}] {detail}")
    if not ok:
        failures += 1

    print("== server 可达性 ==")
    server_url = config_server_url(getattr(args, "server_url", None))
    if not server_url:
        print("[SKIP] 未配置 server 地址（--server-url / BATON_SERVER_URL）——run 模式需要")
    else:
        try:
            resp = httpx.get(
                f"{server_url.rstrip('/')}/sessions/__doctor__/providers/__doctor__/binding",
                timeout=3.0,
            )
            reachable = resp.status_code < 500
            detail = f"HTTP {resp.status_code}"
        except httpx.HTTPError as exc:
            reachable = False
            detail = str(exc)
        print(f"[{'OK  ' if reachable else 'FAIL'}] {server_url}（{detail}）")
        if not reachable:
            failures += 1

    print(f"== 结果：{'全部通过' if failures == 0 else f'{failures} 项故障'} ==")
    return EXIT_OK if failures == 0 else 1


def providers_list_entry() -> int:
    """providers list：内置 catalog + 本机安装状态（内部排障用）。"""
    entries = sorted(CATALOG.values(), key=lambda e: e.name)
    width = max([len(e.name) for e in entries] + [4])
    print(f"{'NAME'.ljust(width)}  MODE  COMMAND     INSTALLED")
    for entry in entries:
        installed = check_install(entry)
        where = installed if installed else "未安装（自检失败，退出码 2）"
        print(f"{entry.name.ljust(width)}  {entry.mode:<4}  {entry.command:<10}  {where}")
    return EXIT_OK
