"""zcode 模式的 Provider 与 AgentSession 实现。

一次 open_session 的完整序列：
spawn（启动链路解析出的 argv + 环境变量）→ 无握手（zcode 没有 initialize）→
binding 为空走 session/create（mode 取 --agent 或 yolo）、命中 binding 走
session/resume → session/subscribe 订阅事件流（事件只经订阅推送，这一步
不做完就发 prompt 会收不到任何事件）→ --agent 补发 session/setMode、
--thought-level 补发 session/setThoughtLevel（失败降级不阻断）。

prompt() 与 ACP 的最大结构差异：session/send 的应答只有 accepted（当次接受
确认），turn 结果完全靠事件流的 turn.completed / turn.failed 判终。
事件经 providers/zcode/events.py 翻译成 ACP 形态 update 字典后，交给既有
acp/normalizer 归一化——消息分段、工具行为判定、targets 绝对化零重复实现。

失败路径：agent 崩溃 / 协议错误 → error 事件 + 合成 turn_finished(error)，
server 的 turn 状态机不悬空；session/send 被拒（busy 等 RpcError）同样走
error 收尾。
"""

from __future__ import annotations

import asyncio
import time

from baton.catalog import ProviderEntry, StartupCheckError, fidelity_of
from baton.events import (
    EVENT_ERROR,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    BatonEvent,
    make_event,
)
from baton.providers.acp.normalizer import Normalizer
from baton.providers.acp.rpc import RpcConnection, RpcError
from baton.providers.acp.session import new_baton_instance
from baton.providers.acp.transport import AgentTransport
from baton.providers.base import Binding, TurnContext
from baton.providers.zcode.events import TurnOutcome, ZcodeEventTranslator
from baton.providers.zcode.modes import DEFAULT_MODE, MODE_VOCABULARY
from baton.providers.zcode.resolve import ZcodeLaunch, resolve_launch

# prompt 摘要截断长度（turn_started 的 prompt_summary）
_SUMMARY_MAX = 50

_STOP_ERROR = "error"


class ZcodeAgentInfo:
    """zcode 无 initialize 握手，能力摘要由适配层按已知事实给出。"""

    agent_name = "zcode"
    agent_version: str | None = None

    def capability_summary(self) -> str:
        """probe / session_started 用的人类可读能力摘要。"""
        return f"send, resume, setMode({'/'.join(MODE_VOCABULARY)}), setThoughtLevel"


class ZcodeProvider:
    """zcode 模式 provider：每 turn 一个 app-server 子进程（决策 6）。"""

    def __init__(self, entry: ProviderEntry) -> None:
        self._entry = entry
        self.name = entry.name
        self.mode = entry.mode
        # 启动链路解析器（实例属性：测试注入假后端时替换，生产用模块实现）
        self._resolve = resolve_launch

    async def start(self) -> None:
        """启动自检：完整启动链路解析（入口 / node / provider 表）。不 spawn 进程。"""
        self._resolve()

    async def open_session(
        self,
        workdir: str,
        binding: Binding | None,
        agent: str | None = None,
        thought_level: str | None = None,
    ) -> ZcodeSession:
        """spawn → create / resume → subscribe → setMode / setThoughtLevel。"""
        launch = self._resolve()
        transport = AgentTransport(
            command=launch.argv[0],
            args=launch.argv[1:],
            cwd=workdir,
            env=launch.env or None,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
        )
        rpc = RpcConnection(
            transport=transport,
            notification_handler=lambda method, params: _on_notification(rpc, method, params),
            # zcode 的 interaction/* 反向请求（授权 / 提问）不设 handler：
            # 自动回方法不存在，agent 走失败路径，baton 不悬挂（yolo 模式下
            # 不应出现授权请求）。
            server_request_handler=None,
            omit_jsonrpc=True,
        )
        await rpc.start()
        session = ZcodeSession(entry=self._entry, rpc=rpc, workdir=workdir)
        try:
            await session._establish(launch, binding)  # noqa: SLF001 - 同模块内构建
            if agent and session.resumed != "new":
                # mode 在 create 时已带上；resume 场景补切（对齐评审决策 11：
                # 必须在 session_started 上报之前完成）
                await session.apply_mode(agent)
            if thought_level:
                await session.apply_thought_level(thought_level)
        except BaseException:
            await session.close()  # 建会话失败不留 agent 孤儿进程
            raise
        return session

    async def stop(self) -> None:
        """provider 级资源回收：无。"""


def _on_notification(rpc: RpcConnection, method: str, params: dict) -> None:
    """通知分发：session/event 进会话队列；其余记排障尾巴即弃。"""
    session: ZcodeSession | None = getattr(rpc, "_baton_session", None)
    if session is not None:
        session.feed_notification(method, params)
    elif method != "session/event":
        rpc.transport.stderr_tail.append(f"[baton:notification] {method}")


