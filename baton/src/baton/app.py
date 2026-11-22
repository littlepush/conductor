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
import json
import logging
import os
import signal
import sys
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from pathlib import Path
from typing import IO, Any, TextIO

import httpx

from baton.catalog import (
    CATALOG,
    ProviderEntry,
    StartupCheckError,
    apply_override,
    fidelity_of,
    provider_binary_error,
    resolve,
)
from baton.config import auth_token as config_auth_token
from baton.config import load_provider_overrides
from baton.config import server_url as config_server_url
from baton.debugcache import DebugCache, default_root
from baton.events import (
    EVENT_ERROR,
    EVENT_HUMAN_REQUEST,
    EVENT_MESSAGE_CHUNK,
    EVENT_PLAN,
    EVENT_SESSION_STARTED,
    EVENT_SESSION_TITLE,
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
from baton.metadata.collector import (
    MetadataCollectError,
    MetadataCollector,
    build_metadata_collectors,
)
from baton.metadata.merge import merge_results
from baton.metadata.model import (
    SCOPE_GLOBAL,
    SCOPE_PROJECT,
    ChannelResult,
    ProviderMetadata,
    Scope,
    make_failure,
)
from baton.metadata.render import render_human, render_json
from baton.protocol.prompt import validate_prompt_blocks
from baton.providers.acp.rpc import RpcError
from baton.providers.acp.session import new_baton_instance
from baton.providers.base import Binding, TurnContext, kill_child_sync
from baton.providers.no_response import NoResponsePolicy
from baton.providers.registry import build_provider, probe_install
from baton.provision import config_layout_json
from baton.skill_token import translate_prompt_blocks
from baton.turn import TurnRunner, set_pdeathsig, watch_parent_die
from baton.upstream.buffer import BufferOverflow, EventBuffer
from baton.upstream.http import BindingClient, BindingHttpError
from baton.upstream.ws import AttachRejected, WsChannel

EXIT_OK = 0
EXIT_TURN_ERROR = 4
EXIT_ATTACH_REJECTED = 3
EXIT_STARTUP_CHECK = 2

# Pre-run deadline (Issue #229): a live-but-silent agent must not hang the turn
# forever. The whole phase before the turn starts running — binding exchange,
# provider.open_session (initialize / thread start / resume), the wait for the
# prompt command — is bounded by this deadline and is interruptible by a cancel.
# Generous on purpose: legitimate cold starts (login checks, metadata fetch)
# finish in seconds, so hitting this means the agent is genuinely stuck.
ESTABLISH_TIMEOUT_SECONDS = 120.0

# 建立时限超时的稳定标记（Issue #289）：这行文字随「agent session setup
# failed: <原因>」打到 stdout，被 podium 采集进 error_message。podium 判定
# 「恢复已存会话失败 → 一次新建会话备用尝试」时，超时形态还要求同一行带上
# 恢复阶段标记（codex.session 的 RESUME_PHASE_STDOUT_MARKER）——120 秒护栏
# 覆盖绑定查询 + 建立会话 + 等待 prompt 整段，光有超时证明不了恢复请求
# 发起过；与 acp.rpc 的 RESPONSE_LINE_TOO_LARGE_MARKER（超长应答，本身就是
# 恢复应答的问题）一起构成报告确认的两类可重试形态。podium 直接导入本
# 常量，两侧不会各自硬编码后失配。
STARTUP_TIMEOUT_STDOUT_MARKER = "no session_started within"


class _PreRunCancelled(Exception):
    """A cancel (SIGTERM or the cancel_turn command) interrupted the pre-run phase."""


class _PreRunTimedOut(Exception):
    """The pre-run phase exceeded ESTABLISH_TIMEOUT_SECONDS."""


# sync 命令的「目标写入失败」退出码（§4.3 退出码矩阵，与 turn 错误同值不同义）
EXIT_TARGET_FAILED = 4

_ROLE_TAGS = {"assistant": "[assistant] ", "reasoning": "[reasoning] ", "user": "[user] "}


def prepare_entry(provider_name: str) -> ProviderEntry:
    """启动自检：catalog 命中 → 本地覆盖 → 安装探测（mode 感知）。

    失败抛 StartupCheckError（退出码 2），不产生任何进程与网络行为。
    zcode 的可用性由完整启动链路判定（入口 + node + provider 表），
    不是单看 command 在不在 PATH 上。
    可执行文件三层都找不到时，报错带「试过哪几层 + 怎么修」（设计决定 D-7）。
    探测通过后把 command 换成解析出的绝对路径——PATH 里没有该命令时照样能
    拉起 agent（provider 与 metadata 采集都用这个路径）。
    """
    entry = resolve(provider_name)
    override = load_provider_overrides().get(provider_name, {})
    entry = apply_override(entry, override)
    probe = probe_install(entry)
    if not probe.ok:
        if probe.binary is not None and not probe.binary.path:
            raise StartupCheckError(provider_binary_error(entry, probe.binary))
        raise StartupCheckError(
            f"provider {provider_name} is not installed or not usable: {probe.detail}"
        )
    if probe.binary is not None and probe.binary.path:
        entry = replace(entry, command=probe.binary.path)
    return entry


async def probe_main(
    provider_name: str,
    session_id: str,
    workdir: str,
    prompt: str,
    fresh: bool,
    out: TextIO | None = None,
    agent_cli: str | None = None,
    thought_level: str | None = None,
    model: str | None = None,
    decline_mode_switch: bool = True,
) -> int:
    """probe 命令主体：不连 server 跑一个 turn，事件流全部打到 console。

    返回进程退出码：0 正常 / 2 启动自检失败 / 4 turn 以 error 收尾。
    out 为输出流（测试注入用，默认 stdout）。
    agent_cli / thought_level / model 与 run 的 --agent / --thought-level /
    --model 同义同错（§6.3：--agent 失败走启动自检退出码 2；--thought-level /
    --model 失败降级继续）。
    """
    blocks = [{"type": "text", "text": prompt}]
    validate_prompt_blocks(blocks)
    configure_logging()
    try:
        entry = prepare_entry(provider_name)
    except StartupCheckError as exc:
        print(f"startup check failed: {exc}", file=out or sys.stdout, flush=True)
        return exc.exit_code

    cache = DebugCache()
    if fresh:
        cache.clear(session_id)
    cached_id = cache.load(session_id).get(provider_name)

    provider = build_provider(entry, decline_mode_switch=decline_mode_switch)
    try:
        await provider.start()
        # probe 模式没有 server 可询问：人工请求照样上报，但不挂起等待，
        # 直接以终止语义应答 agent（不悬挂）。
        session = await provider.open_session(
            workdir,
            Binding(cached_id),
            agent=agent_cli,
            thought_level=thought_level,
            model=model,
            human_request_wait=False,
        )
    except StartupCheckError as exc:
        print(f"startup check failed: {exc}", file=out or sys.stdout, flush=True)
        return exc.exit_code
    except (RpcError, ConnectionError) as exc:
        # agent 起不来 / initialize 握手失败 / stdio 立断：人类可读错误 + 退出码 4（§2.11）
        _log_session_failure(provider, exc)
        print(f"agent session setup failed: {exc}", file=out or sys.stdout, flush=True)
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
    # thought_level 降级行：binding 行之后、[turn] 开始 之前（设计 §6.3；
    # 事件构造与 run 共用同一函数，消息内容一致）
    tl_event = thought_level_error_event(
        session, session_id, provider_name, session.baton_instance, session.agent_session_id
    )
    if tl_event is not None:
        renderer.render(tl_event)
    # model 降级行：与 thought_level 降级行同位（binding 行之后、[turn] 开始之前）
    model_event = model_error_event(
        session, session_id, provider_name, session.baton_instance, session.agent_session_id
    )
    if model_event is not None:
        renderer.render(model_event)
    # 沙箱降级行（codex，Issue #187）：同位——旧版 codex 拒 sandboxPolicy 时
    # 用户要能看到「沙箱未放开」，而不是静默回退
    sandbox_event = sandbox_error_event(
        session, session_id, provider_name, session.baton_instance, session.agent_session_id
    )
    if sandbox_event is not None:
        renderer.render(sandbox_event)
    dm_event = default_mode_error_event(
        session, session_id, provider_name, session.baton_instance, session.agent_session_id
    )
    if dm_event is not None:
        renderer.render(dm_event)

    turn = TurnContext(session_id=session_id, provider=provider_name)
    stop_reason: str | None = None
    started = time.monotonic()

    try:
        async for event in session.prompt(turn, blocks):
            renderer.render(event)
            if event.event == EVENT_TURN_FINISHED:
                stop_reason = str(event.data.get("stop_reason"))
    except (RpcError, ConnectionError) as exc:
        # turn 进行中通信断裂：人类可读错误 + 退出码 4（§2.11，对账兜底交给调用方）
        renderer.line(f"agent communication failed: {exc}")
        return EXIT_TURN_ERROR
    except Exception as exc:  # noqa: BLE001 - 调试工具兜底：给人类可读错误，不给裸 traceback
        renderer.line(f"probe run error: {type(exc).__name__}: {exc}")
        return EXIT_TURN_ERROR
    finally:
        await session.close()

    if stop_reason == "error":
        renderer.line(f"turn ended with error, took {time.monotonic() - started:.1f}s")
        return EXIT_TURN_ERROR

    cache.store(session_id, provider_name, session.agent_session_id)
    return EXIT_OK


def _binding_line(session_id: str, provider: str, resumed: str, agent_session_id: str) -> str:
    """binding 解析行：命中/未命中、动作、agent session id 一眼可见（§3.4）。"""
    if resumed == "new":
        return (
            f"[session] {session_id}: no binding found -> new (agent session: {agent_session_id})"
        )
    action_label = "resume" if resumed == "resume" else "load (replay suppressed)"
    return (
        f"[session] {session_id}: debug cache hit -> {action_label}"
        f" (agent session: {agent_session_id}, same as the previous turn)"
    )


def thought_level_error_event(
    session: Any,
    session_id: str,
    provider: str,
    baton_instance: str,
    agent_session_id: str,
) -> BatonEvent | None:
    """构造 thought_level 降级 error 事件（run / probe 共用，设计 §6.3）。

    session.thought_level_apply_error 非空 → 返回
    error 事件（code=thought_level_apply_failed，recoverable=true，
    message = 降级原因，含可用值域）；为空（未传参或已生效）→ None。
    两个入口共用本函数，保证 run 事件流与 probe console 的消息内容一致。
    """
    reason = getattr(session, "thought_level_apply_error", None)
    if not reason:
        return None
    return make_event(
        EVENT_ERROR,
        {"code": "thought_level_apply_failed", "message": reason, "recoverable": True},
        ctx_session_id=session_id,
        provider=provider,
        baton_instance=baton_instance,
        agent_session_id=agent_session_id,
    )


def model_error_event(
    session: Any,
    session_id: str,
    provider: str,
    baton_instance: str,
    agent_session_id: str,
) -> BatonEvent | None:
    """构造 model 降级 error 事件（run / probe 共用，Issue #21）。

    session.model_apply_error 非空 → 返回 error 事件（code=
    model_apply_failed，recoverable=true，message = 降级原因）；为空
    （未传参或已生效）→ None。与 thought_level_error_event 同构，两个入口
    共用本函数保证 run 事件流与 probe console 的消息内容一致。
    """
    reason = getattr(session, "model_apply_error", None)
    if not reason:
        return None
    return make_event(
        EVENT_ERROR,
        {"code": "model_apply_failed", "message": reason, "recoverable": True},
        ctx_session_id=session_id,
        provider=provider,
        baton_instance=baton_instance,
        agent_session_id=agent_session_id,
    )


def sandbox_error_event(
    session: Any,
    session_id: str,
    provider: str,
    baton_instance: str,
    agent_session_id: str,
) -> BatonEvent | None:
    """构造沙箱降级 error 事件（run / probe 共用，Issue #187）。

    session.sandbox_apply_error 非空 → 返回 error 事件（code=
    sandbox_apply_failed，recoverable=true，message = 降级原因）；为空
    （当前 codex 版本接受 sandboxPolicy）→ None。与 model_error_event
    同构，两个入口共用本函数保证 run 事件流与 probe console 的消息一致。
    """
    reason = getattr(session, "sandbox_apply_error", None)
    if not reason:
        return None
    return make_event(
        EVENT_ERROR,
        {"code": "sandbox_apply_failed", "message": reason, "recoverable": True},
        ctx_session_id=session_id,
        provider=provider,
        baton_instance=baton_instance,
        agent_session_id=agent_session_id,
    )


def default_mode_error_event(
    session: Any,
    session_id: str,
    provider: str,
    baton_instance: str,
    agent_session_id: str,
) -> BatonEvent | None:
    """构造 default_mode 降级 error 事件（run / probe 共用，设计 D2）。

    session.default_mode_apply_error 非空（resume / load 建会话时默认模式切换失败）
    → 返回 error 事件（code=default_mode_apply_failed，recoverable=true）；
    为空（new 已硬失败、未声明 default_mode 或已生效）→ None。
    与 thought_level_error_event 同构，两个入口共用本函数保证消息一致。
    """
    reason = getattr(session, "default_mode_apply_error", None)
    if not reason:
        return None
    return make_event(
        EVENT_ERROR,
        {"code": "default_mode_apply_failed", "message": reason, "recoverable": True},
        ctx_session_id=session_id,
        provider=provider,
        baton_instance=baton_instance,
        agent_session_id=agent_session_id,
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
            self.line(
                f"[turn] start (fidelity {self._fidelity}, capabilities: {self._capabilities})"
            )
        elif name == EVENT_MESSAGE_CHUNK:
            self._render_chunk(event)
        elif name == EVENT_TOOL_CALL:
            self._render_tool_call(data)
        elif name == EVENT_PLAN:
            entries = data.get("entries") or []
            self.line(f"[plan] {len(entries)} items")
        elif name == EVENT_HUMAN_REQUEST:
            kind_label = "permission" if data.get("kind") == "permission" else "question"
            self.line(f"[human_request] {kind_label}: {data.get('title')}")
        elif name == EVENT_ERROR:
            self.line(f"[error] {data.get('code')}: {data.get('message')}")
        elif name == EVENT_TURN_FINISHED:
            duration = data.get("duration_ms")
            seconds = f"{duration / 1000:.1f}s" if isinstance(duration, (int, float)) else "?"
            open_calls = data.get("open_tool_calls") or []
            suffix = f" (open tool calls: {len(open_calls)})" if open_calls else ""
            self.line(
                f"[turn] finished stop_reason={data.get('stop_reason')} took {seconds}{suffix}"
            )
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
            block_type = content.get("type") if isinstance(content, dict) else "unknown"
            self._piece(f"[non-text block: {block_type}]\n")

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
        head = f"[tool_call] {data.get('title')} (action={data.get('action')}"
        if targets:
            head += f" -> {targets}"
        head += ")"
        if status == TOOL_STATUS_COMPLETED:
            self.line(f"{head}... completed")
        elif status == TOOL_STATUS_FAILED:
            self.line(f"{head}... failed")
        elif status == TOOL_STATUS_CANCELLED:
            self.line(f"{head}... cancelled")
        else:
            self.line(f"{head} started")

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
            agent_cli=getattr(args, "agent", None),
            thought_level=getattr(args, "thought_level", None),
            model=getattr(args, "model", None),
            decline_mode_switch=getattr(args, "decline_mode_switch", True),
        )
    )


