"""Ws module."""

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


BASE_BACKOFF = 1.0
MAX_BACKOFF = 60.0

ACK_TIMEOUT = 10.0

CLOSE_TIMEOUT = 5.0

WS_MAX_SIZE = 16 * 1024 * 1024

REJECT_CLOSE_CODE = 1008

HANDSHAKE_REJECT_STATUS = 403


class AttachRejected(Exception):
    """Attach Rejected."""


def ws_endpoint(server_url: str) -> str:
    """Ws endpoint."""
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
    """Ws Channel."""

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

        self._attach_rejected = False

        self._reconnect_tasks: set[asyncio.Task] = set()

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
        """Connect and attach."""
        await self._ensure_connected()
        assert self.attach_ack is not None
        return self.attach_ack

    def _handshake_headers(self) -> dict[str, str] | None:
        """Handshake headers."""
        if not self._auth_token:
            return None
        return {"Authorization": f"Bearer {self._auth_token}"}

    async def _ensure_connected(self) -> None:
        """Ensure connected."""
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
                        self._attach_rejected = True
                        raise AttachRejected(
                            f"handshake rejected (HTTP {status}: token missing or invalid)"
                        ) from exc
                    delay = await self._backoff_sleep(delay)
                except (TimeoutError, ConnectionClosed, OSError) as exc:
                    if isinstance(exc, asyncio.TimeoutError) and self._close_code is not None:
                        raise AttachRejected(
                            f"attach rejected (close code={self._close_code})"
                        ) from exc
                    delay = await self._backoff_sleep(delay)

    async def _wait_ack(self) -> None:
        """Wait ack."""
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
        """Backoff sleep."""
        jitter = random.uniform(0, delay * 0.2)
        await asyncio.sleep(delay + jitter)
        return min(delay * 2, MAX_BACKOFF)

    async def _resend_buffered(self) -> None:
        """Resend buffered."""
        for frame in self._buffer.snapshot():
            await self._ws.send(json.dumps(frame, ensure_ascii=False))

    def _release_acked(self, frame: dict) -> None:
        """Release acked."""
        last_event_id = frame.get("last_event_id")
        if isinstance(last_event_id, str) and last_event_id:
            self._buffer.drop_through(last_event_id)

    async def send_event_frame(self, frame: dict) -> None:
        """Send event frame."""
        if not self._buffer.append(frame):
            raise BufferOverflow(f"event buffer over the limit ({len(self._buffer)})")
        if not self._connected:
            await self._ensure_connected()
        try:
            await self._ws.send(json.dumps(frame, ensure_ascii=False))
        except (ConnectionClosed, OSError, AttributeError):
            self._connected = False
            await self._ensure_connected()

    async def send_raw(self, frame: dict) -> None:
        """Send raw."""
        if not self._connected:
            return
        with contextlib.suppress(ConnectionClosed, OSError, AttributeError):
            await self._ws.send(json.dumps(frame, ensure_ascii=False))

    async def _recv_loop(self) -> None:
        """Recv loop."""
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

    def _schedule_reconnect(self) -> None:
        """Schedule reconnect."""
        if self._closed or self._attach_rejected:
            return
        if self._reconnect_lock.locked():
            return
        task = asyncio.get_running_loop().create_task(self._reconnect_after_drop())
        self._reconnect_tasks.add(task)
        task.add_done_callback(self._reconnect_tasks.discard)

    async def _reconnect_after_drop(self) -> None:
        """Reconnect after drop."""
        try:
            await self._ensure_connected()
        except (ConnectionError, AttachRejected, TimeoutError):
            return

    async def close(self) -> None:
        """Close."""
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
        """Teardown connection."""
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
