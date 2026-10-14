"""启动序列编排。

两条分支（设计文档 §3.4，决策 22）：
- run（P2 交付）：自检 → attach → binding HTTP 交换 → open_session →
  server 收到 session_started 事件后经 WS 命令下发 prompt → 执行 turn → 优雅退出；
- probe（P1 交付，no-server 调试模式）：自检 → debug 缓存 → open_session →
  --prompt 执行 turn → 事件流全打 console → 退出。

失败路径：catalog 未命中 / 未安装 → 人类可读错误 + 退出码 2，不连 server；
turn 以 error 收尾 → 退出码 4。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from typing import IO, TextIO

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
from baton.debugcache import DebugCache
from baton.events import (
    EVENT_ERROR,
    EVENT_MESSAGE_CHUNK,
    EVENT_PLAN,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    TOOL_STATUS_CANCELLED,
    TOOL_STATUS_COMPLETED,
    TOOL_STATUS_FAILED,
    BatonEvent,
)
from baton.providers.acp.rpc import RpcError
from baton.providers.base import Binding, TurnContext
from baton.providers.registry import build_provider

EXIT_OK = 0
EXIT_TURN_ERROR = 4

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
        """工具调用渲染：title + action + targets + 状态。"""
        status = data.get("status")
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
