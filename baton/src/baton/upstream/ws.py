"""WebSocket 通道：attach / 命令分发 / 事件发送 / 断线重连（设计文档 §2.4 / §2.11）。

通道形态：turn 级 WS 长连接，进程生命周期 = 连接生命周期。attach 声明本进程
归属的 chat session 与 provider（重连携带同一 baton_instance，server 据此把新
连接映射回原 turn）；传输层鉴权（协议 v1「传输层鉴权」节）：握手以
`Authorization: Bearer $BATON_AUTH_TOKEN` 出示 spawn 注入的 turn 级令牌，
握手 HTTP 403 视为终态（不重试，退出码 3，与 attach 被拒同语义）。

断线重连：事件先入 EventBuffer 暂存；发送失败触发重连（指数退避 1s 起、倍增、
上限 60s、加抖动）；重连成功 → 重新 attach → 按 attach_ack 携带的确认位置
（last_event_id，server 已持久化的最大 event_id）先释放已确认的暂存帧，再把
剩余帧整体重发（先于新事件，单出口顺序发送，server 按 event_id 去重）。老
server 的 attach_ack 不带确认位置时退回整体重发（行为与旧版一致）。

确认应答：连接存活期间，server 周期性下发 ack 命令（携带已持久化的最大
event_id），通道收到后即释放对应暂存帧——正常流动时暂存量始终很小，长 turn
不会触及暂存上限。

关闭：turn_finished 后走 close 握手保证发送缓冲送达；握手超时直接退出不重试
（对账兜底）。

attach 被拒（协议版本不匹配 / session 不存在 / 握手 403）→ 抛 AttachRejected
（终态，退出码 3）。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
from collections.abc import Callable

from websockets.asyncio.client import connect
from websockets.asyncio.connection import Connection
from websockets.exceptions import ConnectionClosed, InvalidStatus

from baton import __version__
from baton.events import PROTOCOL_VERSION
from baton.upstream.buffer import BufferOverflow, EventBuffer

logger = logging.getLogger("baton.ws")

# 重连退避（§2.11：1s 起、倍增、上限 60s、加抖动；测试可调小）
BASE_BACKOFF = 1.0
MAX_BACKOFF = 60.0
# attach 应答等待（§2.4：应答为 command: attach_ack）
ACK_TIMEOUT = 10.0
# 优雅关闭等待上限；测试可改为更短的值。
CLOSE_TIMEOUT = 5.0
# WS 单帧上限（§2.4：默认 16 MiB，纯防御性约束）
WS_MAX_SIZE = 16 * 1024 * 1024
# attach 被拒的 WS 关闭码（policy violation：版本不匹配 / session 不存在）
REJECT_CLOSE_CODE = 1008
# 握手被拒的 HTTP 状态码（传输层鉴权失败：server 对 /ws/baton 的令牌校验不过）
HANDSHAKE_REJECT_STATUS = 403


class AttachRejected(Exception):
    """attach 被拒：终态，进程以退出码 3 结束。"""


def ws_endpoint(server_url: str) -> str:
    """由 server 地址推导 WS 端点：http(s) → ws(s)，路径固定 /ws/baton。"""
    base = server_url.rstrip("/")
    if base.startswith("wss://"):
        return base + "/ws/baton"
    if base.startswith("ws://"):
        return base + "/ws/baton"
    if base.startswith("https://"):
        return "wss://" + base[len("https://") :] + "/ws/baton"
    if base.startswith("http://"):
        return "ws://" + base[len("http://") :] + "/ws/baton"
    return "ws://" + base + "/ws/baton"


class WsChannel:
    """baton ↔ server 的单条 turn 级 WS 连接（含重连）。"""

    def __init__(
        self,
        server_url: str,
        *,
        session_id: str,
        provider: str,
        baton_instance: str,
        buffer: EventBuffer,
        on_command: Callable[[dict], None] | None = None,
        auth_token: str | None = None,
    ) -> None:
        self._endpoint = ws_endpoint(server_url)
        self._session_id = session_id
        self._provider = provider
        self._baton_instance = baton_instance
        self._buffer = buffer
        self.on_command = on_command
        self._auth_token = auth_token
        self.attach_ack: dict | None = None

        self._ws: Connection | None = None
        self._connected = False
        self._closed = False
        self._recv_task: asyncio.Task | None = None
        self._reconnect_lock = asyncio.Lock()
        self._ack_event = asyncio.Event()
        self._down_event = asyncio.Event()
        self._close_code: int | None = None
        # attach 被拒是终态：不再重连（避免反复打扰已被拒绝的 server）
        self._attach_rejected = False
        # 主动重连的任务（连接断了就重连，不等下一次发送）
        self._reconnect_tasks: set[asyncio.Task] = set()

    # ---- 连接与握手 ----

    def _attach_frame(self) -> dict:
        return {
            "frame": "attach",
            "protocol": PROTOCOL_VERSION,
            "baton_instance": self._baton_instance,
            "baton_version": __version__,
            "session_id": self._session_id,
            "provider": self._provider,
        }

    async def connect_and_attach(self) -> dict:
        """建立连接并完成 attach 握手，返回 attach_ack 帧。

        重试由退避循环承担；attach 被拒抛 AttachRejected（终态）。
        """
        await self._ensure_connected()
        assert self.attach_ack is not None
        return self.attach_ack

    def _handshake_headers(self) -> dict[str, str] | None:
        """握手附加头：有令牌时以 `Authorization: Bearer` 出示（协议「传输层鉴权」）。"""
        if not self._auth_token:
            return None
        return {"Authorization": f"Bearer {self._auth_token}"}

    async def _ensure_connected(self) -> None:
        """重连循环：指数退避，无限重试。

        「长时间连不上」不设独立放弃路径（设计 §2.11 的无 watchdog 推论）：
        - 事件持续进暂存，溢出（BufferOverflow）即放弃 turn（退出码 4）；
        - server（父进程）死亡后由父进程死亡检测收尾（P5 加固交付）。
        后来者请勿把这当漏实现补「最大重试次数」。

        例外：握手 HTTP 403（传输层鉴权失败）是终态，不重试（退出码 3）。
        """
        async with self._reconnect_lock:
            if self._connected:
                return
            delay = BASE_BACKOFF
            while True:
                if self._closed:
                    raise ConnectionError("channel is closed, no more reconnects")
                await self._teardown_connection()
                try:
                    self._ws = await connect(
                        self._endpoint,
                        max_size=WS_MAX_SIZE,
                        additional_headers=self._handshake_headers(),
                    )
                    await self._ws.send(json.dumps(self._attach_frame(), ensure_ascii=False))
                    self._ack_event.clear()
                    self._down_event.clear()
                    self._close_code = None
                    self._recv_task = asyncio.get_running_loop().create_task(self._recv_loop())
                    await self._wait_ack()
                    # attach_ack 携带确认位置时先释放已确认的帧，重发只剩缺口
                    # （最小重叠补发）；不带该键（老 server）时等同整体重发
                    self._release_acked(self.attach_ack or {})
                    await self._resend_buffered()
                    self._connected = True
                    return
                except AttachRejected:
                    self._attach_rejected = True
                    raise
                except InvalidStatus as exc:
                    status = exc.response.status_code
                    if status == HANDSHAKE_REJECT_STATUS:
                        # 传输层鉴权失败：终态，不重试（与 attach 被拒同语义）
                        self._attach_rejected = True
                        raise AttachRejected(
                            f"handshake rejected (HTTP {status}: token missing or invalid)"
                        ) from exc
                    delay = await self._backoff_sleep(delay)
                except (TimeoutError, ConnectionClosed, OSError) as exc:
                    if isinstance(exc, asyncio.TimeoutError) and self._close_code is not None:
                        # 应答未到但连接被服务端按策略关闭：终态拒绝
                        raise AttachRejected(
                            f"attach rejected (close code={self._close_code})"
                        ) from exc
                    delay = await self._backoff_sleep(delay)

    async def _wait_ack(self) -> None:
        """等 attach_ack；连接被拒（1008）即刻识别，不等满超时。"""
        ack_wait = asyncio.create_task(self._ack_event.wait())
        down_wait = asyncio.create_task(self._down_event.wait())
        done, pending = await asyncio.wait(
            {ack_wait, down_wait}, timeout=ACK_TIMEOUT, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        if self._ack_event.is_set():
            return
        if self._close_code == REJECT_CLOSE_CODE:
            raise AttachRejected(f"attach rejected (close code={self._close_code})")
        if self._down_event.is_set():
            raise ConnectionError(
                f"connection dropped during attach (close code={self._close_code})"
            )
        raise TimeoutError("attach ack timed out")

    async def _backoff_sleep(self, delay: float) -> float:
        """指数退避 + 抖动，返回下一次的延迟。"""
        jitter = random.uniform(0, delay * 0.2)
        await asyncio.sleep(delay + jitter)
        return min(delay * 2, MAX_BACKOFF)

    async def _resend_buffered(self) -> None:
        """把暂存事件整体重发（server 按 event_id 去重；重发先于新事件）。"""
        for frame in self._buffer.snapshot():
            await self._ws.send(json.dumps(frame, ensure_ascii=False))

    # ---- 收发 ----

    def _release_acked(self, frame: dict) -> None:
        """按 server 的确认位置释放暂存帧（ack 命令与 attach_ack 共用）。

        frame 缺 last_event_id（老 server 或首连无历史）时不动作，保持整体重发
        的旧语义。
        """
        last_event_id = frame.get("last_event_id")
        if isinstance(last_event_id, str) and last_event_id:
            self._buffer.drop_through(last_event_id)

    async def send_event_frame(self, frame: dict) -> None:
        """发送一帧事件：先入暂存，再上行；发送失败触发重连并重发暂存剩余帧。

        server 的确认长期不到导致暂存超上限时抛 BufferOverflow（调用方放弃本 turn）。
        """
        if not self._buffer.append(frame):
            raise BufferOverflow(f"event buffer over the limit ({len(self._buffer)})")
        if not self._connected:
            await self._ensure_connected()
        try:
            await self._ws.send(json.dumps(frame, ensure_ascii=False))
        except (ConnectionClosed, OSError, AttributeError):
            self._connected = False
            await self._ensure_connected()  # 重连后整体重发暂存（含本帧）

    async def send_raw(self, frame: dict) -> None:
        """不经暂存直发一帧（放弃路径的尽力上报；失败不重试，对账兜底）。"""
        if not self._connected:
            return
        with contextlib.suppress(ConnectionClosed, OSError, AttributeError):
            await self._ws.send(json.dumps(frame, ensure_ascii=False))

    async def _recv_loop(self) -> None:
        """收循环：命令帧分发（attach_ack 特殊处理），其余忽略。"""
        assert self._ws is not None
        try:
            async for raw in self._ws:
                try:
                    message = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    logger.warning("received a WS message that is not JSON / not a dict, ignored")
                    continue
                if not isinstance(message, dict) or message.get("frame") != "command":
                    continue
                if message.get("cmd") == "attach_ack":
                    self.attach_ack = message
                    self._ack_event.set()
                    continue
                if message.get("cmd") == "ack":
                    # server 的确认应答：释放已确认的暂存帧（通道自持，不经命令回调）
                    self._release_acked(message)
                    continue
                if self.on_command is not None:
                    self.on_command(message)
        except asyncio.CancelledError:
            raise
        except ConnectionClosed as exc:
            self._close_code = exc.rcvd.code if exc.rcvd is not None else None
            logger.info("WS closed (close code=%s)", self._close_code)
        finally:
            self._down_event.set()
            self._connected = False
            self._schedule_reconnect()

    # ---- 主动重连 ----

    def _schedule_reconnect(self) -> None:
        """连接断了就主动重连，不等下一次发送。

        挂起中的人工请求必需这个行为：agent 在等答复，baton 这时没有新事件可发，
        若等下一次发送才重连，server 就永远收不到那条 human_request 事件，
        决定也就下不来。
        """
        if self._closed or self._attach_rejected:
            return
        if self._reconnect_lock.locked():
            # 已经在重连流程里（重连会把暂存整体重发，不必再起一个）
            return
        task = asyncio.get_running_loop().create_task(self._reconnect_after_drop())
        self._reconnect_tasks.add(task)
        task.add_done_callback(self._reconnect_tasks.discard)

    async def _reconnect_after_drop(self) -> None:
        """主动重连：连上后把暂存事件整体重发（与发送时触发重连同一条路径）。"""
        try:
            await self._ensure_connected()
        except (ConnectionError, AttachRejected, TimeoutError):
            # 通道已关闭、attach 被拒或握手超时：不再重试（终态由调用方处理）
            return

    # ---- 关闭 ----

    async def close(self) -> None:
        """优雅关闭：close 握手保证发送缓冲送达；超时直接放弃不重试（§2.11）。"""
        self._closed = True
        self._connected = False
        for task in list(self._reconnect_tasks):
            task.cancel()
        self._reconnect_tasks.clear()
        if self._recv_task is not None:
            self._recv_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._recv_task
            self._recv_task = None
        ws = self._ws
        if ws is None:
            return
        try:
            await asyncio.wait_for(ws.close(), timeout=CLOSE_TIMEOUT)
        except (TimeoutError, OSError, ConnectionClosed):
            transport = getattr(ws, "transport", None)
            if transport is not None:
                transport.abort()
        self._buffer.clear()

    async def _teardown_connection(self) -> None:
        """静默拆掉旧连接（重连前调用）。"""
        if self._recv_task is not None:
            self._recv_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._recv_task
            self._recv_task = None
        if self._ws is not None:
            with contextlib.suppress(OSError, ConnectionClosed):
                await self._ws.close()
            self._ws = None
        self._connected = False
