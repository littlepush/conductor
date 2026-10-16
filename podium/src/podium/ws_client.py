"""客户端实时订阅通道 /ws/client（设计文档 §6.3 / §8.4）。

连接协议（连接建立即发 hello）：
- C→S subscribe {session_id | turn_id} → S→C sub_ack {sub_id, scope}（可多次订阅）；
- C→S unsubscribe {sub_id}（无需应答，停止推送即生效）；
- C→S ping → S→C pong；
- S→C 推送三类帧：event（baton envelope 原样）/ message（聚合闭合的完整消息）/
  turn（状态快照全量）；
- 协议错误 → error 帧（连接保持）；队列溢出 → error slow_consumer 帧后断开
  （§6.3 慢消费者自保，客户端重连走「订阅 + 历史」恢复）。

鉴权：auth 中间件对外策略已覆盖（Basic / Bearer / ?token= / 未配置放行）。
单帧上限 16 MiB（协议 §1，与 /ws/baton 对齐）。

断线补洞（第一阶段定案）：先订阅、再拉历史，客户端按 event_id 去重合并——
服务端不做补发游标。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging

from aiohttp import WSMsgType, web

from podium import __version__
from podium.appkeys import KEY_BUS
from podium.bus import Bus, Subscriber
from podium.ids import new_subscription_id

logger = logging.getLogger("podium.ws_client")

PROTOCOL_VERSION = 1
# 单帧上限（协议 §1）：与 /ws/baton 对齐，显式配置 16 MiB
WS_MAX_MSG_SIZE = 16 * 1024 * 1024
# 每订阅连接的有界队列上限（§6.3：1000 条）
SUBSCRIBE_QUEUE_MAX = 1000


def register_routes(app: web.Application) -> None:
    """挂 /ws/client 路由。"""
    app.router.add_get("/ws/client", ws_client_handler)


class ClientConnection(Subscriber):
    """一条客户端订阅连接：有界队列 + 出站泵 + 溢出断开。"""

    def __init__(self, ws: web.WebSocketResponse) -> None:
        super().__init__(maxsize=SUBSCRIBE_QUEUE_MAX, on_overflow=self._on_overflow)
        self.ws = ws
        self._pump_task: asyncio.Task | None = None
        self._overflowed = False

    def start(self) -> None:
        """启动出站泵：把队列帧顺序写到 WS。"""
        self._pump_task = asyncio.get_running_loop().create_task(self._pump())

    async def _pump(self) -> None:
        try:
            while True:
                frame = await self.queue.get()
                await self.ws.send_str(json.dumps(frame, ensure_ascii=False))
        except (ConnectionError, OSError):
            # 客户端先断开：泵安静退出（handler finally 统一收尾订阅与任务）
            pass

    def _on_overflow(self) -> None:
        """慢消费者自保（§6.3）：发 slow_consumer 错误帧后断开（只触发一次）。"""
        if self._overflowed:
            return
        self._overflowed = True
        logger.warning("ws_client 慢消费者：队列溢出，断开连接")

        async def _close() -> None:
            with_text = json.dumps(
                {
                    "frame": "error",
                    "code": "slow_consumer",
                    "message": "订阅队列溢出，请重连并拉取历史",
                }
            )
            with contextlib.suppress(ConnectionError):
                await self.ws.send_str(with_text)
            await self.ws.close(code=1013)  # try again later

        asyncio.get_running_loop().create_task(_close())


async def ws_client_handler(request: web.Request) -> web.WebSocketResponse:
    """/ws/client 入口：hello → 订阅生命周期 → 推送泵。"""
    bus: Bus = request.app[KEY_BUS]
    ws = web.WebSocketResponse(max_msg_size=WS_MAX_MSG_SIZE)
    await ws.prepare(request)
    connection = ClientConnection(ws)
    # 收循环先跑起来（泵在 hello 之后启动，避免与首帧竞争）
    hello = json.dumps({"frame": "hello", "version": __version__, "protocol": PROTOCOL_VERSION})
    await ws.send_str(hello)
    connection.start()

    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.ERROR):
                    break
                continue
            try:
                frame = json.loads(msg.data)
            except (json.JSONDecodeError, TypeError):
                frame = None
            if not isinstance(frame, dict) or not isinstance(frame.get("frame"), str):
                await _send_error(ws, "protocol_error", "帧缺少 frame 字段或不是 JSON 对象")
                continue
            action = frame["frame"]
            if action == "ping":
                await ws.send_str(json.dumps({"frame": "pong"}))
            elif action == "subscribe":
                await _handle_subscribe(bus, ws, connection, frame)
            elif action == "unsubscribe":
                bus.unsubscribe(str(frame.get("sub_id", "")))
            else:
                await _send_error(ws, "protocol_error", f"未知帧：{action}")
    finally:
        bus.unsubscribe_all(connection)
        if connection._pump_task is not None:  # noqa: SLF001 - 同模块内收尾
            connection._pump_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await connection._pump_task
    return ws


async def _handle_subscribe(
    bus: Bus, ws: web.WebSocketResponse, connection: ClientConnection, frame: dict
) -> None:
    """subscribe：session_id / turn_id 二选一 → 登记订阅 → sub_ack。"""
    session_id = frame.get("session_id")
    turn_id = frame.get("turn_id")
    if not isinstance(session_id, str) and not isinstance(turn_id, str):
        await _send_error(ws, "protocol_error", "subscribe 需要 session_id 或 turn_id")
        return
    sub_id = new_subscription_id()
    bus.subscribe(
        subscriber=connection,
        session_id=session_id if isinstance(session_id, str) else None,
        turn_id=turn_id if isinstance(turn_id, str) else None,
        sub_id=sub_id,
    )
    scope: dict = (
        {"session_id": session_id} if isinstance(session_id, str) else {"turn_id": turn_id}
    )
    await ws.send_str(json.dumps({"frame": "sub_ack", "sub_id": sub_id, "scope": scope}))


async def _send_error(ws: web.WebSocketResponse, code: str, message: str) -> None:
    await ws.send_str(json.dumps({"frame": "error", "code": code, "message": message}))