async def run_main(
    provider_name: str,
    session_id: str,
    workdir: str,
    server_url_cli: str | None,
    agent_cli: str | None = None,
    thought_level_cli: str | None = None,
    model_cli: str | None = None,
    conversation_cli: str | None = None,
    decline_mode_switch: bool = True,
    first_token_timeout_cli: float | None = None,
    event_gap_timeout_cli: float | None = None,
    new_session: bool = False,
) -> int:
    """run 命令主体：server 按 turn spawn 的正式入口（设计文档 §4.1 全生命周期）。

    流程与退出码：自检（2）→ WS attach（被拒 3）→ binding HTTP 交换 → 打开会话
    （new 时写回 binding；带 --agent 时先按能力切换 mode，未知 agent → 2）→
    session_started 上行 → 等待 prompt 命令 → 执行 turn → turn_finished →
    优雅关闭 → 退出码 0（error 收尾 / 暂存超限 4）。

    conversation_cli 为对话槽位（--conversation，可选）：缺省 None 等价主槽
    main——binding 读写走既有冻结路径，行为与旧版完全一致；显式槽位走带槽位
    形态路径（设计 §4.7）。

    new_session 对应 --new-session：忽略已存 binding 按 miss 打开会话（provider
    走各自的新建路径），新 id 经 resumed=="new" 的既有路径写回并覆盖旧值。
    供启动失败后的一次备用尝试使用；普通运行不带该参数，行为与旧版完全一致。
    """
    conversation = conversation_cli or "main"

    def out_print(text: str) -> None:
        print(text, file=sys.stdout, flush=True)

    configure_logging()
    logging.getLogger("baton.app").info(
        "run starting: provider=%s session=%s workdir=%s", provider_name, session_id, workdir
    )

    # 1. 启动自检（退出码 2）
    try:
        entry = prepare_entry(provider_name)
    except StartupCheckError as exc:
        out_print(f"startup check failed: {exc}")
        return exc.exit_code
    server_url = config_server_url(server_url_cli)
    if not server_url:
        out_print(
            "startup check failed: server address missing "
            "(--server-url or the BATON_SERVER_URL environment variable)"
        )
        return EXIT_STARTUP_CHECK
    # 传输层鉴权（协议 v1「传输层鉴权」节）：spawn 注入的 turn 级令牌，WS 与 binding 共用
    auth_token = config_auth_token()

    # 无响应双计时（Issue #278）：两个值都未传 = 关闭，行为与旧版一致
    no_response = NoResponsePolicy(
        first_token_seconds=first_token_timeout_cli,
        event_gap_seconds=event_gap_timeout_cli,
    )
    provider = build_provider(
        entry, decline_mode_switch=decline_mode_switch, no_response=no_response
    )
    try:
        await provider.start()
    except StartupCheckError as exc:
        out_print(f"startup check failed: {exc}")
        return exc.exit_code

    baton_instance = new_baton_instance()
    ctx = TurnContext(session_id=session_id, provider=provider_name, conversation=conversation)
    channel = WsChannel(
        server_url,
        session_id=session_id,
        provider=provider_name,
        baton_instance=baton_instance,
        buffer=EventBuffer(),
        auth_token=auth_token,
    )
    runner = TurnRunner(channel=channel, ctx=ctx, baton_instance=baton_instance)

    # 0. 加固项：SIGTERM 优雅取消（走完 turn_finished(cancelled) → 退出码 0，§2.11/§2.12）
    #    + 父进程死亡检测（server 死 → baton 随即退出，无孤儿，§2.11）
    loop = asyncio.get_running_loop()
    holder: dict = {}
    parent_gone = asyncio.Event()

    def _on_sigterm() -> None:
        logging.getLogger("baton.app").info(
            "SIGTERM received: cancelling the running turn gracefully"
        )
        runner.request_cancel()

    install_sigterm(_on_sigterm, loop)

    def _on_parent_gone() -> None:
        # server 死后 WS 必断、prompt 必不到：随即退出（退出码 4，对账兜底标记失败）。
        # 注意：这里是同步回调，close/cancel 等 async 清理无法执行——
        # 必须走同步 kill_child 立即终止 agent（PDEATHSIG 作内核级兜底），
        # 随后 os._exit，不留孤儿。
        logging.getLogger("baton.app").critical("parent process (server) died, baton exits now")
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
        out_print(f"attach rejected: {exc}")
        await _stop_parent_watch(parent_watch)
        return EXIT_ATTACH_REJECTED

    # 3. binding 交换 + 打开会话 + session_started 上行
    # cursor print 通道的 agent_session_id 在 prompt 之后才产生（spawn 时
    # CLI 阻塞读 stdin，session_id 随首个 turn 建立）：establish 阶段能写回
    # 就写回，写不了（id 为空）记下状态，turn 结束后补写（见 run_turn 之后）
    binding_state = {"written": False, "client": None}

    async def establish() -> AsyncIterator[BatonEvent]:
        client = BindingClient(server_url, auth_token=auth_token)
        binding_state["client"] = client
        # 步骤级 INFO（Issue #229 观察项）：建立阶段卡住时，文件日志能直接
        # 看出停在哪一步（binding 查询 / 打开会话 / session_started 已上行）
        logging.getLogger("baton.app").info(
            "establish: querying the session binding (provider=%s)", provider_name
        )
        if entry.mode == "exec":
            # §3.5：exec 无状态——binding 查询照走但恒按 miss 处理，
            # 无 provider 会话 id 可写回（不执行 PUT），不产生 binding 事件。
            with contextlib.suppress(BindingHttpError):
                await client.get(session_id, provider_name, conversation)
            agent_session_id = None
        elif new_session:
            # --new-session（Issue #289）：显式新建 native 会话，跳过 binding
            # 查询、恒按 miss 打开会话（provider 走各自的新建路径，codex 即
            # thread/start）；新 id 由下方 resumed=="new" 的既有路径写回并覆盖
            # 旧值。普通运行不带该参数，仍按原样恢复原会话。
            logging.getLogger("baton.app").info(
                "establish: --new-session given, skipping the binding query "
                "and starting a new agent session"
            )
            agent_session_id = None
        else:
            try:
                agent_session_id = await client.get(session_id, provider_name, conversation)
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
        logging.getLogger("baton.app").info(
            "establish: opening the agent session (provider=%s)", provider_name
        )
        session = await provider.open_session(
            workdir,
            Binding(agent_session_id),
            agent=agent_cli,
            thought_level=thought_level_cli,
            model=model_cli,
        )
        holder["session"] = session
        logging.getLogger("baton.app").info(
            "establish: agent session opened (resumed=%s)", session.resumed
        )
        if entry.mode != "exec" and session.resumed == "new" and session.agent_session_id:
            # 查无 binding → new → 写回；写回失败不阻断 turn（§2.3）
            written = await client.put(
                session_id, provider_name, session.agent_session_id, conversation
            )
            binding_state["written"] = written
            if not written:
                yield make_event(
                    EVENT_ERROR,
                    {
                        "code": "binding_write_failed",
                        "message": "binding write-back failed (already retried)",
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
        # thought_level 降级 error 先于 session_started 上行（设计 §6.1 硬指标：
        # session_started 时本 turn 全部 turn 级配置已生效或已降级上报）
        tl_event = thought_level_error_event(
            session,
            session_id,
            provider_name,
            baton_instance,
            session.agent_session_id,
        )
        if tl_event is not None:
            yield tl_event
        # model 降级 error 先于 session_started 上行（同 thought_level 的硬指标位：
        # session_started 时本 turn 全部 turn 级配置已生效或已降级上报）
        model_event = model_error_event(
            session,
            session_id,
            provider_name,
            baton_instance,
            session.agent_session_id,
        )
        if model_event is not None:
            yield model_event
        # 沙箱降级 error 先于 session_started 上行（codex，Issue #187；同硬指标位：
        # 旧版 codex 拒 sandboxPolicy 时回退线程沙箱要可见，不静默）
        sandbox_event = sandbox_error_event(
            session,
            session_id,
            provider_name,
            baton_instance,
            session.agent_session_id,
        )
        if sandbox_event is not None:
            yield sandbox_event
        dm_event = default_mode_error_event(
            session,
            session_id,
            provider_name,
            baton_instance,
            session.agent_session_id,
        )
        if dm_event is not None:
            yield dm_event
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
        # resume 兜底标题（zcode 专属，按鸭子类型取用）：generated 标题常在
        # 上一个进程退出后才异步生成，本处把 session/read 读到的现值补报给
        # server，晚到的推送收不到也不丢
        initial_title = getattr(session, "initial_title", None)
        title_info = initial_title() if callable(initial_title) else None
        if title_info:
            yield make_event(
                EVENT_SESSION_TITLE,
                {
                    "title": title_info.get("title"),
                    "source": title_info.get("source"),
                },
                ctx_session_id=session_id,
                provider=provider_name,
                baton_instance=baton_instance,
                agent_session_id=session.agent_session_id,
            )

    try:
        # 3+4. 建立阶段 + 等待 prompt 命令，整体套上「取消竞争 + 超时」护栏
        # （Issue #229）：沉默不死的 agent 不再把 turn 悬成无限 running，
        # SIGTERM / cancel_turn 也能打断这一阶段（原实现只在 run_turn 里
        # 观察取消标记，建立阶段挂住时只能靠 server SIGKILL 收场）。
        _cmd_id, blocks = await _guarded_pre_run(runner, establish())
    except AttachRejected as exc:
        # 中 turn 重连被拒（版本 / session 失效）：终态，退出码 3
        out_print(f"attach rejected: {exc}")
        await _stop_parent_watch(parent_watch)
        return EXIT_ATTACH_REJECTED
    except StartupCheckError as exc:
        # agent 切换失败（未知 agent / provider 无 mode 能力 / exec 带 --agent）：
        # 启动自检语义，退出码 2（评审决策 11）
        out_print(f"startup check failed: {exc}")
        await _shutdown(runner, holder)
        await _stop_parent_watch(parent_watch)
        return EXIT_STARTUP_CHECK
    except (RpcError, ConnectionError) as exc:
        _log_session_failure(provider, exc)
        out_print(f"agent session setup failed: {exc}")
        await _shutdown(runner, holder)
        await _stop_parent_watch(parent_watch)
        return EXIT_TURN_ERROR
    except _PreRunCancelled:
        # 取消发生在 turn 开跑之前：没有可中断的执行流，尽力直发
        # turn_finished(cancelled)（退出码 0，取消是正常终态，§2.11）
        logging.getLogger("baton.app").info(
            "turn cancelled before the agent started running, exiting (phase: pre-run)"
        )
        await runner.abort_cancelled()
        await _shutdown(runner, holder)
        await _stop_parent_watch(parent_watch)
        return EXIT_OK
    except _PreRunTimedOut:
        # 建立阶段超时：agent 进程活着但一直不应答（Issue #229 的现场形态）。
        # stdout 那行会被 server 采集为 exit=4 的 error_message。带上 provider
        # 当前卡住的阶段名（Issue #289）：120 秒护栏覆盖绑定查询 + 建立会话 +
        # 等待 prompt 整段，光有超时字样证明不了恢复请求发起过——podium 判定
        # 恢复失败形态时按阶段名（session/resume）确认
        phase = getattr(provider, "current_phase", None) or "unknown"
        logging.getLogger("baton.app").error(
            "pre-run phase (binding exchange + session setup + prompt wait) did not "
            "complete within %.0fs, giving up (phase: %s)",
            ESTABLISH_TIMEOUT_SECONDS,
            phase,
        )
        out_print(
            f"agent session setup failed: {STARTUP_TIMEOUT_STDOUT_MARKER} "
            f"{ESTABLISH_TIMEOUT_SECONDS:.0f}s, giving up (phase: {phase})"
        )
        await runner.abort_startup_timeout(ESTABLISH_TIMEOUT_SECONDS)
        await _shutdown(runner, holder)
        await _stop_parent_watch(parent_watch)
        return EXIT_TURN_ERROR

    # 4.5 技能分词翻译（skill_token 模块头有完整说明）：首个 text 块的
    # `/技能名` 按 provider 落实（zcode → $前缀）；无分词 / 校验不命中 /
    # 无翻译目标 / 采集失败一律原样透传，不中断 turn
    blocks = await translate_prompt_blocks(entry, provider_name, workdir, blocks)

    # 5. 执行 turn（stream / message 模式经 output_mode 切换）
    stop_reason: str
    try:
        stop_reason = await runner.run_turn(
            holder["session"], blocks, output_mode=entry.output_mode
        )
    except AttachRejected as exc:
        out_print(f"attach rejected: {exc}")
        await runner.finish()
        await _stop_parent_watch(parent_watch)
        return EXIT_ATTACH_REJECTED
    except BufferOverflow:
        # 暂存超上限：尽力上报后放弃（退出码 4，对账兜底；§2.11）
        logging.getLogger("baton.app").error("event buffer over the limit, giving up this turn")
        await runner.abort_overflow()
        stop_reason = "error"
    finally:
        await _shutdown(runner, holder)
        await _stop_parent_watch(parent_watch)

    # 补写 binding（cursor print 通道：agent_session_id 在 turn 中途才产生）。
    # 尽力而为，失败不影响退出码（server 可从 session_started / 事件流补记）
    if (
        entry.mode != "exec"
        and not binding_state["written"]
        and (session := holder.get("session")) is not None
        and getattr(session, "agent_session_id", "")
        and isinstance(binding_state["client"], BindingClient)
    ):
        with contextlib.suppress(BindingHttpError):
            await binding_state["client"].put(
                session_id, provider_name, session.agent_session_id, conversation
            )

    logging.getLogger("baton.app").info("turn finished: stop_reason=%s", stop_reason)
    return EXIT_OK if stop_reason != "error" else EXIT_TURN_ERROR


async def _pre_run(
    runner: TurnRunner, events: AsyncIterator[BatonEvent]
) -> tuple[str | None, list[dict]]:
    """establish -> wait_prompt，按 TurnRunner 状态机顺序执行（护栏内的实际工作体）。"""
    await runner.establish(events)
    return await runner.wait_prompt()


async def _guarded_pre_run(
    runner: TurnRunner, events: AsyncIterator[BatonEvent]
) -> tuple[str | None, list[dict]]:
    """Run establish + wait_prompt under the cancel race and the deadline (Issue #229).

    Why the guard exists: an agent process that stays alive but never answers
    leaves open_session awaiting an RPC reply forever. session_started then
    never goes up, the server never sends the prompt, and both sides wait on
    each other while the turn shows running. The guard bounds this phase by
    ESTABLISH_TIMEOUT_SECONDS and lets a cancel (SIGTERM / cancel_turn)
    interrupt it. Cancelling the coroutine is enough for cleanup: providers
    close their agent child in open_session's except BaseException path.
    """
    pre_run = asyncio.create_task(_pre_run(runner, events))
    cancel = asyncio.create_task(runner.wait_cancel())
    try:
        done, _pending = await asyncio.wait(
            {pre_run, cancel},
            timeout=ESTABLISH_TIMEOUT_SECONDS,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if pre_run in done:
            # 正常完成（RpcError / ConnectionError 等异常原样向上抛，
            # 由 run_main 既有的 except 分支处理）
            return pre_run.result()
        pre_run.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await pre_run
        if cancel in done:
            raise _PreRunCancelled
        raise _PreRunTimedOut
    finally:
        cancel.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await cancel


def _log_session_failure(provider: object, exc: Exception) -> None:
    """会话建立失败时把失败原因原文写入 baton 文件日志：error 级，带失败所处阶段名。

    stdout 上的那行"agent 会话建立失败"在 podium 侧现在会被采集进错误信息，
    但文件日志仍是最完整的排障记录（不受采集口径影响），两者互补。
    阶段名取值为英文小写（便于日志过滤）：acp 家族 initialize / session/load /
    agent_mode；codex initialize / session/start / session/resume（Issue #289，
    供 podium 确认恢复请求发起过）；provider 未跟踪阶段时为"未知阶段"。
    """
    phase = getattr(provider, "current_phase", None) or "unknown phase"
    logging.getLogger("baton.app").error("agent session setup failed (phase: %s): %s", phase, exc)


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

    时序说明：SIGTERM 到达即置取消标记。run_turn 之前的阶段（binding 交换 /
    打开会话 / 等待 prompt）由 _guarded_pre_run 竞争该标记（Issue #229），
    取消即刻生效；run_turn 阶段由其内部 watcher 观察标记并 session/cancel。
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
            agent_cli=getattr(args, "agent", None),
            thought_level_cli=getattr(args, "thought_level", None),
            model_cli=getattr(args, "model", None),
            conversation_cli=getattr(args, "conversation", None),
            decline_mode_switch=getattr(args, "decline_mode_switch", True),
            first_token_timeout_cli=getattr(args, "first_token_timeout", None),
            event_gap_timeout_cli=getattr(args, "event_gap_timeout", None),
            new_session=getattr(args, "new_session", False),
        )
    )


def doctor_entry(args: argparse.Namespace) -> int:
    """doctor：内部排障自检（设计文档 §3.4）——安装状态 / server 可达性 / 日志目录可写性。

    退出码：0 = 无硬性故障；1 = 存在故障（server 已配置但不可达 / 日志目录不可写）。
    """
    failures = 0
    print("== provider availability ==")
    for entry in sorted(CATALOG.values(), key=lambda e: e.name):
        probe = probe_install(entry)
        mark = "OK  " if probe.ok else "INFO"
        resolution = probe.binary
        if resolution is not None and resolution.path:
            # 命中哪一层、解析出的绝对路径——部署检查一眼可见（设计决定 D-7）
            where = f"{resolution.source} -> {resolution.path}"
        elif resolution is not None:
            where = f"executable not found (command: {entry.command})"
        elif probe.ok:
            where = probe.detail
        else:
            where = "unavailable (run with this provider fails with exit code 2)"
        print(f"[{mark}] {entry.name} ({entry.mode}): {where}")
        if resolution is not None and not resolution.path:
            # 找不到时把修复办法一并列出：doctor 要能直接给出下一步动作
            for line in provider_binary_error(entry, resolution).splitlines():
                print(f"        {line}")

    print("== log directory writability ==")
    ok, detail = log_dir_writable()
    print(f"[{'OK  ' if ok else 'FAIL'}] {detail}")
    if not ok:
        failures += 1

    print("== server reachability ==")
    server_url = config_server_url(getattr(args, "server_url", None))
    if not server_url:
        print(
            "[SKIP] server address not configured (--server-url / BATON_SERVER_URL) "
            "-- required by run mode"
        )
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
        print(f"[{'OK  ' if reachable else 'FAIL'}] {server_url} ({detail})")
        if not reachable:
            failures += 1

    print(f"== result: {'all passed' if failures == 0 else f'{failures} failed'} ==")
    return EXIT_OK if failures == 0 else 1


def providers_list_entry(as_json: bool = False) -> int:
    """providers list：内置 catalog 与本机可用状态（列出的是全部可用 provider）。

    可用性按 mode 感知探测：zcode 列出解析出的 node / 入口 / provider 表路径，
    不可用时列出整条候选链，排障一眼可见缺了哪一环。

    --json 输出机器可读快照（Issue #178，podium 定期探测消费）：
    {"providers": [{"name", "mode", "command", "available", "source", "path"}]}。
    探测是纯本地操作（四层解析 + 登录态探测，毫秒级，不 spawn agent）。
    """
    entries = sorted(CATALOG.values(), key=lambda e: e.name)
    if as_json:
        rows = []
        for entry in entries:
            probe = probe_install(entry)
            rows.append(
                {
                    "name": entry.name,
                    "mode": entry.mode,
                    "command": entry.command,
                    "available": probe.ok,
                    "source": probe.binary.source if probe.binary else "",
                    "path": (probe.binary.path if probe.binary else "") or probe.detail,
                }
            )
        print(json.dumps({"providers": rows}, ensure_ascii=False))
        return EXIT_OK
    width = max([len(e.name) for e in entries] + [4])
    print(f"{'NAME'.ljust(width)}  MODE  COMMAND     AVAILABLE")
    for entry in entries:
        probe = probe_install(entry)
        where = (
            probe.detail
            if probe.ok
            else f"unavailable ({probe.detail}; startup check failed, exit code 2)"
        )
        print(f"{entry.name.ljust(width)}  {entry.mode:<5}  {entry.command:<10}  {where}")
    return EXIT_OK


# ---- metadata 命令（设计文档 §4：能力探测，只读、零存储）----

# 每 provider 采集全程的总截止（秒，wall clock，覆盖全部通道；§4.7.5 可注入）
METADATA_DEADLINE_SECONDS = 20.0


def metadata_sandbox_dir() -> Path:
    """中立探测目录（§4.4）：$BATON_HOME/baton/metadata-sandbox/，自动创建。

    「中立」指不属于任何项目的空目录，agent 只加载全局配置；该目录只承载
    「存在且为空」这一事实，baton 不写任何文件（零存储第三例外）。
    """
    path = default_root() / "metadata-sandbox"
    path.mkdir(parents=True, exist_ok=True)
    return path


async def _collect_provider(
    entry: ProviderEntry,
    cwd: str,
    scope: Scope,
    *,
    deadline_seconds: float,
) -> ProviderMetadata:
    """采集一个 provider：主通道成败决定条目 ok；补充通道失败降级为 warning。

    总截止（§4.7.5）覆盖全部通道：主通道未完成 → ok=false + deadline_exceeded；
    补充通道未完成 → warning 降级，已拿到的主数据照常输出。超时经 wait_for
    取消在途采集，收集器内部收尾逻辑负责立即回收子进程。
    """
    name = entry.name
    started = time.monotonic()
    deadline_at = started + deadline_seconds
    try:
        collectors = build_metadata_collectors(entry)
    except StartupCheckError as exc:
        # 未知通道名等声明错误：开发阶段问题，按启动自检失败（退出码 2）处理
        return make_failure(name, "startup_check_failed", str(exc))

    primary, supplements = collectors[0], collectors[1:]

    async def _run(channel_collector: MetadataCollector) -> ChannelResult:
        remaining = deadline_at - time.monotonic()
        return await asyncio.wait_for(channel_collector.collect(cwd), timeout=max(remaining, 0.01))

    try:
        primary_result = await _run(primary)
    except TimeoutError:
        return make_failure(
            name,
            "deadline_exceeded",
            f"primary channel {primary.channel} passed the total deadline "
            f"({deadline_seconds}s), collection stopped",
        )
    except MetadataCollectError as exc:
        return make_failure(name, exc.code, exc.message)

    degraded_warnings: list[str] = []
    supplement_results: list[ChannelResult] = []
    for supplement in supplements:
        if deadline_at - time.monotonic() <= 0:
            degraded_warnings.append(
                f"supplement channel {supplement.channel} passed the total deadline "
                f"({deadline_seconds}s), skipped"
            )
            continue
        try:
            supplement_results.append(await _run(supplement))
        except TimeoutError:
            degraded_warnings.append(
                f"supplement channel {supplement.channel} passed the total deadline "
                f"({deadline_seconds}s), skipped"
            )
        except MetadataCollectError as exc:
            degraded_warnings.append(
                f"supplement channel {supplement.channel} not usable, degraded: {exc.message}"
            )

    merged = merge_results(
        name,
        primary_result,
        supplement_results,
        scope=scope,
        duration_ms=int((time.monotonic() - started) * 1000),
    )
    merged.warnings.extend(degraded_warnings)
    return merged


def _emit_metadata_output(results: list[ProviderMetadata], as_json: bool, stream: TextIO) -> None:
    """输出采集结果：两种格式的结尾换行由这里统一驱动（§4.7.7，恒一个换行）。"""
    text = render_json(results) if as_json else "\n\n".join(render_human(item) for item in results)
    print(text, file=stream, flush=True)


async def metadata_main(
    provider_name: str | None,
    workdir: str | None,
    as_json: bool,
    out: TextIO | None = None,
    *,
    deadline_seconds: float = METADATA_DEADLINE_SECONDS,
) -> int:
    """metadata 命令主体：能力探测（设计文档 §4）。

    两种命令形态（§4.6）：
    - 单 provider（provider_name 非空）：退出码反映该次采集——0 成功（含补充
      通道降级）/ 2 启动检查失败 / 4 主通道失败；
    - 全量（provider_name 为空，遍历全部 catalog 条目）：退出码恒 0，单条目
      失败仅在条目内标注 ok=false + error，不中断遍历。

    scope（§4.4）：--workdir 先 Path.resolve() 为绝对路径再进 collect（立规：
    相对 cwd 会导致子进程目录切换后参数解析歧义）；缺省用中立目录，天然绝对。
    """
    stream = out if out is not None else sys.stdout

    # ---- scope 解析：先定采集视角目录，两个通道共用（§4.4 spawn cwd 一致性）----
    if workdir is not None:
        cwd = str(Path(workdir).resolve())
        scope = Scope(mode=SCOPE_PROJECT, workdir=cwd)
    else:
        cwd = str(metadata_sandbox_dir())
        scope = Scope(mode=SCOPE_GLOBAL, workdir=None)

    names = [provider_name] if provider_name is not None else sorted(CATALOG)
    results: list[ProviderMetadata] = []
    exit_code = EXIT_OK

    for name in names:
        try:
            entry = prepare_entry(name)
        except StartupCheckError as exc:
            if provider_name is not None:
                # 单 provider 启动检查失败（§4.5）：--json 输出完整信封（单个
                # ok=false 条目），否则仅人类可读错误文本；退出码 2
                if as_json:
                    _emit_metadata_output(
                        [make_failure(name, "startup_check_failed", str(exc))], True, stream
                    )
                else:
                    print(f"startup check failed: {exc}", file=stream, flush=True)
                return EXIT_STARTUP_CHECK
            results.append(make_failure(name, "startup_check_failed", str(exc)))
            continue

        if not entry.metadata_collectors:
            failure = make_failure(
                name,
                "metadata_not_supported",
                f"provider {name} declares no metadata collection channel (metadata not supported)",
            )
            if provider_name is not None:
                if as_json:
                    _emit_metadata_output([failure], True, stream)
                else:
                    print(f"startup check failed: {failure.error_message}", file=stream, flush=True)
                return EXIT_STARTUP_CHECK
            results.append(failure)
            continue

        meta = await _collect_provider(entry, cwd, scope, deadline_seconds=deadline_seconds)
        results.append(meta)
        if provider_name is not None and not meta.ok:
            exit_code = EXIT_TURN_ERROR  # 单 provider 形态：主通道失败 → 退出码 4

    # config_layout 是布局表的静态产出，与采集成败无关（未收录的 provider 为
    # None，序列化时省略）；成功与失败条目都携带
    for meta in results:
        meta.config_layout = config_layout_json(meta.provider)

    _emit_metadata_output(results, as_json, stream)
    return exit_code


def metadata_entry(args: argparse.Namespace) -> int:
    """metadata 命令的同步入口（CLI 调用，内部转 asyncio）。"""
    return asyncio.run(
        metadata_main(
            provider_name=args.provider,
            workdir=args.workdir,
            as_json=bool(args.json),
        )
    )


def sync_entry(args: argparse.Namespace) -> int:
    """sync 命令入口：读 manifest，按布局表写入各 provider 的原生配置文件。

    不连 server、不 spawn 任何 agent，纯本地文件操作。退出码：0 全部成功；
    2 manifest 不存在 / 非法 / --provider 未收录；4 一个或多个目标写入失败
    （其余目标不受影响，逐个执行）。
    """
    import json

    from baton.provision import SyncError, load_manifest, render_sync_human, run_sync

    stream = sys.stdout
    try:
        manifest, base_dir = load_manifest(args.manifest)
        result, any_failed = run_sync(
            manifest,
            base_dir,
            provider_filter=list(args.provider) if args.provider else None,
            dry_run=bool(args.dry_run),
            home=args.home,
        )
    except SyncError as exc:
        print(f"invalid manifest: {exc}", file=sys.stderr, flush=True)
        return EXIT_STARTUP_CHECK
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2), file=stream, flush=True)
    else:
        print(render_sync_human(result), file=stream, flush=True)
    return EXIT_TARGET_FAILED if any_failed else EXIT_OK
