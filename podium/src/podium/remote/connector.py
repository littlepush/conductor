"""The outbound tunnel session with reconnect and local forwarding (design doc §7).

One `RemoteConnector` keeps a single WSS connection to the conductor
`/connect/v1` endpoint alive: after every drop it waits the 1/2/4/8/16/30 s
backoff plus a random second and reconnects, resetting the sequence after a
successful `ready` handshake. A `401` during the handshake means the reverse
token was revoked (for example the account deleted this device from the
conductor website); the connector then reports `stale_credentials` and stops
retrying until the authorization is replaced.

Inside one connection a `TunnelSession` demultiplexes conductor request
frames:

- HTTP: `request_start` / `request_data` / `request_end` become one streamed
  loopback HTTP request to the local podium server (fixed `127.0.0.1:port`
  address, the podium's own Basic/API credential, `Accept-Encoding: identity`);
  the response streams back as `response_start` / `response_data` /
  `response_end` frames (§7.2 header whitelists and the Location rewrite to a
  local-relative path applied on this side);
- WebSocket: `ws_open` dials the same local path (`/ws/client`,
  `/ws/terminal`), reports `ws_ready` with the selected subprotocol, then
  shuttles whole messages as `ws_data` frames (one message per frame, each
  direction strictly in order, the next read only after the previous write
  completed);
- `cancel` and `error` abort the named request; a frame contract violation
  (`ProtocolError`) closes the whole session and the connector reconnects.

The connector opens no inbound port and never trusts the tunnel with the
local address: paths are validated (`validate_forwarded_path`) before any
local request is built.

Usage examples:
    connector = RemoteConnector(
        conductor_url=..., reverse_token=..., expected_service_id=..., config=config
    )
    connector.start()          # reconnect loop task, no-op when already running
    await connector.stop()
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
import random
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from yarl import URL

from podium.config import Config
from podium.remote.protocol import (
    CONNECTION_ID,
    FORWARDED_RESPONSE_HEADERS,
    HTTP_DATA_MAX_BYTES,
    PROTOCOL_VERSION,
    ProtocolError,
    decode_frame,
    encode_frame,
    filter_request_headers,
    strip_token_query,
    validate_forwarded_method,
    validate_forwarded_path,
)

_logger = logging.getLogger("podium.remote")

# §7.1: ping every 20 seconds; aiohttp answers the conductor's pings itself.
PING_INTERVAL_SECONDS = 20.0
# The handshake wait (hello -> ready) and the local WebSocket dial both need
# their own deadline; the conductor's 20 s ws_open window stays the authority
# for the client-visible outcome, these values only prevent a stuck session.
READY_TIMEOUT_SECONDS = 10.0
LOCAL_WS_HANDSHAKE_TIMEOUT_SECONDS = 20.0
# Loopback connect failures should surface fast; body streams run unbounded
# (the conductor's per-stage 120 s idle timeouts are the authority).
LOCAL_CONNECT_TIMEOUT_SECONDS = 5.0
# §7.1 reconnect schedule plus a random second of jitter.
RECONNECT_DELAYS_SECONDS = (1, 2, 4, 8, 16, 30)
# §7.2: per request and direction at most 8 MiB queued, resume below 4 MiB.
BUFFER_HIGH_WATERMARK_BYTES = 8 * 1024 * 1024
BUFFER_LOW_WATERMARK_BYTES = 4 * 1024 * 1024
# How much of a local response body one response_data frame carries at most.
RESPONSE_CHUNK_BYTES = 256 * 1024


class StaleCredentials(Exception):
    """The Site rejected the reverse token; reconnection must stop."""


class BodyQueue:
    """The bounded byte queue between tunnel frames and one local request body.

    `put` suspends while at least HIGH bytes are queued and resumes below LOW
    (§7.2); the local aiohttp request drains with `read`, so a slow upstream
    throttles the tunnel read loop instead of buffering without bound.
    """

    def __init__(self) -> None:
        self._queue: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._bytes = 0
        self._resumed = asyncio.Event()
        self._resumed.set()
        self._finished = False

    async def put(self, data: bytes) -> None:
        """Queue one request-body chunk (waits for room; preserves frame order)."""
        while self._bytes >= BUFFER_HIGH_WATERMARK_BYTES:
            self._resumed.clear()
            await self._resumed.wait()
        self._bytes += len(data)
        await self._queue.put(data)

    def finish(self) -> None:
        """Signal request_end (idempotent; the reader stops after this)."""
        if not self._finished:
            self._finished = True
            self._queue.put_nowait(None)

    def abort(self) -> None:
        """Drop the queue on cancel; the reader wakes up and stops."""
        self._finished = True
        self._queue.put_nowait(None)

    async def read(self) -> bytes | None:
        """The next body chunk, or None once request_end / abort arrived."""
        data = await self._queue.get()
        if data is None:
            return None
        self._bytes -= len(data)
        if self._bytes < BUFFER_LOW_WATERMARK_BYTES:
            self._resumed.set()
        return data


class RequestFlow:
    """One in-flight HTTP request the conductor started."""

    def __init__(self, flow_id: str) -> None:
        self.flow_id = flow_id
        self.body = BodyQueue()
        self.task: asyncio.Task[None] | None = None

    def abort(self) -> None:
        """Stop the flow (cancel / error frame): wake the body reader and kill the task."""
        self.body.abort()
        if self.task is not None:
            self.task.cancel()


class WsFlow:
    """One forwarded client WebSocket (local podium connection plus its pumps)."""

    def __init__(self, flow_id: str) -> None:
        self.flow_id = flow_id
        self.local_ws: aiohttp.ClientWebSocketResponse | None = None
        self.task: asyncio.Task[None] | None = None
        # Client -> podium messages queue here so the tunnel read loop is not
        # blocked by a slow local socket; the same 8 MiB / 4 MiB watermarks
        # bound the queue (§7.2).
        self.inbound: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self.inbound_bytes = 0
        self._resumed = asyncio.Event()
        self._resumed.set()
        self.closed = False

    async def enqueue_inbound(self, header: dict[str, Any], data: bytes) -> None:
        """Queue one to_podium message (waits for room; preserves frame order)."""
        while self.inbound_bytes >= BUFFER_HIGH_WATERMARK_BYTES:
            self._resumed.clear()
            await self._resumed.wait()
        self.inbound_bytes += len(data)
        await self.inbound.put({"header": header, "data": data})

    def drain_inbound(self, size: int) -> None:
        """Account for one consumed inbound message and resume the producer below LOW."""
        self.inbound_bytes -= size
        if self.inbound_bytes < BUFFER_LOW_WATERMARK_BYTES:
            self._resumed.set()

    def stop_consuming(self) -> None:
        """Unblock the pumps; they exit without touching the local socket again."""
        self.closed = True
        self.inbound.put_nowait(None)

    def abort(self) -> None:
        """Stop the flow: wake the pumps, they close the local socket."""
        self.stop_consuming()
        if self.task is not None:
            self.task.cancel()


class LocalTarget:
    """The fixed loopback address and credential the connector dials (§7.2).

    The remote client never picks the local target: scheme, host and port are
    fixed from the podium configuration, and the Authorization header comes
    from the podium's own Basic/API token configuration — never from the
    tunnel. The fixed Host header follows from the URL itself.
    """

    def __init__(self, config: Config) -> None:
        self.base_url = f"http://127.0.0.1:{config.port}"
        self.headers: dict[str, str] = {"Accept-Encoding": "identity"}
        if config.api_token:
            self.headers["Authorization"] = f"Bearer {config.api_token}"
        elif config.basic_ready:
            encoded = base64.b64encode(
                f"{config.auth_user}:{config.auth_password}".encode()
            ).decode("ascii")
            self.headers["Authorization"] = f"Basic {encoded}"

    def build_url(self, path: str, query: str) -> URL:
        """Build the local URL; the path is re-encoded because frames carry decoded paths.

        The `token` query parameter is removed here (design doc §7.2): remote
        credentials must never reach the local podium as a query value — the
        local credential is added by this connector as a header instead.
        """
        port = urlsplit(self.base_url).port or 80
        url = URL.build(scheme="http", host="127.0.0.1", port=port, path=path)
        cleaned = strip_token_query(query)
        if cleaned:
            return url.with_query(cleaned)
        return url


class TunnelSession:
    """One live tunnel connection: handshake, frame demultiplexing, pumps."""

    def __init__(
        self,
        *,
        ws: aiohttp.ClientWebSocketResponse,
        http: aiohttp.ClientSession,
        target: LocalTarget,
        websocket_max_message_bytes: int | None,
    ) -> None:
        self._ws = ws
        self._http = http
        self._target = target
        self._websocket_max_message_bytes = websocket_max_message_bytes
        self.service_id: str | None = None
        self._flows: dict[str, RequestFlow] = {}
        self._ws_flows: dict[str, WsFlow] = {}
        self._closed = asyncio.Event()
        self._ping_task: asyncio.Task[None] | None = None

    # ---- lifecycle -------------------------------------------------------

    async def handshake(self) -> str | None:
        """Send hello and wait for ready (§7.1 step 2); returns the conductor's service id."""
        hello = {
            "v": PROTOCOL_VERSION,
            "id": CONNECTION_ID,
            "type": "hello",
            "websocket_max_message_bytes": self._websocket_max_message_bytes,
        }
        await self._send(hello, b"")
        while True:
            header, _data = await self._receive_frame()
            if header["type"] == "ready" and header["id"] == CONNECTION_ID:
                service_id = header.get("service_id")
                self.service_id = service_id if isinstance(service_id, str) else None
                return self.service_id
            raise ProtocolError("the first tunnel frame must be ready")

    async def run(self) -> None:
        """Pump frames until the connection or the session ends (§7.1 step 2)."""
        if self._closed.is_set():
            return
        self._ping_task = asyncio.create_task(self._ping_loop())
        try:
            async for msg in self._ws:
                if self._closed.is_set():
                    break
                if msg.type != aiohttp.WSMsgType.BINARY:
                    if msg.type in (
                        aiohttp.WSMsgType.CLOSE,
                        aiohttp.WSMsgType.CLOSING,
                        aiohttp.WSMsgType.ERROR,
                    ):
                        break
                    raise ProtocolError("tunnel frames must be binary")
                header, data = decode_frame(msg.data)
                await self._dispatch(header, data)
        finally:
            await self.close()

    async def close(self) -> None:
        """End the session: abort every flow and close the tunnel socket."""
        if self._closed.is_set():
            return
        self._closed.set()
        if self._ping_task is not None:
            self._ping_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._ping_task
        for flow in list(self._flows.values()):
            flow.abort()
        self._flows.clear()
        for ws_flow in list(self._ws_flows.values()):
            ws_flow.abort()
        with contextlib.suppress(Exception):
            await self._ws.close()

    async def _receive_frame(self) -> tuple[dict[str, Any], bytes]:
        """Read one binary tunnel message and decode it."""
        while True:
            msg = await self._ws.receive()
            if msg.type == aiohttp.WSMsgType.BINARY:
                return decode_frame(msg.data)
            if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING):
                raise ConnectionError("the tunnel closed during the handshake")
            if msg.type == aiohttp.WSMsgType.ERROR:
                raise ConnectionError("the tunnel transport failed during the handshake")

    async def _ping_loop(self) -> None:
        """§7.1: send a WebSocket ping every 20 seconds until the session ends."""
        while not self._closed.is_set():
            await asyncio.sleep(PING_INTERVAL_SECONDS)
            with contextlib.suppress(ConnectionError, RuntimeError):
                await self._ws.ping()

    # ---- frame dispatch --------------------------------------------------

    async def _dispatch(self, header: dict[str, Any], data: bytes) -> None:
        """Route one decoded frame; unknown ids and bad sequences are fatal (§7.2)."""
        frame_type = header["type"]
        flow_id = header["id"]
        if frame_type == "request_start":
            if flow_id in self._flows or flow_id in self._ws_flows:
                raise ProtocolError(f"request id already in use: {flow_id}")
            flow = RequestFlow(flow_id)
            self._flows[flow_id] = flow
            flow.task = asyncio.create_task(self._run_http_request(flow, header))
            return
        if frame_type == "ws_open":
            if flow_id in self._flows or flow_id in self._ws_flows:
                raise ProtocolError(f"request id already in use: {flow_id}")
            ws_flow = WsFlow(flow_id)
            self._ws_flows[flow_id] = ws_flow
            ws_flow.task = asyncio.create_task(self._run_ws_flow(ws_flow, header))
            return
        if frame_type == "request_data":
            flow = self._flows.get(flow_id)
            if flow is None:
                raise ProtocolError(f"request_data for unknown id: {flow_id}")
            if len(data) > HTTP_DATA_MAX_BYTES:
                raise ProtocolError("request_data carries more than 1 MiB")
            await flow.body.put(data)
            return
        if frame_type == "request_end":
            flow = self._flows.get(flow_id)
            if flow is None:
                raise ProtocolError(f"request_end for unknown id: {flow_id}")
            flow.body.finish()
            return
        if frame_type == "ws_data":
            ws_flow = self._ws_flows.get(flow_id)
            if ws_flow is None:
                raise ProtocolError(f"ws_data for unknown id: {flow_id}")
            await self._handle_ws_data(ws_flow, header, data)
            return
        if frame_type in ("cancel", "error"):
            request_flow = self._flows.pop(flow_id, None)
            if request_flow is not None:
                request_flow.abort()
                return
            ws_flow = self._ws_flows.get(flow_id)
            if ws_flow is not None:
                self._ws_flows.pop(flow_id, None)
                ws_flow.abort()
                if ws_flow.local_ws is not None and not ws_flow.local_ws.closed:
                    with contextlib.suppress(Exception):
                        await ws_flow.local_ws.close(code=1000, message=b"cancelled")
            return
        if frame_type == "ws_close":
            ws_flow = self._ws_flows.get(flow_id)
            if ws_flow is None:
                raise ProtocolError(f"ws_close for unknown id: {flow_id}")
            self._ws_flows.pop(flow_id, None)
            ws_flow.abort()
            code = header.get("code", 1000)
            if not isinstance(code, int) or not 1000 <= code <= 4999:
                code = 1000
            reason = header.get("reason", "")
            if ws_flow.local_ws is not None and not ws_flow.local_ws.closed:
                with contextlib.suppress(Exception):
                    await ws_flow.local_ws.close(
                        code=code, message=str(reason)[:120].encode("utf-8")
                    )
            return
        raise ProtocolError(f"unexpected frame type: {frame_type}")

    async def _handle_ws_data(self, ws_flow: WsFlow, header: dict[str, Any], data: bytes) -> None:
        """Queue one client message for the local socket (order and size per §7.2)."""
        if header.get("direction") != "to_podium":
            raise ProtocolError("the connector only accepts to_podium ws_data")
        if header.get("opcode") not in ("text", "binary"):
            raise ProtocolError("ws_data opcode must be text or binary")
        limit = self._websocket_max_message_bytes
        if limit is not None and len(data) > limit:
            # The conductor was told this limit in hello; exceeding it is a
            # contract violation, the local socket would reject it anyway.
            raise ProtocolError("ws_data message exceeds the announced maximum")
        await ws_flow.enqueue_inbound(header, data)

    # ---- HTTP forwarding -------------------------------------------------

    async def _run_http_request(self, flow: RequestFlow, start: dict[str, Any]) -> None:
        """Stream one proxied HTTP request to the local podium and back (§7.2)."""
        try:
            path = validate_forwarded_path(start.get("path"), websocket=False)
            method = validate_forwarded_method(start.get("method"), path)
            query = start.get("query") or ""
            if not isinstance(query, str):
                raise ProtocolError("query must be a string")
            headers: list[tuple[str, str]] = []
            for name, value in filter_request_headers(start.get("headers")):
                if name.lower() == "accept-encoding":
                    continue  # the connector forces identity (§7.2)
                headers.append((name, value))
            headers.extend(self._target.headers.items())

            async def body_stream():
                while True:
                    chunk = await flow.body.read()
                    if chunk is None:
                        return
                    yield chunk

            async with self._http.request(
                method,
                self._target.build_url(path, query),
                headers=headers,
                data=body_stream(),
                # Redirects are forwarded as-is (§7.2): the local 3xx status
                # and its Location header belong in response_start; following
                # them here would consume the hop before the client ever
                # sees it.
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(sock_connect=LOCAL_CONNECT_TIMEOUT_SECONDS),
            ) as response:
                response_header = {
                    "v": PROTOCOL_VERSION,
                    "id": flow.flow_id,
                    "type": "response_start",
                    "status": response.status,
                    "headers": self._response_header_object(response),
                }
                await self._send(response_header, b"")
                if method == "HEAD" or response.status in (204, 304):
                    await self._send(self._frame(flow.flow_id, "response_end"), b"")
                    return
                while True:
                    chunk = await response.content.read(RESPONSE_CHUNK_BYTES)
                    if not chunk:
                        break
                    # §7.2 discipline: one chunk in flight; the awaited send
                    # (and its drain) is what pauses the local read.
                    await self._send(self._frame(flow.flow_id, "response_data"), chunk)
                await self._send(self._frame(flow.flow_id, "response_end"), b"")
        except asyncio.CancelledError:
            raise
        except ProtocolError as exc:
            # The frame contract was violated for this request only; the
            # conductor maps protocol_error to 502 when no headers went out.
            await self._send_error(flow.flow_id, "protocol_error", exc.message)
        except Exception as exc:
            # Local connect/forward failure: report the single request as
            # failed; the session stays alive (§7.2 error frame).
            _logger.debug("tunnel request %s failed locally: %s", flow.flow_id, exc)
            await self._send_error(flow.flow_id, "upstream_error", "the local request failed")
        finally:
            self._flows.pop(flow.flow_id, None)

    def _response_header_object(self, response: aiohttp.ClientResponse) -> dict[str, Any]:
        """Whitelist + Location rewrite for the response_start header (§7.2)."""
        filtered: dict[str, Any] = {}
        for name, value in response.headers.items():
            if name.lower() not in FORWARDED_RESPONSE_HEADERS:
                continue
            if name in filtered:
                previous = filtered[name]
                values = previous if isinstance(previous, list) else [previous]
                values.append(value)
                filtered[name] = values
            else:
                filtered[name] = value
        location = filtered.get("Location")
        if isinstance(location, str):
            filtered["Location"] = self._rewrite_location(location)
        return filtered

    def _rewrite_location(self, location: str) -> str:
        """Step one of the Location rewrite (§7.2): an absolute URL pointing at
        the fixed local address becomes a local-relative path; other absolute
        hosts stay untouched (the conductor judges them)."""
        parts = urlsplit(location)
        if not parts.scheme and not parts.netloc:
            return location  # already a relative reference
        local = urlsplit(self._target.base_url)
        local_port = local.port or 80
        same_origin = (
            parts.scheme == local.scheme
            and (parts.hostname or "") == (local.hostname or "")
            and (parts.port or local_port) == local_port
        )
        if same_origin:
            rest = str(URL(location).path_qs)
            return rest or "/"
        return location

    # ---- WebSocket forwarding --------------------------------------------

    async def _run_ws_flow(self, ws_flow: WsFlow, start: dict[str, Any]) -> None:
        """Dial the local WebSocket and shuttle messages both ways (§7.2)."""
        local_ws: aiohttp.ClientWebSocketResponse | None = None
        try:
            path = validate_forwarded_path(start.get("path"), websocket=True)
            query = start.get("query") or ""
            if not isinstance(query, str):
                raise ProtocolError("query must be a string")
            protocols = self._client_subprotocols(start.get("headers"))
            url = self._target.build_url(path, query)
            try:
                async with asyncio.timeout(LOCAL_WS_HANDSHAKE_TIMEOUT_SECONDS):
                    local_ws = await self._http.ws_connect(
                        url,
                        protocols=protocols,
                        headers=self._target.headers,
                        max_msg_size=self._websocket_max_message_bytes or 0,
                        autoping=True,
                        heartbeat=None,
                    )
            except TimeoutError:
                await self._send_error(
                    ws_flow.flow_id, "upstream_timeout", "the local WebSocket dial timed out"
                )
                return
            except Exception as exc:
                _logger.debug("local WebSocket dial failed for %s: %s", ws_flow.flow_id, exc)
                await self._send_error(
                    ws_flow.flow_id, "upstream_error", "the local WebSocket dial failed"
                )
                return
            ws_flow.local_ws = local_ws
            ready_header = {
                "v": PROTOCOL_VERSION,
                "id": ws_flow.flow_id,
                "type": "ws_ready",
                "status": 101,
                "subprotocol": local_ws.protocol or None,
            }
            await self._send(ready_header, b"")
            await asyncio.gather(
                self._pump_ws_to_local(ws_flow),
                self._pump_ws_to_client(ws_flow),
            )
        except asyncio.CancelledError:
            raise
        except ProtocolError as exc:
            await self._send_error(ws_flow.flow_id, "protocol_error", exc.message)
        except Exception as exc:
            _logger.debug("tunnel WebSocket %s failed locally: %s", ws_flow.flow_id, exc)
            await self._send_error(
                ws_flow.flow_id, "upstream_error", "the local WebSocket forwarding failed"
            )
        finally:
            self._ws_flows.pop(ws_flow.flow_id, None)
            ws_flow.stop_consuming()
            if local_ws is not None and not local_ws.closed:
                with contextlib.suppress(Exception):
                    await local_ws.close()

    @staticmethod
    def _client_subprotocols(headers: object) -> tuple[str, ...]:
        """Extract Sec-WebSocket-Protocol from the ws_open headers (§7.2: the only forwarded one)."""
        if not isinstance(headers, dict):
            return ()
        value = headers.get("Sec-WebSocket-Protocol")
        if value is None:
            return ()
        items = value if isinstance(value, list) else [value]
        protocols: list[str] = []
        for item in items:
            if not isinstance(item, str):
                raise ProtocolError("Sec-WebSocket-Protocol values must be strings")
            for token in item.split(","):
                token = token.strip()
                if token:
                    protocols.append(token)
        return tuple(protocols)

    async def _pump_ws_to_local(self, ws_flow: WsFlow) -> None:
        """to_podium: write queued client messages into the local socket in order."""
        local_ws = ws_flow.local_ws
        assert local_ws is not None
        try:
            while True:
                entry = await ws_flow.inbound.get()
                if entry is None or ws_flow.closed:
                    return
                ws_flow.drain_inbound(len(entry["data"]))
                if entry["header"].get("opcode") == "text":
                    await local_ws.send_str(entry["data"].decode("utf-8"))
                else:
                    await local_ws.send_bytes(entry["data"])
        finally:
            ws_flow.stop_consuming()

    async def _pump_ws_to_client(self, ws_flow: WsFlow) -> None:
        """to_client: forward each local message as one ws_data frame (§7.2)."""
        local_ws = ws_flow.local_ws
        assert local_ws is not None
        try:
            async for msg in local_ws:
                if ws_flow.closed or self._closed.is_set():
                    return
                if msg.type == aiohttp.WSMsgType.TEXT:
                    header = self._frame(ws_flow.flow_id, "ws_data")
                    header.update({"opcode": "text", "direction": "to_client"})
                    await self._send(header, msg.data.encode("utf-8"))
                elif msg.type == aiohttp.WSMsgType.BINARY:
                    header = self._frame(ws_flow.flow_id, "ws_data")
                    header.update({"opcode": "binary", "direction": "to_client"})
                    await self._send(header, msg.data)
                elif msg.type in (
                    aiohttp.WSMsgType.CLOSE,
                    aiohttp.WSMsgType.CLOSING,
                    aiohttp.WSMsgType.ERROR,
                ):
                    break
            if not ws_flow.closed and not self._closed.is_set():
                close_header = self._frame(ws_flow.flow_id, "ws_close")
                close_header.update({"code": local_ws.close_code or 1000, "reason": ""})
                ws_flow.closed = True
                await self._send(close_header, b"")
        finally:
            ws_flow.stop_consuming()

    # ---- send helpers ----------------------------------------------------

    def _frame(self, flow_id: str, frame_type: str) -> dict[str, Any]:
        return {"v": PROTOCOL_VERSION, "id": flow_id, "type": frame_type}

    async def _send(self, header: dict[str, Any], data: bytes) -> None:
        """Encode and write one frame; a dead socket raises and the session ends."""
        if self._closed.is_set():
            raise ConnectionError("tunnel session is closed")
        await self._ws.send_bytes(encode_frame(header, data))

    async def _send_error(self, flow_id: str, code: str, message: str) -> None:
        """Report one failed request; the conductor maps the code to a status (§7.2)."""
        header = self._frame(flow_id, "error")
        header.update({"code": code, "message": message})
        with contextlib.suppress(Exception):
            await self._send(header, b"")


