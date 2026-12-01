"""A scriptable in-process fake of the conductor service (design doc §6, §7).

The fake speaks the two podium-facing surfaces the connector and the manager
consume:

- account login, reverse-token registration, and revocation endpoints;
- the `/connect/v1` tunnel: it checks the bearer token, answers the hello
  with a ready frame and then hands the session to a test-supplied script.

The frames are built with `podium.remote.protocol`, the codec under test —
both sides of the wire share one format by design.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections.abc import Callable
from typing import Any
from uuid import uuid4

from aiohttp import WSMsgType, web

from podium.remote.protocol import decode_frame, encode_frame

ACCOUNT_ID = "11111111-1111-4111-8111-111111111111"
DEVICE_ID = "22222222-2222-4222-8222-222222222222"
SERVICE_ID = "33333333-3333-4333-8333-333333333333"
PAT = "pat-fake-token"
REVERSE_TOKEN = "reverse-fake-token"
PAT_EXPIRES_AT = "2030-01-01T00:00:00.000Z"


class TunnelSession:
    """One server-side tunnel connection with frame helpers for the test script."""

    def __init__(self, ws: web.WebSocketResponse) -> None:
        self.ws = ws
        self.headers = {}

    async def recv(self, timeout: float = 5.0) -> tuple[dict[str, Any], bytes]:
        """The next decoded frame; TimeoutError when none arrives in time."""
        while True:
            msg = await asyncio.wait_for(self.ws.receive(), timeout=timeout)
            if msg.type == WSMsgType.BINARY:
                return decode_frame(msg.data)
            if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.ERROR):
                raise ConnectionError(f"tunnel closed: {msg}")

    async def recv_by_type(
        self, frame_type: str, timeout: float = 5.0
    ) -> tuple[dict[str, Any], bytes]:
        """The next frame of the given type (intermediate frames are kept in order)."""
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"no {frame_type} frame arrived")
            header, data = await self.recv(timeout=remaining)
            if header["type"] == frame_type:
                return header, data
            if header["type"] == "error":
                raise AssertionError(f"unexpected error frame: {header}")

    async def send(self, header: dict[str, Any], data: bytes = b"") -> None:
        await self.ws.send_bytes(encode_frame(header, data))

    async def close(self) -> None:
        await self.ws.close()


class FakeConductor:
    """The fake conductor app plus the observable state the tests assert on."""

    def __init__(
        self,
        *,
        reverse_token: str = REVERSE_TOKEN,
        device_id: str = DEVICE_ID,
        poll_interval: float = 0.05,
        code_expires_at: str = "2030-01-01T00:00:00.000Z",
        poll_delay: float = 0.0,
        on_tunnel: Callable[[TunnelSession], Any] | None = None,
    ) -> None:
        self.reverse_token = reverse_token
        self.device_id = device_id
        self.poll_interval = poll_interval
        self.code_expires_at = code_expires_at
        self.poll_delay = poll_delay
        self.on_tunnel = on_tunnel
        self.app = web.Application()
        self.state: dict[str, Any] = {
            "hellos": [],
            "sessions": [],
            "codes": {},
            "approved": set(),
            "device_deleted": False,
            "created_device_names": [],
            "delete_attempts": 0,
            "poll_attempts": 0,
            "registrations": [],
            "pat_revoked": False,
        }
        self.app.router.add_post("/api/conductor/device-codes", self._create_code)
        self.app.router.add_post("/api/conductor/device-codes/poll", self._poll)
        self.app.router.add_post("/api/conductor/reverse-tokens", self._register)
        self.app.router.add_delete("/api/conductor/app-tokens/current", self._revoke_pat)
        self.app.router.add_delete("/api/conductor/devices/{device_id}", self._delete_device)
        self.app.router.add_get("/connect/v1", self._connect)

    # ---- device authorization -------------------------------------------

    async def _create_code(self, request: web.Request) -> web.Response:
        body = await request.json()
        device_code = uuid4().hex
        self.state["codes"][device_code] = body.get("device_name", "")
        self.state["created_device_names"].append(body.get("device_name", ""))
        return web.json_response(
            {
                "device_code": device_code,
                "user_code": "AB12CD34",
                "verification_url": "https://conductor.fake/activate?code=AB12CD34",
                "expires_at": self.code_expires_at,
                "interval_seconds": self.poll_interval,
            },
            status=201,
        )

    async def _poll(self, request: web.Request) -> web.Response:
        body = await request.json()
        device_code = body.get("device_code", "")
        self.state["poll_attempts"] += 1
        if self.poll_delay:
            # Simulate a slow conductor answering after the client gave up.
            await asyncio.sleep(self.poll_delay)
        if device_code not in self.state["codes"]:
            return web.json_response(
                {"error": {"code": "not_found", "message": "device code expired or unknown"}},
                status=404,
            )
        if device_code in self.state["approved"]:
            self.state["approved"].discard(device_code)
            return web.json_response(
                {
                    "status": "approved",
                    "token": PAT,
                    "expires_at": PAT_EXPIRES_AT,
                    "user": {"id": ACCOUNT_ID, "email": "user@example.com"},
                }
            )
        return web.json_response({"status": "pending"})

    async def _register(self, request: web.Request) -> web.Response:
        if request.headers.get("Authorization", "") != f"Bearer {PAT}":
            return web.json_response(
                {"error": {"code": "unauthorized", "message": "bad personal access token"}},
                status=401,
            )
        body = await request.json()
        self.state["registrations"].append(body)
        return web.json_response(
            {
                "device_id": self.device_id,
                "service_id": SERVICE_ID,
                "reverse_token": self.reverse_token,
            },
            status=201 if len(self.state["registrations"]) == 1 else 200,
        )

    async def _revoke_pat(self, request: web.Request) -> web.Response:
        if request.headers.get("Authorization", "") != f"Bearer {PAT}" or self.state["pat_revoked"]:
            return web.json_response(
                {"error": {"code": "unauthorized", "message": "bad personal access token"}},
                status=401,
            )
        self.state["pat_revoked"] = True
        return web.Response(status=204)

    async def _delete_device(self, request: web.Request) -> web.Response:
        self.state["delete_attempts"] += 1
        auth = request.headers.get("Authorization", "")
        if auth != f"Bearer {self.reverse_token}":
            return web.json_response(
                {"error": {"code": "unauthorized", "message": "bad reverse token"}}, status=401
            )
        if request.match_info["device_id"] != self.device_id:
            return web.json_response(
                {"error": {"code": "not_found", "message": "no such device"}}, status=404
            )
        self.state["device_deleted"] = True
        return web.Response(status=204)

    def approve(self, device_code: str) -> None:
        """Mark a pending code approved (what the user's browser click does)."""
        self.state["approved"].add(device_code)

    @property
    def issued_code(self) -> str | None:
        """The single issued device code (tests authorize exactly one at a time)."""
        keys = list(self.state["codes"])
        return keys[-1] if keys else None

    # ---- tunnel -----------------------------------------------------------

    async def _connect(self, request: web.Request) -> web.StreamResponse:
        auth = request.headers.get("Authorization", "")
        if auth != f"Bearer {self.reverse_token}":
            return web.json_response(
                {"error": {"code": "unauthorized", "message": "reverse token rejected"}},
                status=401,
            )
        ws = web.WebSocketResponse(max_msg_size=0)
        await ws.prepare(request)
        session = TunnelSession(ws)
        self.state["sessions"].append(session)
        header, _data = await session.recv()
        if header.get("type") != "hello":
            await ws.close(code=1002)
            return ws
        self.state["hellos"].append(header)
        await session.send(
            {
                "v": 1,
                "id": "connection",
                "type": "ready",
                "service_id": SERVICE_ID,
                "protocol_version": 1,
            }
        )
        if self.on_tunnel is not None:
            with contextlib.suppress(asyncio.CancelledError, ConnectionError, TimeoutError):
                await self.on_tunnel(session)
        # Keep the connection open until the client goes away.
        async for _msg in ws:
            pass
        return ws


@web.middleware
async def _noop_middleware(request: web.Request, handler):
    return await handler(request)


async def start_fake_conductor(fake: FakeConductor) -> tuple[int, Any]:
    """Run the fake conductor on an ephemeral loopback port; returns (port, runner)."""
    runner = web.AppRunner(fake.app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    return port, runner


def conductor_json(body: bytes) -> dict:
    """Decode a JSON frame data section (test convenience)."""
    return json.loads(data_bytes(body))


def data_bytes(data: bytes | str) -> bytes:
    return data.encode("utf-8") if isinstance(data, str) else data
