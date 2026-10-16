"""ACP 模式的 Provider 与 AgentSession 实现。

一次 open_session 的完整序列（设计文档 §3.2 / §2.3）：
spawn agent 子进程 → initialize（能力探测 + 补丁匹配）→ 按恢复策略建会话：
- new：session/new，成功后由调用方写回 binding；
- resume：session/resume（不 replay，首选）；
- load：session/load，replay 流就地吞掉不重报（server 库里已有全部历史）。

prompt() 产出归一化事件流：turn_started → 内容/工具/计划事件 → turn_finished；
agent 崩溃 / 协议错误时合成 error + turn_finished(stop_reason=error)，
保证 server 侧 turn 状态机不悬空（§2.7 保证 6）。
"""

from __future__ import annotations

import asyncio
import os
import socket
import time

from baton.catalog import ProviderEntry, StartupCheckError, check_install, fidelity_of
from baton.events import (
    EVENT_ERROR,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    BatonEvent,
    make_event,
)
from baton.providers.acp.handshake import (
    AgentInfo,
    choose_recovery,
    extract_agent_info,
    request_initialize,
)
from baton.providers.acp.normalizer import Normalizer
from baton.providers.acp.patches import AgentCompatibilityPatch, match_patch
from baton.providers.acp.rpc import RpcConnection, RpcError
from baton.providers.acp.transport import AgentTransport
from baton.providers.base import Binding, TurnContext

# prompt 摘要截断长度（turn_started 的 prompt_summary）
_SUMMARY_MAX = 50

_STOP_ERROR = "error"


class AcpProvider:
    """acp 模式 provider：每 turn 一个 agent 子进程（决策 6）。"""

    def __init__(self, entry: ProviderEntry) -> None:
        self._entry = entry
        self.name = entry.name
        self.mode = entry.mode

    async def start(self) -> None:
        """启动自检：安装校验（catalog 命中已在 resolve 保证）。不 spawn 进程。"""
        if check_install(self._entry) is None:
            raise StartupCheckError(
                f"provider {self.name} 未安装或不可达：找不到命令 `{self._entry.command}`"
            )

    async def open_session(
        self, workdir: str, binding: Binding | None, agent: str | None = None
    ) -> AcpSession:
        """spawn → initialize → 按恢复策略建会话（agent 非空时随后切换 mode）。"""
        transport = AgentTransport(
            command=self._entry.command,
            args=list(self._entry.args),
            cwd=workdir,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
        )
        rpc = RpcConnection(
            transport=transport,
            notification_handler=lambda method, params: _on_notification(rpc, method, params),
            # 授权往返暂缓（决策 12 / §2.10）：full access 启动下不应出现；
            # 万一出现，回方法不存在让 agent 走失败路径，不让 baton 悬挂。
            server_request_handler=None,
        )
        await rpc.start()
        try:
            raw = await request_initialize(rpc)
            probe = extract_agent_info(raw)
        except (RpcError, ConnectionError):
            await rpc.close()
            raise

        # 补丁匹配（catalog compat_patch 三态：auto / 补丁名 / none），
        # 匹配后先给 rewrite_initialize_result 一次能力勘误的机会
        patch = match_patch(self._entry.compat_patch, probe.agent_name, probe.agent_version)
        if patch is not None:
            raw = patch.rewrite_initialize_result(raw) or raw
        agent_info = extract_agent_info(raw)

        recovery = choose_recovery(agent_info, binding)
        session = AcpSession(
            entry=self._entry,
            rpc=rpc,
            agent_info=agent_info,
            patch=patch,
            workdir=workdir,
        )
        try:
            await session._establish(recovery, binding)  # noqa: SLF001 - 同模块内构建
            if agent:
                # agent 切换必须在 session_started 上报之前完成（评审决策 11 / v1.8.1）
                await session.apply_agent_selection(agent)
        except BaseException:
            await session.close()  # 切换失败不留 agent 孤儿进程
            raise
        return session

    async def stop(self) -> None:
        """provider 级资源回收：无。"""


def _on_notification(rpc: RpcConnection, method: str, params: dict) -> None:
    """通知分发：session/update 进会话队列；其余记排障尾巴即弃。"""
    session = getattr(rpc, "_baton_session", None)
    if method == "session/update" and session is not None:
        session.feed_update(params)
    else:
        rpc.transport.stderr_tail.append(f"[baton:notification] {method}")