class RemoteConnector:
    """The reconnect loop around `TunnelSession` (§7.1 step 3).

    The connector reports connection transitions through the `on_connected` /
    `on_disconnected` callbacks and stops itself on a handshake 401 by
    setting `stale_credentials` (the manager then clears the authorization).
    """

    def __init__(
        self,
        *,
        conductor_url: str,
        reverse_token: str,
        expected_service_id: str,
        config: Config,
        on_connected: Any | None = None,
        on_disconnected: Any | None = None,
        on_stale_credentials: Any | None = None,
    ) -> None:
        self._conductor_url = conductor_url.rstrip("/")
        self._reverse_token = reverse_token
        self._expected_service_id = expected_service_id
        self._config = config
        self._on_connected = on_connected
        self._on_disconnected = on_disconnected
        self._on_stale_credentials = on_stale_credentials
        self._target = LocalTarget(config)
        self._http: aiohttp.ClientSession | None = None
        self._task: asyncio.Task[None] | None = None
        self._stop_requested = asyncio.Event()
        self.stale_credentials = False

    @property
    def running(self) -> bool:
        """Whether the reconnect loop is active."""
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        """Start the loop (idempotent while already running)."""
        if self.running:
            return
        self._stop_requested.clear()
        self.stale_credentials = False
        self._task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        """Stop the loop and close the current session (shutdown and disable)."""
        self._stop_requested.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        if self._http is not None:
            await self._http.close()
            self._http = None

    async def _run_loop(self) -> None:
        """Dial, handshake, run a session, and reconnect with the §7.1 backoff."""
        attempt = 0
        while not self._stop_requested.is_set():
            try:
                session = await self._connect_once()
            except StaleCredentials:
                self.stale_credentials = True
                if self._on_stale_credentials is not None:
                    # The manager callback may replace this connector while its
                    # stop method would otherwise await the reconnect task —
                    # this very task. Detach the task handle and release the
                    # shared HTTP session first, so stop() finds nothing to
                    # wait on and this loop never awaits itself; afterwards
                    # the loop returns for good until new credentials arrive.
                    self._task = None
                    if self._http is not None:
                        await self._http.close()
                        self._http = None
                    outcome = self._on_stale_credentials()
                    if asyncio.iscoroutine(outcome):
                        await outcome
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._notify_disconnected()
                _logger.info("conductor tunnel dial failed (%s); retrying in the background", exc)
                await self._backoff_sleep(attempt)
                attempt = min(attempt + 1, len(RECONNECT_DELAYS_SECONDS) - 1)
                continue
            attempt = 0
            self._notify_connected(session.service_id)
            try:
                await session.run()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                _logger.debug("tunnel session ended: %s", exc)
            self._notify_disconnected()
            if self._stop_requested.is_set():
                return
            await self._backoff_sleep(0)

    def _notify_connected(self, service_id: str | None) -> None:
        if self._on_connected is not None:
            self._on_connected(service_id)

    def _notify_disconnected(self) -> None:
        if self._on_disconnected is not None:
            self._on_disconnected()

    async def _backoff_sleep(self, attempt: int) -> None:
        """§7.1: the schedule 1/2/4/8/16/30 s plus one random jitter second."""
        base = RECONNECT_DELAYS_SECONDS[min(attempt, len(RECONNECT_DELAYS_SECONDS) - 1)]
        delay = base + random.uniform(0.0, 1.0)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stop_requested.wait(), timeout=delay)

    async def _connect_once(self) -> TunnelSession:
        """One dial plus the hello/ready handshake; a 401 raises StaleCredentials."""
        if self._http is None or self._http.closed:
            # auto_decompress=False: forwarded response bodies must reach the
            # tunnel exactly as the local podium sent them, alongside the
            # preserved Content-Encoding header (§7.2, no re-encoding here).
            self._http = aiohttp.ClientSession(auto_decompress=False)
        url = f"{self._conductor_url}/connect/v1"
        headers = {"Authorization": f"Bearer {self._reverse_token}"}
        limit = self._config.websocket_max_message_bytes
        try:
            ws = await self._http.ws_connect(
                url,
                headers=headers,
                max_msg_size=(limit + 64 * 1024) if limit is not None else 0,
                autoping=True,
                heartbeat=None,
                timeout=aiohttp.ClientWSTimeout(ws_close=5.0),
            )
        except aiohttp.WSServerHandshakeError as exc:
            if exc.status == 401:
                raise StaleCredentials("the reverse token was rejected by the Site") from exc
            raise
        session = TunnelSession(
            ws=ws,
            http=self._http,
            target=self._target,
            websocket_max_message_bytes=limit,
        )
        try:
            service_id = await asyncio.wait_for(session.handshake(), timeout=READY_TIMEOUT_SECONDS)
            if service_id != self._expected_service_id:
                raise ProtocolError("the Site returned an unexpected service id")
        except Exception:
            await session.close()
            raise
        return session
