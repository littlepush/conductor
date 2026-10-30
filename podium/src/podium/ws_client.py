"""The client real-time subscription channel /ws/client (design doc §6.3 / §8.4).

Connection protocol (hello is sent as soon as the connection is established):
- C→S subscribe {session_id | turn_id} -> S→C sub_ack {sub_id, scope} (multiple subscriptions allowed);
- C→S unsubscribe {sub_id} (no answer needed; takes effect when the pushes stop);
- C→S ping -> S→C pong;
- S→C pushes three kinds of frames: event (the baton envelope as-is) / message (the complete message of a closed aggregation) /
  turn (a full state snapshot);
- a protocol error -> an error frame (the connection stays open); a queue overflow -> an error slow_consumer frame, then the connection drops
  (§6.3 slow-consumer self-protection; the client recovers via "subscribe + history" after reconnecting).

Auth: covered by the auth middleware's public policy (Basic / Bearer / ?token= / allowed when unconfigured).
The per-frame cap is 16 MiB (protocol §1, aligned with /ws/baton).

Gap filling after a disconnect (phase-one decision): subscribe first, then pull history; the client deduplicates and merges by event_id — the server does not resend from a cursor.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging

from aiohttp import WSMsgType, web

from podium import __version__
from podium.appkeys import KEY_BUS, KEY_WS_CLIENTS
from podium.bus import Bus, Subscriber
from podium.ids import new_subscription_id

logger = logging.getLogger("podium.ws_client")

PROTOCOL_VERSION = 1
# The per-frame cap (protocol §1): aligned with /ws/baton, explicitly configured to 16 MiB
WS_MAX_MSG_SIZE = 16 * 1024 * 1024
# The bounded queue cap per subscription connection (§6.3: 1000 entries)
SUBSCRIBE_QUEUE_MAX = 1000
# The shutdown active-close parameters: code 1001 (Going Away) + a readable reason
SHUTDOWN_CLOSE_CODE = 1001
SHUTDOWN_CLOSE_REASON = "server shutting down"
# 单个连接的关闭调用上限 3 秒：慢客户端不读数据时，TCP 写缓冲可能把 close 帧堵住，不能拖住整轮关停
SHUTDOWN_CLOSE_TIMEOUT = 3.0


def register_routes(app: web.Application) -> None:
    """Mount the /ws/client route + 建关停登记表（活跃连接集合，close_all 靠它主动断开）。"""
    app[KEY_WS_CLIENTS] = set()
    app.router.add_get("/ws/client", ws_client_handler)


class ClientConnection(Subscriber):
    """One client subscription connection: a bounded queue + an outbound pump + overflow disconnect."""

    def __init__(self, ws: web.WebSocketResponse) -> None:
        super().__init__(maxsize=SUBSCRIBE_QUEUE_MAX, on_overflow=self._on_overflow)
        self.ws = ws
        self._pump_task: asyncio.Task | None = None
        self._overflowed = False

    def start(self) -> None:
        """Start the outbound pump: write the queue frames to the WS in order."""
        self._pump_task = asyncio.get_running_loop().create_task(self._pump())

    async def _pump(self) -> None:
        try:
            while True:
                frame = await self.queue.get()
                await self.ws.send_str(json.dumps(frame, ensure_ascii=False))
        except (ConnectionError, OSError):
            # The client dropped first: the pump exits quietly (the handler finally closes out the subscriptions and tasks uniformly)
            pass

    def _on_overflow(self) -> None:
        """Slow-consumer self-protection (§6.3): send a slow_consumer error frame, then disconnect (triggers only once)."""
        if self._overflowed:
            return
        self._overflowed = True
        logger.warning("ws_client slow consumer: queue overflow, dropping the connection")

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
    """The /ws/client entry: hello -> subscription lifecycle -> push pump."""
    bus: Bus = request.app[KEY_BUS]
    ws = web.WebSocketResponse(max_msg_size=WS_MAX_MSG_SIZE)
    await ws.prepare(request)
    connection = ClientConnection(ws)
    # 登记进关停登记表：ws.prepare() 成功后加入，finally 中移除
    connections: set[ClientConnection] = request.app[KEY_WS_CLIENTS]
    connections.add(connection)
    # Start the receive loop first (the pump starts after hello, avoiding racing the first frame)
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
        connections.discard(connection)
        bus.unsubscribe_all(connection)
        if connection._pump_task is not None:  # noqa: SLF001 - same-module close-out
            connection._pump_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await connection._pump_task
    return ws


async def _handle_subscribe(
    bus: Bus, ws: web.WebSocketResponse, connection: ClientConnection, frame: dict
) -> None:
    """subscribe: choose one of session_id / turn_id -> register the subscription -> sub_ack."""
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


async def close_all(app: web.Application) -> None:
    """关停时主动断开全部 /ws/client 连接（关闭码 1001 Going Away + 可读原因）。

    遍历前先对集合做快照：close 会让各 handler 的 finally 并发执行集合移除，
    直接遍历集合会触发"遍历中被修改"的 RuntimeError。每个关闭调用单独限 3 秒
    （防单个慢客户端的 TCP 写缓冲阻塞整轮关闭），全部并发执行；异常只计数记日志，
    不向上抛（on_shutdown 要求单步失败不阻塞后续步骤）。
    """
    connections: set[ClientConnection] = app[KEY_WS_CLIENTS]
    snapshot = list(connections)
    if not snapshot:
        return

    async def _close_one(connection: ClientConnection) -> None:
        async with asyncio.timeout(SHUTDOWN_CLOSE_TIMEOUT):
            await connection.ws.close(
                code=SHUTDOWN_CLOSE_CODE, message=SHUTDOWN_CLOSE_REASON.encode("utf-8")
            )

    results = await asyncio.gather(*(_close_one(c) for c in snapshot), return_exceptions=True)
    failures = [r for r in results if isinstance(r, BaseException)]
    for failure in failures:
        logger.warning("ws_client shutdown close of one connection failed: %r", failure)
    logger.info(
        "ws_client shutdown close: %s connection(s) closed, %s failure(s)",
        len(snapshot) - len(failures),
        len(failures),
    )