def new_baton_instance() -> str:
    """进程随机标识（决策：attach 上报、重连复用；envelope 保留为排障归属）。

    尾段 6 位十六进制（设计 §2.5 示例 baton@host/3f9a2c），P2 起承担重连映射。
    """
    return f"baton@{socket.gethostname()}/{os.urandom(3).hex()}"


class AcpSession:
    """一次 ACP 会话：执行 turn、产出归一化事件流。"""

    def __init__(
        self,
        entry: ProviderEntry,
        rpc: RpcConnection,
        agent_info: AgentInfo,
        patch: AgentCompatibilityPatch | None,
        workdir: str,
    ) -> None:
        self._entry = entry
        self._rpc = rpc
        self._agent_info = agent_info
        self._patch = patch
        self._workdir = workdir
        self._queue: asyncio.Queue = asyncio.Queue()
        self._swallow_replay = False
        self._closed = False
        self._baton_instance = new_baton_instance()
        self.agent_session_id = ""
        self.resumed = "new"
        rpc._baton_session = self  # noqa: SLF001 - 通知回路的反向接线

    # ---- 通知入口（rpc 回调） ----

    def feed_update(self, params: dict) -> None:
        """session/update 通知进队；replay 吞噬期只吞不排。"""
        if self._swallow_replay:
            return
        self._queue.put_nowait(params)

    # ---- 会话建立 ----

    async def _establish(self, recovery: str, binding: Binding | None) -> None:
        """按恢复策略建会话：new / resume / load（吞 replay）。"""
        params = {"cwd": self._workdir, "mcpServers": []}
        if recovery == "new":
            result = await self._rpc.request("session/new", params)
            self.agent_session_id = str(result.get("sessionId", ""))
            self.resumed = "new"
            self._establish_result = result
            return

        assert binding is not None and binding.agent_session_id
        self.agent_session_id = binding.agent_session_id
        session_params = {**params, "sessionId": self.agent_session_id}
        if recovery == "resume":
            result = await self._rpc.request("session/resume", session_params)
            self.resumed = "resume"
            self._establish_result = result
            return

        # load：agent 会先重放历史（session/update 流），应答在后 —— 重放就地吞掉
        self._swallow_replay = True
        try:
            result = await self._rpc.request("session/load", session_params)
        finally:
            self._swallow_replay = False
        self.resumed = "load"
        self._establish_result = result

    async def apply_agent_selection(self, agent: str) -> None:
        """按能力择优切换 agent mode（评审决策 11；在 session_started 上报前调用）。

        能力判定与优先级（v1.8.1 定死）：
        1. 会话建立应答声明 `modes.availableModes` → `session/set_mode`；
        2. 否则 `configOptions` 含 category=mode 的 select → `session/set_config_option`；
        3. 都没有，或 agent 不在可用列表 → StartupCheckError（启动自检失败，退出码 2）。
        """
        result = getattr(self, "_establish_result", None)
        if not isinstance(result, dict):
            raise StartupCheckError(f"provider 未上报会话能力，无法切换 agent：{agent}")

        modes = result.get("modes")
        if isinstance(modes, dict) and isinstance(modes.get("availableModes"), list):
            available_ids = [
                str(item.get("id"))
                for item in modes["availableModes"]
                if isinstance(item, dict) and item.get("id")
            ]
            if agent not in available_ids:
                raise StartupCheckError(
                    f"agent 未在可用列表中：{agent}（可用：{available_ids or '空'}）"
                )
            await self._rpc.request(
                "session/set_mode",
                {"sessionId": self.agent_session_id, "modeId": agent},
            )
            return

        mode_ids: list[str] = []
        config_options = result.get("configOptions")
        if isinstance(config_options, list):
            for group in config_options:
                if not isinstance(group, dict) or group.get("category") != "mode":
                    continue
                options = group.get("options")
                if not isinstance(options, list):
                    continue
                for item in options:
                    if isinstance(item, dict) and isinstance(item.get("value"), str):
                        mode_ids.append(item["value"])
        if mode_ids:
            if agent not in mode_ids:
                raise StartupCheckError(f"agent 未在可用列表中：{agent}（可用：{mode_ids}）")
            await self._rpc.request(
                "session/set_config_option",
                {"sessionId": self.agent_session_id, "category": "mode", "value": agent},
            )
            return

        raise StartupCheckError(
            f"provider 未声明 mode 能力（无 modes / configOptions mode），无法切换 agent：{agent}"
        )

    # ---- 属性 ----

    @property
    def fidelity(self) -> str:
        """保真度静态标定：catalog missing 非空即 partial（标定逻辑归 catalog）。"""
        return fidelity_of(self._entry)

    @property
    def agent_info(self) -> AgentInfo:
        return self._agent_info

    @property
    def baton_instance(self) -> str:
        return self._baton_instance

    # ---- turn 执行 ----

    async def prompt(self, turn: TurnContext, blocks: list[dict]):
        """执行一个 turn，产出归一化事件流。

        事件顺序：turn_started → message_chunk / tool_call / plan… → turn_finished。
        agent 崩溃或协议错误时：error + 合成 turn_finished(error)。
        """
        normalizer = Normalizer(
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
            workdir=self._workdir,
            patch=self._patch,
        )
        if self._patch is not None:
            # 补丁改写下行 prompt 块（None = 原样）
            blocks = self._patch.rewrite_prompt_blocks(blocks) or blocks
        yield make_event(
            EVENT_TURN_STARTED,
            {
                "prompt_summary": _prompt_summary(blocks),
                "block_count": len(blocks),
            },
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )

        started = time.monotonic()
        stop_reason: str | None = None
        failure: Exception | None = None
        request_task = asyncio.create_task(
            self._rpc.request(
                "session/prompt", {"sessionId": self.agent_session_id, "prompt": blocks}
            )
        )
        try:
            while True:
                if request_task.done():
                    # 应答已到：排空在途通知（应答前的更新保证先于 turn_finished）
                    while not self._queue.empty():
                        for event in self._normalize(normalizer, self._queue.get_nowait(), turn):
                            yield event
                    try:
                        result = request_task.result()
                        stop_reason = str(result.get("stopReason", _STOP_ERROR))
                    except (RpcError, ConnectionError) as exc:
                        failure = exc
                    break
                try:
                    update = await asyncio.wait_for(self._queue.get(), timeout=0.05)
                except TimeoutError:
                    continue
                for event in self._normalize(normalizer, update, turn):
                    yield event
        finally:
            # 消费方提前退出时，不让在途请求悬挂
            if not request_task.done():
                request_task.cancel()

        duration_ms = int((time.monotonic() - started) * 1000)
        normalizer.end_turn()

        if failure is not None:
            recoverable = isinstance(failure, ConnectionError)
            yield self._error_event(
                turn,
                code="agent_connection_lost" if recoverable else "agent_error",
                message=str(failure),
                recoverable=recoverable,
            )
            stop_reason = _STOP_ERROR

        data = {
            "stop_reason": stop_reason or _STOP_ERROR,
            "usage": None,
            "duration_ms": duration_ms,
            "open_tool_calls": normalizer.open_tool_calls(),
        }
        yield make_event(
            EVENT_TURN_FINISHED,
            data,
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )

    async def cancel(self) -> None:
        """取消在途 turn：session/cancel 通知（agent 应以 cancelled 收尾）。"""
        if self._closed:
            return
        await self._rpc.notify("session/cancel", {"sessionId": self.agent_session_id})

    def kill_child(self) -> None:
        """同步立即终止 agent 子进程（父死路径专用，无优雅窗口）。

        委托 transport（Process.kill 同步可用）；spawn 时的 PDEATHSIG 作内核级兜底。
        """
        self._rpc.transport.kill_child()

    async def close(self) -> None:
        """结束会话并终止 agent 子进程（每 turn 一进程，进程随 turn 退出）。"""
        if self._closed:
            return
        self._closed = True
        await self._rpc.close()

    # ---- 内部 ----

    def _normalize(
        self, normalizer: Normalizer, params: dict, turn: TurnContext
    ) -> list[BatonEvent]:
        """一条 session/update → 事件列表（经补丁改写钩子）。"""
        update = params.get("update")
        if not isinstance(update, dict):
            return []
        if self._patch is not None:
            rewritten = self._patch.rewrite_session_update(update)
            if rewritten is None:
                pass  # None = 原样保留
            elif isinstance(rewritten, list):
                events: list[BatonEvent] = []
                for item in rewritten:
                    if isinstance(item, dict):
                        events.extend(normalizer.handle_update(item, turn))
                return events
            elif isinstance(rewritten, dict):
                update = rewritten
        return normalizer.handle_update(update, turn)

    def _error_event(
        self, turn: TurnContext, code: str, message: str, recoverable: bool
    ) -> BatonEvent:
        return make_event(
            EVENT_ERROR,
            {"code": code, "message": message, "recoverable": recoverable},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )


def _prompt_summary(blocks: list[dict]) -> str:
    """首段文本截断（turn_started 的 prompt_summary）。"""
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text", "")).strip()
            if text:
                return text[:_SUMMARY_MAX]
    return ""
