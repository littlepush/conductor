"""The client real-time subscription channel /ws/client (design doc §6.3 / §8.4).

Connection protocol (hello is sent as soon as the connection is established):
- C→S subscribe {session_id | turn_id | scope:"server"} -> S→C sub_ack {sub_id, scope}
  (multiple subscriptions allowed; the server scope carries the list-change
  notification frames sessions_changed / opened_sessions_changed, api.md §7);
- C→S unsubscribe {sub_id} (no answer needed; takes effect when the pushes stop);
- C→S ping -> S→C pong;
- S→C pushes: event (the baton envelope as-is) / message (the complete message of a closed aggregation) /
  turn (a full state snapshot) / queue / session_title (session scope), plus
  server-scope notification frames for connections subscribed with scope:"server";
- a protocol error -> an error frame (the connection stays open); a queue overflow -> an error slow_consumer frame, then the connection drops
  (§6.3 slow-consumer self-protection; the client recovers via "subscribe + history" after reconnecting).

Auth: covered by the auth middleware's public policy (Basic / Bearer / ?token= / allowed when unconfigured).
The per-frame cap is 16 MiB (protocol §1, aligned with /ws/baton).

Gap filling after a disconnect (phase-one decision): subscribe first, then pull history; the client deduplicates and merges by event_id — the server does not resend from a cursor. Server-scope notification frames are not replayed either: a reconnecting client refetches the session list and the opened list once after reconnecting.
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
from podium.ws_shutdown import WS_CLOSE_CODE, WS_CLOSE_REASON, WS_CLOSE_TIMEOUT_SECONDS

logger = logging.getLogger("podium.ws_client")

PROTOCOL_VERSION = 1
# The per-frame cap (protocol §1): aligned with /ws/baton, explicitly configured to 16 MiB
WS_MAX_MSG_SIZE = 16 * 1024 * 1024
# The bounded queue cap per subscription connection (§6.3: 1000 entries)
SUBSCRIBE_QUEUE_MAX = 1000


def register_routes(app: web.Application) -> None:
    """Mount the /ws/client route and create the shutdown registry (the set of active
    connections that close_all closes)."""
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
                    "message": "subscription queue overflow; reconnect and fetch the history",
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
    # Register in the shutdown registry: added once ws.prepare() succeeds, removed in the finally below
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
                await _send_error(
                    ws, "protocol_error", "message is not a JSON object or lacks the frame field"
                )
                continue
            action = frame["frame"]
            if action == "ping":
                await ws.send_str(json.dumps({"frame": "pong"}))
            elif action == "subscribe":
                await _handle_subscribe(bus, ws, connection, frame)
            elif action == "unsubscribe":
                bus.unsubscribe(str(frame.get("sub_id", "")))
            else:
                await _send_error(ws, "protocol_error", f"unknown frame: {action}")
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
    """subscribe: server / session_id / turn_id 三选一 -> register the subscription -> sub_ack."""
    scope_field = frame.get("scope")
    if scope_field is not None:
        # 服务器作用域（api.md §7）：{"scope": "server"}；scope 只支持 "server"，
        # 且不得与 session_id / turn_id 同给。旧版客户端不带 scope 字段，走下方
        # 既有分支，行为不变。
        if (
            scope_field != "server"
            or isinstance(frame.get("session_id"), str)
            or isinstance(frame.get("turn_id"), str)
        ):
            await _send_error(
                ws,
                "protocol_error",
                'subscribe scope only supports "server" and must not be combined with session_id / turn_id',
            )
            return
        sub_id = new_subscription_id()
        bus.subscribe(subscriber=connection, server=True, sub_id=sub_id)
        await ws.send_str(
            json.dumps({"frame": "sub_ack", "sub_id": sub_id, "scope": {"server": True}})
        )
        return
    session_id = frame.get("session_id")
    turn_id = frame.get("turn_id")
    if not isinstance(session_id, str) and not isinstance(turn_id, str):
        await _send_error(ws, "protocol_error", "subscribe requires session_id or turn_id")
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
    """Actively close every /ws/client connection at shutdown (code 1001 Going Away + a readable reason).

    Snapshot the set before iterating: the close makes each handler's finally remove its
    entry concurrently, and iterating the set while it shrinks would raise "Set changed
    size during iteration". Each close is capped at WS_CLOSE_TIMEOUT_SECONDS on its own
    (a slow client's TCP write buffer can block the close frame and must not stall the
    whole round), and all closes run concurrently. Exceptions are only counted and
    logged, never raised (on_shutdown requires one failing step not to block the rest).
    """
    connections: set[ClientConnection] = app[KEY_WS_CLIENTS]
    snapshot = list(connections)
    if not snapshot:
        return

    async def _close_one(connection: ClientConnection) -> None:
        async with asyncio.timeout(WS_CLOSE_TIMEOUT_SECONDS):
            await connection.ws.close(code=WS_CLOSE_CODE, message=WS_CLOSE_REASON.encode("utf-8"))

    results = await asyncio.gather(*(_close_one(c) for c in snapshot), return_exceptions=True)
    failures = [r for r in results if isinstance(r, BaseException)]
    for failure in failures:
        logger.warning("ws_client shutdown close of one connection failed: %r", failure)
    logger.info(
        "ws_client shutdown close: %s connection(s) closed, %s failure(s)",
        len(snapshot) - len(failures),
        len(failures),
    )