class ZcodeSession:
    """一次 zcode 会话：执行 turn、产出归一化事件流。"""

    def __init__(self, entry: ProviderEntry, rpc: RpcConnection, workdir: str) -> None:
        self._entry = entry
        self._rpc = rpc
        self._workdir = workdir
        self._queue: asyncio.Queue = asyncio.Queue()
        self._closed = False
        self._baton_instance = new_baton_instance()
        self.agent_session_id = ""
        self.resumed = "new"
        self._create_result: dict = {}
        # thought_level 降级原因（设计 D4）：None = 未尝试或已生效
        self.thought_level_apply_error: str | None = None
        self._agent_info = ZcodeAgentInfo()
        rpc._baton_session = self  # noqa: SLF001 - 通知回路的反向接线

    # ---- 通知入口（rpc 回调） ----

    def feed_notification(self, method: str, params: dict) -> None:
        """通知进队；prompt 循环里按 method 分流处理。"""
        self._queue.put_nowait((method, params))

    # ---- 会话建立 ----

    async def _establish(self, launch: ZcodeLaunch, binding: Binding | None) -> None:
        """create（无 binding）/ resume（命中 binding）+ 事件流订阅。"""
        workspace = {"workspacePath": self._workdir, "workspaceKey": self._workdir}
        if binding is None or not binding.agent_session_id:
            result = await self._rpc.request(
                "session/create",
                {"workspace": workspace, "mode": DEFAULT_MODE},
            )
            session_info = result.get("session")
            self.agent_session_id = str(
                session_info.get("sessionId", "") if isinstance(session_info, dict) else ""
            )
            self.resumed = "new"
            self._create_result = result
        else:
            self.agent_session_id = binding.agent_session_id
            await self._rpc.request(
                "session/resume", {"sessionId": self.agent_session_id, "workspace": workspace}
            )
            self.resumed = "resume"
            # resume 应答与 create 同构（带 settings），供 thought_level 值域校验
            result = await self._rpc.request("session/read", {"sessionId": self.agent_session_id})
            self._create_result = result

        # 事件只经订阅流推送：订阅完成前不发 prompt（否则收不到任何事件）。
        # afterSeq 刻意省略——显式传值会让后端物化错过的重放窗口（全量事件
        # 日志），首次订阅不需要它。
        await self._rpc.request(
            "session/subscribe",
            {
                "sessionId": self.agent_session_id,
                "deliveryKind": "desktop-continuous",
                "includeSnapshot": False,
            },
        )

    async def apply_mode(self, agent: str) -> None:
        """切换执行模式（--agent，评审决策 11：在 session_started 上报前调用）。

        词表是固定五个值（协议不报可用列表）；未知值仍照发让后端裁决，
        后端拒绝 → StartupCheckError（启动自检失败，退出码 2）。
        """
        try:
            await self._rpc.request(
                "session/setMode", {"sessionId": self.agent_session_id, "mode": agent}
            )
        except RpcError as exc:
            known = ", ".join(MODE_VOCABULARY)
            raise StartupCheckError(
                f"agent 未被接受：{agent}（zcode 词表：{known}；后端拒绝原因：{exc}）"
            ) from exc

    async def apply_thought_level(self, thought_level: str) -> None:
        """设置推理力度档位（设计 D1 / D4 / D5；在 session_started 上报前调用）。

        值域校验用 create / read 应答的 settings.model.available（当前模型条目
        的 reasoning.levels）。降级不抛异常（与 --agent 刻意不对称）：
        ① 应答里没有可用模型；② 值不在该模型档位列表；③ 后端拒绝设置。
        三种情形都把结构化原因写入 self.thought_level_apply_error 后返回，
        turn 继续执行；传输层死亡（ConnectionError）不在捕获范围，仍向上抛。
        """
        values = self._thought_level_values()
        if values is not None and thought_level not in values:
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: 档位 {thought_level} 不在可用值域中"
                f"（可用：{', '.join(values)}）"
            )
            return
        try:
            await self._rpc.request(
                "session/setThoughtLevel",
                {"sessionId": self.agent_session_id, "thoughtLevel": thought_level},
            )
        except RpcError as exc:
            suffix = f"（可用：{', '.join(values)}）" if values is not None else ""
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: 后端拒绝设置（{exc}）{suffix}"
            )

    def _thought_level_values(self) -> list[str] | None:
        """当前模型的档位值域；应答缺模型信息时返回 None（跳过预检，直接下发）。"""
        settings = self._create_result.get("settings")
        if not isinstance(settings, dict):
            return None
        model = settings.get("model")
        if not isinstance(model, dict):
            return None
        current = model.get("current")
        if not isinstance(current, dict):
            return None
        provider_id = current.get("providerId")
        model_id = current.get("modelId")
        available = model.get("available")
        if not isinstance(available, list):
            return None
        for item in available:
            if not isinstance(item, dict):
                continue
            ref = item.get("ref")
            if not isinstance(ref, dict):
                continue
            if ref.get("providerId") != provider_id or ref.get("modelId") != model_id:
                continue
            reasoning = item.get("reasoning")
            if not isinstance(reasoning, dict):
                return None
            levels = reasoning.get("levels")
            if not isinstance(levels, list):
                return None
            return [
                str(level.get("value"))
                for level in levels
                if isinstance(level, dict) and level.get("value") is not None
            ]
        return None

    # ---- 属性 ----

    @property
    def fidelity(self) -> str:
        """保真度静态标定：catalog missing 非空即 partial（标定逻辑归 catalog）。"""
        return fidelity_of(self._entry)

    @property
    def agent_info(self) -> ZcodeAgentInfo:
        return self._agent_info

    @property
    def baton_instance(self) -> str:
        return self._baton_instance

    # ---- turn 执行 ----

    async def prompt(self, turn: TurnContext, blocks: list[dict]):
        """执行一个 turn，产出归一化事件流。

        事件顺序：turn_started → message_chunk / tool_call / usage… → turn_finished。
        终态判据是事件流的 turn.completed / turn.failed（session/send 应答只是
        接受确认）；agent 崩溃或 send 被拒时：error + 合成 turn_finished(error)。
        """
        normalizer = Normalizer(
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
            workdir=self._workdir,
        )
        content, dropped = _content_from_blocks(blocks)
        for block_type in dropped:
            self._rpc.transport.stderr_tail.append(
                f"[baton:dropped-block] zcode 暂不支持 {block_type} 块，已跳过"
            )
        yield make_event(
            EVENT_TURN_STARTED,
            {
                "prompt_summary": content[:_SUMMARY_MAX],
                "block_count": len(blocks),
            },
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )

        translator = ZcodeEventTranslator()
        started = time.monotonic()
        stop_reason: str | None = None
        failure: Exception | None = None
        turn_usage: dict | None = None
        terminal: TurnOutcome | None = None
        send_task = asyncio.create_task(
            self._rpc.request(
                "session/send", {"sessionId": self.agent_session_id, "content": content}
            )
        )
        try:
            while True:
                # 单一取帧路径：队列有帧取帧（不等待），空则等一小会儿；
                # 取到的帧必须处理——丢弃会让事件流缺帧
                if self._queue.empty():
                    # 退出判据：终态事件 + 接受确认已完成；或连接已断
                    # （zcode 的 send 应答只是接受确认，可能早于终态很久返回，
                    # 进程死后终态永远不会来，必须按连接丢失收尾而不是空等）
                    if terminal is not None and (send_task.done() or self._rpc.closed):
                        break
                    if send_task.done():
                        try:
                            send_task.result()
                        except (RpcError, ConnectionError) as exc:
                            failure = exc
                            break
                    if self._rpc.closed:
                        failure = ConnectionError("agent 连接已断开，未收到 turn 终态事件")
                        break
                    try:
                        frame = await asyncio.wait_for(self._queue.get(), timeout=0.05)
                    except TimeoutError:
                        continue
                else:
                    frame = self._queue.get_nowait()
                method, params = frame
                if method != "session/event":
                    continue
                outcome = translator.handle(params)
                for update in outcome.updates:
                    for event in normalizer.handle_update(update, turn):
                        yield event
                if outcome.turn is not None and outcome.turn.done:
                    terminal = outcome.turn
        finally:
            # 消费方提前退出时，不让在途请求悬挂
            if not send_task.done():
                send_task.cancel()

        duration_ms = int((time.monotonic() - started) * 1000)
        normalizer.end_turn()

        if terminal is not None:
            stop_reason = terminal.stop_reason or _STOP_ERROR
            turn_usage = terminal.usage
            if terminal.failed:
                yield self._error_event(
                    turn,
                    code="agent_turn_failed",
                    message=terminal.error_message or "zcode turn 失败",
                    recoverable=False,
                )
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
            "usage": turn_usage,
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
        """取消在途 turn：session/stop 通知（后端应以 cancelled 收尾本 turn）。"""
        if self._closed:
            return
        await self._rpc.notify("session/stop", {"sessionId": self.agent_session_id})

    def kill_child(self) -> None:
        """同步立即终止 agent 子进程（父死路径专用，无优雅窗口）。

        委托 transport（Process.kill 同步可用）；spawn 时的 PDEATHSIG 作内核级
        异常保护。
        """
        self._rpc.transport.kill_child()

    async def close(self) -> None:
        """结束会话并终止 agent 子进程（每 turn 一进程，进程随 turn 退出）。"""
        if self._closed:
            return
        self._closed = True
        await self._rpc.close()

    # ---- 内部 ----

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


def _content_from_blocks(blocks: list[dict]) -> tuple[str, list[str]]:
    """prompt 块 → 纯文本 content（zcode 的 session/send 只收字符串）。

    text 块按顺序以空行拼接；其余块类型（image / resource_link 等）本阶段
    不支持，返回类型名列表供调用方记排障尾巴（对应 catalog missing 的
    image_prompt）。
    """
    parts: list[str] = []
    dropped: list[str] = []
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text", ""))
            if text.strip():
                parts.append(text)
        else:
            dropped.append(str(block.get("type")) if isinstance(block, dict) else "非字典块")
    return "\n\n".join(parts), dropped
